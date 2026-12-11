"""Build the two tables every downstream module reads.

``team_games``
    One row per team per game: side, opponent, result, patch, tournament, and a
    chronological index of that game within the team's own history. The index is
    what makes "eight games ago" a well-defined phrase.

``team_game_metrics``
    Long format: one row per team per game per metric, with a success count and
    a trial count. A metric that does not apply to a game has no row at all,
    which keeps denominators correct without special cases.

Capability detection runs first. Each metric declares what it needs, the
warehouse is inspected for what it actually has, and unsupported metrics are
skipped with the reason recorded. The result is stored so the API can tell the
UI which panels to render and which to explain the absence of.

One rule governs the whole module: **no feature may see the future.**
``ban_concentration`` compares a game's bans against the opponent's picks in
their previous ten games only. The persistence backtest in
``persistence.py`` relies on that being true, so it is enforced here, in the
one place the history is assembled, rather than trusted downstream.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import duckdb
import pandas as pd

from ..config import Settings
from .metrics import (
    CAP_CHAMPION_ROLES,
    CAP_DRAFT,
    CAP_DURATION,
    CAP_KILLS,
    CAP_MEASURED_CLOCK,
    CAP_OBJECTIVES,
    CAP_WINNERS,
    DEFAULT_DRIFT_METRICS,
    MetricAvailability,
    resolve_availability,
)

LOGGER = logging.getLogger("driftline.analytics.features")

TEAM_GAMES_SQL = """
CREATE OR REPLACE TABLE team_games AS
WITH sides AS (
    SELECT game_key, series_id, game_number, started_at, duration_s, patch,
           winner_team_id, blue_team_id AS team_id, red_team_id AS opponent_id,
           'blue' AS side
    FROM games
    WHERE blue_team_id IS NOT NULL
    UNION ALL
    SELECT game_key, series_id, game_number, started_at, duration_s, patch,
           winner_team_id, red_team_id AS team_id, blue_team_id AS opponent_id,
           'red' AS side
    FROM games
    WHERE red_team_id IS NOT NULL
)
SELECT
    s.game_key,
    s.series_id,
    s.game_number,
    s.team_id,
    s.opponent_id,
    s.side,
    s.started_at,
    s.duration_s,
    s.patch,
    s.winner_team_id,
    CASE
        WHEN s.winner_team_id IS NULL THEN NULL
        WHEN s.winner_team_id = s.team_id THEN 1
        ELSE 0
    END AS won,
    se.tournament_id,
    se.tournament_name,
    se.game_count AS series_game_count,
    CAST(ROW_NUMBER() OVER (
        PARTITION BY s.team_id
        ORDER BY s.started_at NULLS LAST, s.series_id, s.game_number
    ) - 1 AS INTEGER) AS team_game_index
FROM sides s
LEFT JOIN series se USING (series_id)
ORDER BY s.team_id, team_game_index
"""

WIDE_FEATURES_SQL = """
WITH first_objective AS (
    SELECT game_key, objective, team_id,
           ROW_NUMBER() OVER (
               PARTITION BY game_key, objective
               ORDER BY clock_s NULLS LAST, occurred_at NULLS LAST
           ) AS rn
    FROM objectives
    WHERE team_id IS NOT NULL
),
grub_counts AS (
    SELECT game_key, team_id, COUNT(*) AS taken
    FROM objectives
    WHERE objective = 'grub' AND team_id IS NOT NULL
    GROUP BY 1, 2
),
grub_totals AS (
    SELECT game_key, SUM(taken) AS total FROM grub_counts GROUP BY 1
),
first_kill AS (
    SELECT game_key, team_id,
           ROW_NUMBER() OVER (
               PARTITION BY game_key
               ORDER BY clock_s NULLS LAST, occurred_at NULLS LAST
           ) AS rn
    FROM kills
    WHERE team_id IS NOT NULL
),
team_first_pick AS (
    SELECT d.game_key, d.team_id, c.role AS first_pick_role,
           ROW_NUMBER() OVER (
               PARTITION BY d.game_key, d.team_id
               ORDER BY d.order_index
           ) AS rn
    FROM draft_actions d
    LEFT JOIN characters c USING (character_id)
    WHERE d.action = 'pick' AND d.team_id IS NOT NULL
),
team_first_drake AS (
    SELECT game_key, team_id, MIN(clock_s) AS clock_s
    FROM objectives
    WHERE objective = 'drake' AND clock_source = 'state_clock' AND team_id IS NOT NULL
    GROUP BY 1, 2
)
SELECT
    tg.game_key,
    tg.team_id,
    tg.opponent_id,
    tg.side,
    tg.won,
    tg.duration_s,
    tg.team_game_index,
    tg.started_at,
    CASE WHEN fd.team_id IS NOT NULL THEN 1 ELSE 0 END AS got_first_drake,
    CASE WHEN ft.team_id IS NOT NULL THEN 1 ELSE 0 END AS got_first_tower,
    CASE WHEN fb.team_id IS NOT NULL THEN 1 ELSE 0 END AS got_first_baron,
    CASE WHEN fk.team_id IS NOT NULL THEN 1 ELSE 0 END AS got_first_blood,
    gc.taken AS grubs_taken,
    gt.total AS grubs_total,
    tfp.first_pick_role,
    tfd.clock_s AS first_drake_clock_s,
    (SELECT COUNT(*) FROM objectives o WHERE o.game_key = tg.game_key) AS objective_rows,
    (SELECT COUNT(*) FROM kills k WHERE k.game_key = tg.game_key) AS kill_rows
FROM team_games tg
LEFT JOIN (SELECT game_key, team_id FROM first_objective WHERE objective = 'drake' AND rn = 1) fd
       ON fd.game_key = tg.game_key AND fd.team_id = tg.team_id
LEFT JOIN (SELECT game_key, team_id FROM first_objective WHERE objective = 'tower' AND rn = 1) ft
       ON ft.game_key = tg.game_key AND ft.team_id = tg.team_id
LEFT JOIN (SELECT game_key, team_id FROM first_objective WHERE objective = 'baron' AND rn = 1) fb
       ON fb.game_key = tg.game_key AND fb.team_id = tg.team_id
LEFT JOIN (SELECT game_key, team_id FROM first_kill WHERE rn = 1) fk
       ON fk.game_key = tg.game_key AND fk.team_id = tg.team_id
LEFT JOIN grub_counts gc ON gc.game_key = tg.game_key AND gc.team_id = tg.team_id
LEFT JOIN grub_totals gt ON gt.game_key = tg.game_key
LEFT JOIN (SELECT game_key, team_id, first_pick_role FROM team_first_pick WHERE rn = 1) tfp
       ON tfp.game_key = tg.game_key AND tfp.team_id = tg.team_id
LEFT JOIN team_first_drake tfd
       ON tfd.game_key = tg.game_key AND tfd.team_id = tg.team_id
ORDER BY tg.team_id, tg.team_game_index
"""


@dataclass
class FeatureReport:
    availability: MetricAvailability
    team_game_rows: int
    metric_rows: int
    teams: int
    metrics_built: list[str]
    notes: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "availability": self.availability.as_dict(),
            "team_game_rows": self.team_game_rows,
            "metric_rows": self.metric_rows,
            "teams": self.teams,
            "metrics_built": self.metrics_built,
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# Capability detection
# ---------------------------------------------------------------------------


def detect_capabilities(con: duckdb.DuckDBPyConnection) -> dict[str, bool]:
    """Inspect the warehouse and report what the data can actually support."""

    def count(sql: str) -> int:
        try:
            value = con.execute(sql).fetchone()
            return int(value[0]) if value and value[0] is not None else 0
        except duckdb.Error:
            return 0

    objectives = count("SELECT COUNT(*) FROM objectives")
    kills = count("SELECT COUNT(*) FROM kills")
    draft = count("SELECT COUNT(*) FROM draft_actions WHERE action = 'pick'")
    roles = count("SELECT COUNT(*) FROM characters WHERE role IS NOT NULL")
    winners = count("SELECT COUNT(*) FROM games WHERE winner_team_id IS NOT NULL")
    durations = count("SELECT COUNT(*) FROM games WHERE duration_s IS NOT NULL AND duration_s > 0")
    measured = count("SELECT COUNT(*) FROM objectives WHERE clock_source = 'state_clock'")

    return {
        CAP_OBJECTIVES: objectives > 0,
        CAP_KILLS: kills > 0,
        CAP_DRAFT: draft > 0,
        CAP_CHAMPION_ROLES: roles > 0,
        CAP_WINNERS: winners > 0,
        CAP_DURATION: durations > 0,
        # A handful of measured clocks is not enough to build a timing metric
        # on; require most objective rows to carry a real in-game clock.
        CAP_MEASURED_CLOCK: objectives > 0 and measured / max(1, objectives) > 0.5,
    }


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def build_features(settings: Settings) -> FeatureReport:
    """Create ``team_games`` and ``team_game_metrics`` from the base tables."""
    notes: list[str] = []
    with duckdb.connect(str(settings.db_path)) as con:
        con.execute(TEAM_GAMES_SQL)
        capabilities = detect_capabilities(con)
        availability = resolve_availability(capabilities)
        for key, missing in availability.withheld.items():
            notes.append(f"metric '{key}' withheld: missing {', '.join(missing)}")

        wide = con.execute(WIDE_FEATURES_SQL).fetch_df()
        draft = con.execute(
            """
            SELECT game_key, team_id, action, character_id, order_index
            FROM draft_actions
            WHERE team_id IS NOT NULL AND character_id IS NOT NULL
            """
        ).fetch_df()

        long_rows = _melt_metrics(wide, draft, set(availability.available))
        frame = pd.DataFrame(
            long_rows,
            columns=[
                "game_key",
                "team_id",
                "team_game_index",
                "metric",
                "value",
                "trials",
            ],
        )
        con.register("metric_frame", frame)
        con.execute(
            """
            CREATE OR REPLACE TABLE team_game_metrics AS
            SELECT
                CAST(game_key AS VARCHAR) AS game_key,
                CAST(team_id AS VARCHAR) AS team_id,
                CAST(team_game_index AS INTEGER) AS team_game_index,
                CAST(metric AS VARCHAR) AS metric,
                CAST(value AS DOUBLE) AS value,
                CAST(trials AS DOUBLE) AS trials
            FROM metric_frame
            """
        )
        con.unregister("metric_frame")

        team_game_rows = int(con.execute("SELECT COUNT(*) FROM team_games").fetchone()[0])
        metric_rows = int(con.execute("SELECT COUNT(*) FROM team_game_metrics").fetchone()[0])
        teams = int(con.execute("SELECT COUNT(DISTINCT team_id) FROM team_games").fetchone()[0])
        metrics_built = [
            row[0]
            for row in con.execute(
                "SELECT metric FROM team_game_metrics GROUP BY 1 ORDER BY 1"
            ).fetchall()
        ]
        con.execute("CHECKPOINT")

    report = FeatureReport(
        availability=availability,
        team_game_rows=team_game_rows,
        metric_rows=metric_rows,
        teams=teams,
        metrics_built=metrics_built,
        notes=notes,
    )
    (settings.warehouse / "features.json").write_text(json.dumps(report.as_dict(), indent=2))
    LOGGER.info(
        "features built: %d team-games, %d metric rows, %d metrics, %d teams",
        team_game_rows,
        metric_rows,
        len(metrics_built),
        teams,
    )
    return report


def _melt_metrics(
    wide: pd.DataFrame, draft: pd.DataFrame, available: set[str]
) -> list[tuple[Any, ...]]:
    """Convert the wide per-team-game frame into long metric rows."""
    rows: list[tuple[Any, ...]] = []
    if wide.empty:
        return rows

    ban_flags = (
        _ban_concentration(wide, draft) if "ban_concentration" in available else {}
    )

    for record in wide.itertuples(index=False):
        game_key = record.game_key
        team_id = record.team_id
        index = int(record.team_game_index)

        # The loop variables are bound as defaults rather than captured. The
        # closure is only ever called inside this iteration, so capturing would
        # work, but binding makes that a property of the code instead of a
        # property of the call order.
        def add(
            metric: str,
            value: float | None,
            trials: float = 1.0,
            *,
            _game_key: str = game_key,
            _team_id: str = team_id,
            _index: int = index,
        ) -> None:
            if metric not in available or value is None or pd.isna(value):
                return
            rows.append((_game_key, _team_id, _index, metric, float(value), float(trials)))

        add("first_drake", record.got_first_drake)
        add("first_tower", record.got_first_tower)
        add("first_baron", record.got_first_baron)
        add("first_blood", record.got_first_blood)

        # Grub majority: one binomial trial per game.
        #
        # Two richer encodings were tried and measured, and both were worse.
        # One trial per grub overstates the evidence, because the grubs in a
        # game are won by the same fight and are not independent observations.
        # The per-game *share* as a continuous metric keeps independence and
        # has the larger standardised effect, but measured roughly half the
        # detection power of the flag: the share is bimodal (the side that wins
        # the fight takes most of them), so a Gaussian is a misspecified model
        # for it and the misspecification costs more evidence than the extra
        # resolution gains. The flag's Beta-Binomial likelihood is exact for
        # what is being measured, so that is what ships. See METHODOLOGY.md.
        total = record.grubs_total
        if total is not None and not pd.isna(total) and float(total) > 0:
            taken = 0.0 if pd.isna(record.grubs_taken) else float(record.grubs_taken)
            add("grub_control", 1.0 if taken > float(total) / 2.0 else 0.0)

        # Draft metrics: blue side only, and only when a role is known.
        if record.side == "blue":
            role = record.first_pick_role
            if isinstance(role, str) and role:
                add("blue_first_pick_top", 1.0 if role.lower() == "top" else 0.0)
            if record.won is not None and not pd.isna(record.won):
                add("blue_side_win", float(record.won))

        targeted = ban_flags.get((game_key, team_id))
        if targeted is not None:
            hits, bans_cast = targeted
            if bans_cast > 0:
                add("ban_concentration", float(hits), trials=float(bans_cast))

        duration = record.duration_s
        if duration is not None and not pd.isna(duration) and float(duration) > 0:
            add("game_length_min", float(duration) / 60.0)

        drake_clock = record.first_drake_clock_s
        if drake_clock is not None and not pd.isna(drake_clock) and float(drake_clock) > 0:
            add("first_drake_clock_min", float(drake_clock) / 60.0)

    return rows


def _ban_concentration(
    wide: pd.DataFrame,
    draft: pd.DataFrame,
    history_games: int = 10,
    pool_size: int = 10,
) -> dict[tuple[str, str], tuple[int, int]]:
    """How many of a team's bans targeted the opponent's recent comfort picks?

    Returns ``(hits, bans)`` per team-game, so the metric is a multi-trial
    binomial rather than a yes/no flag. The flag version saturates: with five
    bans against ten games of opponent picks, *some* ban almost always
    overlaps, and the metric sat at 0.96 with no variance to detect drift in.
    Counting the share of bans that hit the opponent's five most-picked
    champions keeps the question meaningful: are their bans aimed at this
    opponent, or at the meta?

    Strictly causal. For each game, the opponent's pick history is taken from
    their *previous* ``history_games`` games only, ordered by their own game
    index. A team's first game against a given opponent therefore produces no
    value rather than one computed with hindsight, which is the behaviour the
    persistence backtest depends on.
    """
    if draft.empty:
        return {}

    picks = draft[draft["action"] == "pick"]
    bans = draft[draft["action"] == "ban"]

    picks_by_game: dict[tuple[str, str], list[str]] = {}
    for row in picks.itertuples(index=False):
        picks_by_game.setdefault((row.game_key, row.team_id), []).append(row.character_id)

    bans_by_game: dict[tuple[str, str], list[str]] = {}
    for row in bans.itertuples(index=False):
        bans_by_game.setdefault((row.game_key, row.team_id), []).append(row.character_id)

    # Chronological list of each team's games, by their own index.
    order = wide[["team_id", "team_game_index", "game_key"]].sort_values(
        ["team_id", "team_game_index"]
    )
    team_sequence: dict[str, list[str]] = {}
    for row in order.itertuples(index=False):
        team_sequence.setdefault(row.team_id, []).append(row.game_key)

    position_of: dict[tuple[str, str], int] = {}
    for team_id, sequence in team_sequence.items():
        for position, game_key in enumerate(sequence):
            position_of[(team_id, game_key)] = position

    result: dict[tuple[str, str], tuple[int, int]] = {}
    for row in wide.itertuples(index=False):
        team_id, opponent_id, game_key = row.team_id, row.opponent_id, row.game_key
        if not isinstance(opponent_id, str) or not opponent_id:
            continue
        own_bans = bans_by_game.get((game_key, team_id))
        if not own_bans:
            continue

        position = position_of.get((opponent_id, game_key))
        if position is None or position == 0:
            continue  # no prior history for the opponent: withhold, do not guess
        window = team_sequence[opponent_id][max(0, position - history_games) : position]

        frequency: dict[str, int] = {}
        for prior_game in window:
            for character_id in picks_by_game.get((prior_game, opponent_id), []):
                frequency[character_id] = frequency.get(character_id, 0) + 1
        if not frequency:
            continue

        # The opponent's comfort pool: their most-picked champions over the
        # window. Ties are broken by id so the result is deterministic.
        comfort = {
            character_id
            for character_id, _ in sorted(
                frequency.items(), key=lambda item: (-item[1], item[0])
            )[:pool_size]
        }
        hits = sum(1 for character_id in own_bans if character_id in comfort)
        result[(game_key, team_id)] = (hits, len(own_bans))

    return result


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def metric_series(
    con: duckdb.DuckDBPyConnection, team_id: str, metric: str
) -> tuple[list[float], list[float], list[dict[str, Any]]]:
    """Ordered observations for one team and metric, plus per-game context.

    The context rows carry what the UI needs to make a flag reviewable: the
    game key, when it was played, the opponent and the side. A coach who sees a
    drift flag can go straight to the games on either side of it.
    """
    rows = con.execute(
        """
        SELECT m.team_game_index, m.value, m.trials, m.game_key,
               tg.started_at, tg.opponent_id, tg.side, tg.series_id, tg.game_number,
               tg.patch, tg.won
        FROM team_game_metrics m
        JOIN team_games tg USING (game_key, team_id)
        WHERE m.team_id = ? AND m.metric = ?
        ORDER BY m.team_game_index
        """,
        [team_id, metric],
    ).fetchall()

    values = [float(row[1]) for row in rows]
    trials = [float(row[2]) for row in rows]
    context = [
        {
            "team_game_index": int(row[0]),
            "value": float(row[1]),
            # Trials travel with the value because a metric can have more than
            # one per game: targeted bans scores five bans, so a raw value of 4
            # is a rate of 0.8 and plotting the count against a 0-to-1 axis puts
            # it off the chart.
            "trials": float(row[2]),
            "rate": (float(row[1]) / float(row[2])) if float(row[2]) else 0.0,
            "game_key": row[3],
            "played_at": row[4].isoformat() if row[4] else None,
            "opponent_id": row[5],
            "side": row[6],
            "series_id": row[7],
            "game_number": int(row[8]) if row[8] is not None else None,
            "patch": row[9],
            "won": None if row[10] is None else bool(row[10]),
        }
        for row in rows
    ]
    return values, trials, context


def league_baseline(con: duckdb.DuckDBPyConnection, metric: str) -> tuple[float, int, int]:
    """League-wide rate for a metric: ``(rate, successes, trials)``.

    Every claim is compared against this. "61% of the time" means nothing on
    its own; "61% against a league average of 48%" is a read.
    """
    row = con.execute(
        "SELECT SUM(value), SUM(trials) FROM team_game_metrics WHERE metric = ?",
        [metric],
    ).fetchone()
    successes = float(row[0]) if row and row[0] is not None else 0.0
    trials = float(row[1]) if row and row[1] is not None else 0.0
    rate = successes / trials if trials else 0.0
    return (rate, int(round(successes)), int(round(trials)))


def available_metrics(con: duckdb.DuckDBPyConnection) -> list[str]:
    return [
        row[0]
        for row in con.execute(
            "SELECT metric FROM team_game_metrics GROUP BY 1 ORDER BY 1"
        ).fetchall()
    ]


def drift_metric_keys(con: duckdb.DuckDBPyConnection) -> list[str]:
    built = set(available_metrics(con))
    return [key for key in DEFAULT_DRIFT_METRICS if key in built]
