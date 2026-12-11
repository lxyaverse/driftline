"""Fearless Arc: how a team's draft and macro change across a series.

Under Fearless draft, every champion either team picks is removed from the pool
for the rest of the series. By game three a team is drafting out of what is
left of its comfort picks, and by game five it may be on its fourth option in a
role. That makes a Fearless series a different object from five independent
games, and it is the gap most scouting leaves open: a report built on
season-long averages describes a team's game one and says nothing useful about
their game four.

This module answers three questions.

**Where does the pressure land?** Champion pools are not uniform. A team with
eight comfortable junglers absorbs three games of lockout without noticing; a
team with three does not. The depletion model walks each role's historical pick
frequency and reports how much of the team's usual value survives into each
game of a series, so a coach can see which role to attack and when.

**What do they actually do about it?** Measured, not assumed. Draft behaviour
and macro tendencies are recomputed per game number inside the series, and
games one and two are compared against games three onward with a two-proportion
test. A team that abandons its top-lane first pick by game three is a different
opponent in game three, and that is a preparable fact.

**How much is left?** The remaining-pool view takes a live series, removes what
has already been used, and reports what each team has left in each role.

The split at game three is pre-specified, not searched, so these tests carry
their nominal significance. That is the same reason ``drift.compare_windows``
exists: a hypothesis stated in advance is worth far more than one found by
scanning.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import duckdb

from ..config import Settings
from .features import drift_metric_keys
from .metrics import METRICS_BY_KEY
from .stats import two_proportion_z, wilson

LOGGER = logging.getLogger("driftline.analytics.fearless")

#: Games one and two against three onward. Stated in advance; never searched.
LATE_GAME_FROM = 3

#: A role is "thin" once this little of its usual pick value survives.
THIN_THRESHOLD = 0.45


# ---------------------------------------------------------------------------
# Pool depletion
# ---------------------------------------------------------------------------


@dataclass
class RoleDepletion:
    role: str
    pool_size: int
    #: Share of the team's historical pick weight still available, by game
    #: number in the series (index 0 is game one).
    remaining_by_game: list[float] = field(default_factory=list)
    #: Every champion the team has played in this role over the window, with
    #: its share of their picks. The full distribution, not a truncated view:
    #: the live remaining-pool view subtracts from this, and using only the top
    #: handful understates what a team has left.
    picks: list[dict[str, Any]] = field(default_factory=list)
    thin_from_game: int | None = None

    @property
    def top_picks(self) -> list[dict[str, Any]]:
        return self.picks[:6]

    def as_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "pool_size": self.pool_size,
            "remaining_by_game": [round(v, 4) for v in self.remaining_by_game],
            "thin_from_game": self.thin_from_game,
            "top_picks": self.top_picks,
            "picks": self.picks,
        }


def pool_depletion(
    con: duckdb.DuckDBPyConnection, team_id: str, max_games: int = 5, recent_games: int = 30
) -> list[RoleDepletion]:
    """Model how much of each role's pick value survives into each series game.

    The team's recent picks give a frequency distribution per role. Fearless
    removes picks in roughly descending order of preference, because a team
    plays its best option first, so game *k* has had the top ``k - 1``
    champions removed. The remaining share is what is left of the
    distribution's mass. A role whose top two picks account for 80% of its
    history is thin by game three however many champions sit below them.
    """
    rows = con.execute(
        """
        WITH recent AS (
            SELECT tg.team_id, tg.game_key
            FROM team_games tg
            WHERE tg.team_id = ?
            ORDER BY tg.team_game_index DESC
            LIMIT ?
        )
        SELECT c.role, d.character_id, COALESCE(c.name, d.character_name) AS name,
               COUNT(*) AS picks
        FROM draft_actions d
        JOIN recent r ON r.game_key = d.game_key AND r.team_id = d.team_id
        LEFT JOIN characters c USING (character_id)
        WHERE d.action = 'pick' AND c.role IS NOT NULL
        GROUP BY 1, 2, 3
        ORDER BY 1, picks DESC
        """,
        [team_id, recent_games],
    ).fetchall()

    by_role: dict[str, list[tuple[str, str, int]]] = {}
    for role, character_id, name, picks in rows:
        by_role.setdefault(str(role), []).append((character_id, name, int(picks)))

    output: list[RoleDepletion] = []
    for role, entries in sorted(by_role.items()):
        total = sum(count for _, _, count in entries)
        if total <= 0:
            continue
        depletion = RoleDepletion(role=role, pool_size=len(entries))
        depletion.picks = [
            {
                "character_id": character_id,
                "name": name,
                "picks": count,
                "share": round(count / total, 4),
            }
            for character_id, name, count in entries
        ]
        for game_number in range(1, max_games + 1):
            removed = sum(count for _, _, count in entries[: game_number - 1])
            remaining = max(0.0, (total - removed) / total)
            depletion.remaining_by_game.append(remaining)
            if depletion.thin_from_game is None and remaining < THIN_THRESHOLD:
                depletion.thin_from_game = game_number
        output.append(depletion)
    return output


# ---------------------------------------------------------------------------
# Series arc
# ---------------------------------------------------------------------------


@dataclass
class ArcMetric:
    metric: str
    metric_label: str
    family: str
    unit: str | None
    by_game: list[dict[str, Any]] = field(default_factory=list)
    early_rate: float | None = None
    late_rate: float | None = None
    early_trials: int = 0
    late_trials: int = 0
    delta: float | None = None
    p_value: float | None = None
    separated: bool = False
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "metric": self.metric,
            "metric_label": self.metric_label,
            "family": self.family,
            "unit": self.unit,
            "by_game": self.by_game,
            "early_rate": round(self.early_rate, 4) if self.early_rate is not None else None,
            "late_rate": round(self.late_rate, 4) if self.late_rate is not None else None,
            "early_trials": self.early_trials,
            "late_trials": self.late_trials,
            "delta": round(self.delta, 4) if self.delta is not None else None,
            "p_value": round(self.p_value, 5) if self.p_value is not None else None,
            "separated": self.separated,
            "note": self.note,
        }


def series_arc(
    con: duckdb.DuckDBPyConnection,
    team_id: str,
    settings: Settings,
    metric_keys: list[str] | None = None,
) -> list[ArcMetric]:
    """Per-game-number rates inside a series, with an early-versus-late test."""
    keys = metric_keys or drift_metric_keys(con)
    results: list[ArcMetric] = []

    for key in keys:
        metric = METRICS_BY_KEY[key]
        rows = con.execute(
            """
            SELECT tg.game_number, SUM(m.value) AS successes, SUM(m.trials) AS trials,
                   COUNT(*) AS games
            FROM team_game_metrics m
            JOIN team_games tg USING (game_key, team_id)
            WHERE m.team_id = ? AND m.metric = ?
            GROUP BY 1
            ORDER BY 1
            """,
            [team_id, key],
        ).fetchall()
        if not rows:
            continue

        arc = ArcMetric(
            metric=key, metric_label=metric.label, family=metric.family, unit=metric.unit
        )
        early_successes = early_trials = 0.0
        late_successes = late_trials = 0.0

        for game_number, successes, trials, games in rows:
            successes = float(successes or 0.0)
            trials = float(trials or 0.0)
            if trials <= 0:
                continue
            rate = successes / trials
            entry: dict[str, Any] = {
                "game_number": int(game_number),
                "games": int(games),
                "rate": round(rate, 4),
            }
            if metric.family == "binomial":
                interval = wilson(int(round(successes)), int(round(trials)))
                entry["ci_low"] = round(interval.low, 4)
                entry["ci_high"] = round(interval.high, 4)
            arc.by_game.append(entry)

            if int(game_number) < LATE_GAME_FROM:
                early_successes += successes
                early_trials += trials
            else:
                late_successes += successes
                late_trials += trials

        arc.early_trials = int(round(early_trials))
        arc.late_trials = int(round(late_trials))
        if early_trials > 0:
            arc.early_rate = early_successes / early_trials
        if late_trials > 0:
            arc.late_rate = late_successes / late_trials
        if arc.early_rate is not None and arc.late_rate is not None:
            arc.delta = arc.late_rate - arc.early_rate
            if metric.family == "binomial":
                _z, arc.p_value = two_proportion_z(
                    int(round(early_successes)),
                    int(round(early_trials)),
                    int(round(late_successes)),
                    int(round(late_trials)),
                )
                early_interval = wilson(int(round(early_successes)), int(round(early_trials)))
                late_interval = wilson(int(round(late_successes)), int(round(late_trials)))
                arc.separated = not (
                    early_interval.low <= late_interval.high
                    and late_interval.low <= early_interval.high
                )
            arc.note = _arc_note(arc, metric.label)

        minimum = max(settings.min_sample, metric.min_sample)
        if arc.late_trials < minimum:
            arc.note = (
                f"Only {arc.late_trials} observations in games {LATE_GAME_FROM} and later; "
                "not enough to compare yet."
            )
            arc.p_value = None
            arc.separated = False
        results.append(arc)

    results.sort(key=lambda a: -(abs(a.delta) if a.delta is not None else 0.0))
    return results


def _arc_note(arc: ArcMetric, label: str) -> str:
    if arc.delta is None:
        return ""
    direction = "rises" if arc.delta > 0 else "falls"
    size = abs(arc.delta)
    if arc.family == "binomial":
        magnitude = f"{size * 100:.0f} points"
        early = f"{(arc.early_rate or 0) * 100:.0f}%"
        late = f"{(arc.late_rate or 0) * 100:.0f}%"
    else:
        unit = f" {arc.unit}" if arc.unit else ""
        magnitude = f"{size:.1f}{unit}"
        early = f"{arc.early_rate:.1f}{unit}"
        late = f"{arc.late_rate:.1f}{unit}"

    if arc.p_value is not None and arc.p_value < 0.05:
        strength = "clearly"
    elif arc.p_value is not None and arc.p_value < 0.15:
        strength = "probably"
    else:
        return (
            f"{label} is about the same late in a series ({early} in games 1 to 2, "
            f"{late} from game {LATE_GAME_FROM})."
        )
    return (
        f"{label} {strength} {direction} by {magnitude} from game {LATE_GAME_FROM} "
        f"onward ({early} to {late})."
    )


# ---------------------------------------------------------------------------
# Live series state
# ---------------------------------------------------------------------------


def remaining_pool(
    con: duckdb.DuckDBPyConnection,
    team_id: str,
    used: set[str],
    recent_games: int = 30,
) -> dict[str, Any]:
    """What a team has left per role after ``used`` is removed.

    ``used`` is every champion already picked by either side in the series, so
    this is the live Fearless view the draft board renders.
    """
    depletion = pool_depletion(con, team_id, recent_games=recent_games)
    roles: list[dict[str, Any]] = []
    for role in depletion:
        available = [pick for pick in role.picks if pick["character_id"] not in used]
        lost_share = sum(pick["share"] for pick in role.picks if pick["character_id"] in used)
        roles.append(
            {
                "role": role.role,
                "pool_size": role.pool_size,
                "available_count": len(available),
                "available_top_picks": available[:5],
                "removed_picks": [
                    pick for pick in role.picks if pick["character_id"] in used
                ][:5],
                "share_removed": round(min(1.0, lost_share), 4),
                "share_remaining": round(max(0.0, 1.0 - lost_share), 4),
                "status": "thin" if lost_share > (1.0 - THIN_THRESHOLD) else "healthy",
            }
        )
    roles.sort(key=lambda row: row["share_remaining"])
    return {
        "team_id": team_id,
        "roles": roles,
        "weakest_role": roles[0]["role"] if roles else None,
    }


def series_summary(con: duckdb.DuckDBPyConnection, series_id: str) -> dict[str, Any]:
    """Everything known about one series: games, drafts, and what is locked out."""
    games = con.execute(
        """
        SELECT game_number, game_key, blue_team_id, red_team_id, winner_team_id,
               duration_s, patch, started_at
        FROM games
        WHERE series_id = ?
        ORDER BY game_number
        """,
        [series_id],
    ).fetchall()
    if not games:
        return {"series_id": series_id, "status": "not_found"}

    draft = con.execute(
        """
        SELECT d.game_number, d.team_id, d.side, d.action, d.order_index,
               d.character_id, COALESCE(c.name, d.character_name) AS name, c.role
        FROM draft_actions d
        LEFT JOIN characters c USING (character_id)
        WHERE d.series_id = ?
        ORDER BY d.game_number, d.action DESC, d.order_index
        """,
        [series_id],
    ).fetchall()

    per_game: dict[int, list[dict[str, Any]]] = {}
    picked: set[str] = set()
    for row in draft:
        entry = {
            "team_id": row[1],
            "side": row[2],
            "action": row[3],
            "order_index": int(row[4]) if row[4] is not None else None,
            "character_id": row[5],
            "name": row[6],
            "role": row[7],
        }
        per_game.setdefault(int(row[0]), []).append(entry)
        if row[3] == "pick" and row[5]:
            picked.add(row[5])

    return {
        "series_id": series_id,
        "status": "ok",
        "games": [
            {
                "game_number": int(game[0]),
                "game_key": game[1],
                "blue_team_id": game[2],
                "red_team_id": game[3],
                "winner_team_id": game[4],
                "duration_min": round(game[5] / 60.0, 1) if game[5] else None,
                "patch": game[6],
                "started_at": game[7].isoformat() if game[7] else None,
                "draft": per_game.get(int(game[0]), []),
            }
            for game in games
        ],
        "champions_used": sorted(picked),
        "fearless_locked_out": len(picked),
    }
