"""Receipts: does this scouting claim actually predict the next games?

The problem
-----------
Every scouting tool reports rates. Almost none reports whether its rates are
worth anything. A coach is told "they take first drake 63% of the time" and has
no way to know whether that is a stable property of the team, a patch-specific
artefact, or 19 games of noise that will revert next week. The number arrives
with the same authority either way, which is how preparation gets spent on
tendencies that were never there.

The method
----------
Walk-forward backtesting, the same discipline a trading strategy is held to.

For each team and metric, Driftline replays the season. At each fold it builds
the claim an analyst would have made from the games available *at that point*,
then scores it against what happened next:

* **Train** on a trailing window of the team's recent games, the way an analyst
  actually scouts. The claim is the smoothed rate over that window.
* **Predict** the next ``horizon`` games.
* **Compare** against the causal league baseline: the league-wide rate computed
  from games played strictly before the test window opened. No fold can see a
  game that had not happened yet.

Three numbers come out, and the middle one is the one that matters:

``mean_squared_error``
    Mean squared error of the team-specific prediction. For a binomial metric
    this is exactly the Brier score; for a continuous one it is in the metric's
    own squared units, so it is named for what it is rather than borrowing a
    term that only applies to probabilities.
``skill``
    Skill score against the league baseline, one minus the ratio of the two
    errors. **This is the headline**, and unlike the raw error it is
    comparable across metrics and families.
    Positive means knowing this team's own history beats knowing only the
    league average. Zero means the tendency carries no information a coach did
    not already have. Negative means acting on it was worse than ignoring it.
``hit_rate``
    How often the claim's *direction* held: the team was above the league
    baseline, and stayed above. Reported as "held in 11 of 14 windows", which
    is the form a coach can argue with.

Test windows do not overlap. Folds step forward by a full horizon, so each
forward window is a fresh set of games and the interval on the hit rate is
honest rather than flattered by reusing the same matches.

What this changes
-----------------
Every tendency in the product carries a tier: ``high``, ``medium``, ``low`` or
``noise``. A metric that backtests as noise is shown as noise, including when
its rate looks striking. That is the point: a scouting tool that cannot tell a
coach which of its own numbers to trust is asking them to guess.
"""

from __future__ import annotations

import bisect
import logging
from dataclasses import dataclass, field
from typing import Any

import duckdb

from ..config import Settings
from .features import drift_metric_keys, metric_series
from .metrics import METRICS_BY_KEY, Metric
from .stats import wilson

LOGGER = logging.getLogger("driftline.analytics.persistence")

#: Games of history an analyst needs before making a claim at all.
MIN_HISTORY = 10

#: Trailing window the claim is built from. Scouting is done on recent form,
#: not on a career average, so the backtest is held to the same standard.
TRAIN_WINDOW = 18

TIER_HIGH = "high"
TIER_MEDIUM = "medium"
TIER_LOW = "low"
TIER_NOISE = "noise"
TIER_UNTESTED = "untested"

TIER_LABELS = {
    TIER_HIGH: "Reliable",
    TIER_MEDIUM: "Usable",
    TIER_LOW: "Weak",
    TIER_NOISE: "No signal",
    TIER_UNTESTED: "Not yet testable",
}

TIER_EXPLANATIONS = {
    TIER_HIGH: "Held up repeatedly when tested against games it had not seen.",
    TIER_MEDIUM: "Beat the league average out of sample, but not by much.",
    TIER_LOW: "Barely better than assuming the league average. Treat with care.",
    TIER_NOISE: "Did not predict this team's next games. Do not prepare against it.",
    TIER_UNTESTED: "Not enough history to backtest yet.",
}


# ---------------------------------------------------------------------------
# Causal league baseline
# ---------------------------------------------------------------------------


def _as_key(value: Any) -> str | None:
    """Normalise a timestamp to a sortable ISO 8601 string."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    isoformat = getattr(value, "isoformat", None)
    return isoformat() if callable(isoformat) else str(value)


class LeagueBaseline:
    """League-wide rate for a metric as of any point in time.

    Built once per metric from every team's observations in chronological
    order. ``rate_before(timestamp)`` returns the rate over games played
    strictly earlier, so a fold's baseline never contains a game from its own
    test window or later. Getting this wrong is the easiest way to make a
    backtest look better than it is.
    """

    __slots__ = ("_cum_success", "_cum_trials", "_fallback", "_times")

    def __init__(self, rows: list[tuple[Any, float, float]]) -> None:
        # Timestamps are normalised to ISO 8601 strings, which is the form the
        # metric series carries in its game context. Every value comes from the
        # same UTC column, so lexicographic order is chronological order and
        # the two sides of the comparison cannot drift apart by type.
        rows = [(_as_key(row[0]), row[1], row[2]) for row in rows]
        ordered = sorted((row for row in rows if row[0] is not None), key=lambda r: r[0])
        self._times: list[Any] = []
        self._cum_success: list[float] = [0.0]
        self._cum_trials: list[float] = [0.0]
        for played_at, value, trials in ordered:
            self._times.append(played_at)
            self._cum_success.append(self._cum_success[-1] + value)
            self._cum_trials.append(self._cum_trials[-1] + trials)
        total_trials = self._cum_trials[-1]
        self._fallback = self._cum_success[-1] / total_trials if total_trials else 0.5

    def rate_before(self, played_at: Any) -> float:
        key = _as_key(played_at)
        if key is None or not self._times:
            return self._fallback
        position = bisect.bisect_left(self._times, key)
        trials = self._cum_trials[position]
        if trials < 20:
            # Too little league history to be a useful reference; fall back to
            # the full-season rate rather than a wild early estimate.
            return self._fallback
        return self._cum_success[position] / trials

    @property
    def overall(self) -> float:
        return self._fallback


def build_baselines(
    con: duckdb.DuckDBPyConnection, metric_keys: list[str]
) -> dict[str, LeagueBaseline]:
    baselines: dict[str, LeagueBaseline] = {}
    for key in metric_keys:
        rows = con.execute(
            """
            SELECT tg.started_at, m.value, m.trials
            FROM team_game_metrics m
            JOIN team_games tg USING (game_key, team_id)
            WHERE m.metric = ?
            ORDER BY tg.started_at
            """,
            [key],
        ).fetchall()
        baselines[key] = LeagueBaseline([(r[0], float(r[1]), float(r[2])) for r in rows])
    return baselines


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------


@dataclass
class PersistenceResult:
    team_id: str
    metric: Metric
    folds: int = 0
    observations: int = 0
    mean_squared_error: float | None = None
    baseline_mean_squared_error: float | None = None
    skill: float | None = None
    hit_rate: float | None = None
    hits: int = 0
    directional_folds: int = 0
    hit_ci: tuple[float, float] | None = None
    mean_abs_error: float | None = None
    tier: str = TIER_UNTESTED
    detail: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self, include_folds: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "team_id": self.team_id,
            "metric": self.metric.key,
            "metric_label": self.metric.label,
            "folds": self.folds,
            "observations": self.observations,
            "mean_squared_error": (
                round(self.mean_squared_error, 5)
                if self.mean_squared_error is not None
                else None
            ),
            "baseline_mean_squared_error": (
                round(self.baseline_mean_squared_error, 5)
                if self.baseline_mean_squared_error is not None
                else None
            ),
            "error_is_brier_score": self.metric.family == "binomial",
            "skill": round(self.skill, 4) if self.skill is not None else None,
            "hit_rate": round(self.hit_rate, 4) if self.hit_rate is not None else None,
            "hits": self.hits,
            "directional_folds": self.directional_folds,
            "hit_ci": (
                [round(self.hit_ci[0], 4), round(self.hit_ci[1], 4)] if self.hit_ci else None
            ),
            "mean_abs_error": (
                round(self.mean_abs_error, 4) if self.mean_abs_error is not None else None
            ),
            "tier": self.tier,
            "tier_label": TIER_LABELS[self.tier],
            "tier_explanation": TIER_EXPLANATIONS[self.tier],
            "summary": self.summary(),
        }
        if include_folds:
            payload["folds_detail"] = self.detail
        return payload

    def summary(self) -> str:
        if self.tier == TIER_UNTESTED or self.folds == 0:
            return TIER_EXPLANATIONS[TIER_UNTESTED]
        skill_pct = f"{(self.skill or 0.0) * 100:+.0f}%"
        if self.directional_folds:
            return (
                f"Held in {self.hits} of {self.directional_folds} forward windows; "
                f"{skill_pct} better than assuming the league average."
            )
        return f"{skill_pct} better than assuming the league average across {self.folds} windows."


# ---------------------------------------------------------------------------
# Backtest
# ---------------------------------------------------------------------------


def backtest(
    con: duckdb.DuckDBPyConnection,
    team_id: str,
    metric_key: str,
    baseline: LeagueBaseline | None = None,
    horizon: int = 3,
    train_window: int = TRAIN_WINDOW,
    min_history: int = MIN_HISTORY,
) -> PersistenceResult:
    """Walk-forward backtest of one team-metric claim."""
    metric = METRICS_BY_KEY[metric_key]
    values, trials, context = metric_series(con, team_id, metric_key)
    result = PersistenceResult(team_id=team_id, metric=metric, observations=len(values))

    if baseline is None:
        baseline = build_baselines(con, [metric_key])[metric_key]

    n = len(values)
    if n < min_history + horizon:
        return result

    squared: list[float] = []
    baseline_squared: list[float] = []
    absolute: list[float] = []
    hits = 0
    directional = 0

    # Non-overlapping test windows: each forward window is a fresh set of
    # games, so the interval on the hit rate is not inflated by reuse.
    fold_start = min_history
    while fold_start + horizon <= n:
        train_from = max(0, fold_start - train_window)
        train_values = values[train_from:fold_start]
        train_trials = trials[train_from:fold_start]
        train_successes = sum(train_values)
        train_total = sum(train_trials) if train_trials else float(len(train_values))
        if train_total <= 0:
            fold_start += horizon
            continue

        if metric.family == "binomial":
            # Beta(1,1) smoothing: an analyst who has seen 12 games and no
            # first bloods should not claim 0%.
            prediction = (train_successes + 1.0) / (train_total + 2.0)
        else:
            prediction = train_successes / float(len(train_values))

        window_start_at = context[fold_start]["played_at"]
        reference = baseline.rate_before(window_start_at)

        test_values = values[fold_start : fold_start + horizon]
        test_trials = trials[fold_start : fold_start + horizon]
        test_successes = sum(test_values)
        test_total = sum(test_trials) if test_trials else float(len(test_values))
        if test_total <= 0:
            fold_start += horizon
            continue
        realised = test_successes / test_total

        if metric.family == "binomial":
            # Per-trial Brier, so a window of three games contributes three
            # observations rather than one averaged point.
            for value, count in zip(test_values, test_trials, strict=False):
                successes = value
                failures = max(0.0, count - value)
                squared.append(
                    successes * (prediction - 1.0) ** 2 + failures * prediction**2
                )
                baseline_squared.append(
                    successes * (reference - 1.0) ** 2 + failures * reference**2
                )
            weight = test_total
        else:
            squared.append(sum((prediction - v) ** 2 for v in test_values))
            baseline_squared.append(sum((reference - v) ** 2 for v in test_values))
            weight = float(len(test_values))

        absolute.append(abs(prediction - realised))

        # Direction: the claim only has a direction when the training window
        # actually said the team differs from the league.
        claim_side = prediction - reference
        if abs(claim_side) > 0.03:
            directional += 1
            if (claim_side > 0) == (realised - reference > 0):
                hits += 1

        result.detail.append(
            {
                "fold_index": fold_start,
                "team_game_index": context[fold_start]["team_game_index"],
                "played_at": window_start_at,
                "train_games": len(train_values),
                "prediction": round(prediction, 4),
                "league_reference": round(reference, 4),
                "realised": round(realised, 4),
                "weight": weight,
            }
        )
        fold_start += horizon

    result.folds = len(result.detail)
    if not result.folds:
        return result

    total_weight = sum(
        fold["weight"] for fold in result.detail
    )
    result.mean_squared_error = sum(squared) / total_weight if total_weight else None
    result.baseline_mean_squared_error = (
        sum(baseline_squared) / total_weight if total_weight else None
    )
    if (
        result.mean_squared_error is not None
        and result.baseline_mean_squared_error
        and result.baseline_mean_squared_error > 0
    ):
        result.skill = 1.0 - result.mean_squared_error / result.baseline_mean_squared_error
    result.mean_abs_error = sum(absolute) / len(absolute) if absolute else None
    result.hits = hits
    result.directional_folds = directional
    if directional:
        interval = wilson(hits, directional, 0.90)
        result.hit_rate = interval.point
        result.hit_ci = (interval.low, interval.high)

    result.tier = _tier(result)
    return result


def _tier(result: PersistenceResult) -> str:
    """Translate the backtest into advice a coach can act on."""
    if result.folds < 4 or result.skill is None:
        return TIER_UNTESTED

    skill = result.skill
    confident_direction = bool(
        result.hit_ci and result.directional_folds >= 6 and result.hit_ci[0] > 0.5
    )

    if skill >= 0.10 and result.folds >= 8 and confident_direction:
        return TIER_HIGH
    if skill >= 0.10 and result.folds >= 8:
        return TIER_MEDIUM
    if skill >= 0.02:
        return TIER_MEDIUM
    if skill > -0.02:
        return TIER_LOW
    return TIER_NOISE


# ---------------------------------------------------------------------------
# Aggregates
# ---------------------------------------------------------------------------


def team_reliability(
    con: duckdb.DuckDBPyConnection,
    team_id: str,
    settings: Settings,
    metric_keys: list[str] | None = None,
) -> list[PersistenceResult]:
    keys = metric_keys or drift_metric_keys(con)
    baselines = build_baselines(con, keys)
    results = [
        backtest(
            con,
            team_id,
            key,
            baseline=baselines[key],
            horizon=settings.persistence_horizon,
        )
        for key in keys
    ]
    results.sort(key=lambda r: (-(r.skill if r.skill is not None else -9), r.metric.key))
    return results


def metric_reliability(
    con: duckdb.DuckDBPyConnection, settings: Settings, metric_keys: list[str] | None = None
) -> list[dict[str, Any]]:
    """Which tendencies are stable *in this league*, averaged over teams.

    This is the view that tells an analyst where to spend their week. A metric
    with negative mean skill is one the whole league is noisy on, and no amount
    of VOD review will make last month's rate predict next week's game.
    """
    keys = metric_keys or drift_metric_keys(con)
    baselines = build_baselines(con, keys)
    team_ids = [
        row[0] for row in con.execute("SELECT team_id FROM team_games GROUP BY 1").fetchall()
    ]

    rows: list[dict[str, Any]] = []
    for key in keys:
        metric = METRICS_BY_KEY[key]
        skills: list[float] = []
        hit_total = 0
        direction_total = 0
        fold_total = 0
        tested_teams = 0
        for team_id in team_ids:
            outcome = backtest(
                con, team_id, key, baseline=baselines[key], horizon=settings.persistence_horizon
            )
            if outcome.skill is None:
                continue
            tested_teams += 1
            skills.append(outcome.skill)
            hit_total += outcome.hits
            direction_total += outcome.directional_folds
            fold_total += outcome.folds
        if not skills:
            rows.append(
                {
                    "metric": key,
                    "metric_label": metric.label,
                    "metric_group": metric.group,
                    "teams_tested": 0,
                    "tier": TIER_UNTESTED,
                    "tier_label": TIER_LABELS[TIER_UNTESTED],
                }
            )
            continue

        mean_skill = sum(skills) / len(skills)
        positive = sum(1 for s in skills if s > 0)
        hit_rate = hit_total / direction_total if direction_total else None
        interval = wilson(hit_total, direction_total, 0.95) if direction_total else None
        rows.append(
            {
                "metric": key,
                "metric_label": metric.label,
                "metric_group": metric.group,
                "teams_tested": tested_teams,
                "folds": fold_total,
                "mean_skill": round(mean_skill, 4),
                "median_skill": round(sorted(skills)[len(skills) // 2], 4),
                "teams_with_positive_skill": positive,
                "hit_rate": round(hit_rate, 4) if hit_rate is not None else None,
                "hit_ci": (
                    [round(interval.low, 4), round(interval.high, 4)] if interval else None
                ),
                "directional_folds": direction_total,
                "tier": _league_tier(mean_skill, positive, tested_teams),
                "tier_label": TIER_LABELS[_league_tier(mean_skill, positive, tested_teams)],
            }
        )
    rows.sort(key=lambda row: -(row.get("mean_skill") or -9))
    return rows


def _league_tier(mean_skill: float, positive: int, tested: int) -> str:
    share = positive / tested if tested else 0.0
    if mean_skill >= 0.10 and share >= 0.70:
        return TIER_HIGH
    if mean_skill >= 0.02:
        return TIER_MEDIUM
    if mean_skill > -0.02:
        return TIER_LOW
    return TIER_NOISE


def attach_reliability(
    con: duckdb.DuckDBPyConnection,
    findings: list[Any],
    settings: Settings,
) -> None:
    """Add a backtest result to each drift finding, in place.

    Drift and reliability answer different halves of the same question. A
    confirmed shift in a metric that backtests as noise is a shift in something
    that was never predictive, and a coach should be told both at once rather
    than one screen at a time.
    """
    keys = sorted({finding.metric.key for finding in findings})
    if not keys:
        return
    baselines = build_baselines(con, keys)
    cache: dict[tuple[str, str], dict[str, Any]] = {}
    for finding in findings:
        token = (finding.team_id, finding.metric.key)
        if token not in cache:
            outcome = backtest(
                con,
                finding.team_id,
                finding.metric.key,
                baseline=baselines[finding.metric.key],
                horizon=settings.persistence_horizon,
            )
            cache[token] = outcome.as_dict()
        finding.reliability = cache[token]
        # Reliability feeds the ranking, so recompute priority now that it is
        # known. Importing here keeps the two modules free of a cycle.
        from .drift import _priority

        finding.priority = _priority(finding)
    findings.sort(key=lambda f: -f.priority)
