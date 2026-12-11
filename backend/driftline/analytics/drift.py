"""The Drift Radar: what changed about this opponent, and when.

This is the module the product is named for. For every team crossed with every
supported metric it produces one finding that answers four questions in order:

1. **Is this a stable habit or a recent change?** The change-point segmentation
   decides, and the answer is a probability, not a flag.
2. **What is the team doing now?** The current regime's rate with a Wilson
   interval, which is a different and more useful number than the career
   average when a team has changed.
3. **Is that unusual?** The same rate compared against the league baseline, so
   "63%" becomes "63% against a league average of 42%".
4. **Which games should I watch?** The games on either side of the boundary,
   with dates and opponents, so a flag turns into a VOD review list rather than
   a number to take on faith.

Findings are ranked by how much they should change a coach's preparation:
confidence in the change, the size of the shift, and how recent it is. A
certain change of two percentage points that happened forty games ago ranks
below a probable change of twenty points that happened last week.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import duckdb

from ..config import Settings
from . import changepoint as cp
from .features import drift_metric_keys, league_baseline, metric_series
from .metrics import METRICS_BY_KEY, Metric
from .stats import Rate, intervals_overlap, wilson

LOGGER = logging.getLogger("driftline.analytics.drift")

STATUS_CONFIRMED = "shift_confirmed"
STATUS_POSSIBLE = "shift_possible"
STATUS_WATCH = "watch"
STATUS_STABLE = "stable"
STATUS_INSUFFICIENT = "insufficient_sample"

#: Tier boundaries on the posterior probability of a regime change.
#:
#: Three tiers rather than a single flag, because the detector is deliberately
#: conservative and a binary verdict would throw away its most useful output.
#: Scanning every game for a boundary costs real statistical power: a
#: pre-specified test of "did they change at game 34" needs far less evidence
#: than "did they change anywhere", and the search penalty is what keeps the
#: false-positive rate near 1%. The cost is that a genuine shift of twenty-odd
#: points in a contested event can land at 30% confidence rather than 90%.
#: Hiding that as "stable" would be the wrong trade for a coach, so it is shown
#: as something to watch, and :func:`compare_windows` exists for when there is
#: a specific hypothesis worth testing properly.
POSSIBLE_THRESHOLD = 0.50
WATCH_THRESHOLD = 0.25

#: A change older than this many games is treated as settled history: still
#: reported, but it no longer competes for the top of the radar.
RECENCY_WINDOW = 20


@dataclass
class DriftFinding:
    team_id: str
    metric: Metric
    status: str
    observations: int
    prob_change: float

    overall: Rate | None = None
    current: Rate | None = None
    previous: Rate | None = None

    league_rate: float = 0.0
    league_trials: int = 0
    vs_league: float = 0.0
    league_separated: bool = False

    #: Index into this metric's observation series, which is *not* the team's
    #: game number. A metric scored on blue side only has roughly half as many
    #: observations as the team has games, so the two indices diverge. Only
    #: ``change_team_game_index`` and ``change_game`` are safe to show a user.
    change_index: int | None = None
    #: The team's own game number at the boundary, taken from the game context.
    change_team_game_index: int | None = None
    change_game: dict[str, Any] | None = None
    #: Timing interval, in team game numbers.
    change_window: tuple[int | None, int | None] = (None, None)
    delta: float = 0.0
    #: Team games played since the change, which is what "eight games ago"
    #: means to a coach.
    games_since_change: int | None = None
    #: Observations of this metric since the change, which is what the
    #: statistics are actually based on.
    observations_since_change: int | None = None

    segments: list[dict[str, Any]] = field(default_factory=list)
    boundary_posterior: list[float] = field(default_factory=list)
    series: list[dict[str, Any]] = field(default_factory=list)
    review_games: list[dict[str, Any]] = field(default_factory=list)
    segment_count_posterior: list[float] = field(default_factory=list)

    #: Filled in by ``persistence.attach_reliability``.
    reliability: dict[str, Any] | None = None
    priority: float = 0.0
    headline: str = ""

    def as_dict(self, include_series: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "team_id": self.team_id,
            "metric": self.metric.key,
            "metric_label": self.metric.label,
            "metric_group": self.metric.group,
            "family": self.metric.family,
            "unit": self.metric.unit,
            "status": self.status,
            "observations": self.observations,
            "prob_change": round(self.prob_change, 4),
            "headline": self.headline,
            "interpretation": self.metric.interpretation,
            "priority": round(self.priority, 5),
            "league_rate": round(self.league_rate, 4),
            "league_trials": self.league_trials,
            "vs_league": round(self.vs_league, 4),
            "league_separated": self.league_separated,
            "delta": round(self.delta, 4),
            "change_index": self.change_index,
            "change_team_game_index": self.change_team_game_index,
            "change_window": {
                "low": self.change_window[0],
                "high": self.change_window[1],
            },
            "games_since_change": self.games_since_change,
            "observations_since_change": self.observations_since_change,
            "change_game": self.change_game,
            "overall": self.overall.as_dict() if self.overall else None,
            "current": self.current.as_dict() if self.current else None,
            "previous": self.previous.as_dict() if self.previous else None,
            "segments": self.segments,
            "segment_count_posterior": [round(p, 4) for p in self.segment_count_posterior],
            "review_games": self.review_games,
            "reliability": self.reliability,
        }
        if include_series:
            payload["series"] = self.series
            payload["boundary_posterior"] = [round(p, 4) for p in self.boundary_posterior]
        return payload


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


def analyse_team_metric(
    con: duckdb.DuckDBPyConnection,
    team_id: str,
    metric_key: str,
    settings: Settings,
) -> DriftFinding:
    """Run the full drift analysis for one team and one metric."""
    metric = METRICS_BY_KEY[metric_key]
    values, trials, context = metric_series(con, team_id, metric_key)
    observations = len(values)

    finding = DriftFinding(
        team_id=team_id,
        metric=metric,
        status=STATUS_INSUFFICIENT,
        observations=observations,
        prob_change=0.0,
        series=context,
    )

    minimum = max(settings.min_sample, metric.min_sample)
    if observations < minimum:
        finding.headline = (
            f"Only {observations} game{'s' if observations != 1 else ''} on record; "
            f"{minimum} needed before this is scored."
        )
        return finding

    league_rate, _league_successes, league_trials = league_baseline(con, metric_key)
    finding.league_rate = league_rate
    finding.league_trials = league_trials

    result = cp.segment(
        values,
        trials if metric.family == "binomial" else None,
        family=metric.family,
        threshold=settings.changepoint_threshold,
        min_segment=4,
    )
    finding.prob_change = result.prob_change
    finding.segments = [s.as_dict() for s in result.segments]
    finding.boundary_posterior = result.boundary_posterior
    finding.segment_count_posterior = result.segment_count_posterior

    finding.overall = _rate_of(values, trials, metric)
    current = result.current_segment
    if current is not None:
        finding.current = _rate_of(
            values[current.start : current.end],
            trials[current.start : current.end],
            metric,
        )

    boundary = result.latest or result.best_candidate
    if result.change_points:
        finding.status = STATUS_CONFIRMED
    elif result.prob_change >= POSSIBLE_THRESHOLD:
        finding.status = STATUS_POSSIBLE
    elif result.prob_change >= WATCH_THRESHOLD:
        finding.status = STATUS_WATCH
    else:
        finding.status = STATUS_STABLE

    if boundary is not None and finding.status != STATUS_STABLE:
        finding.change_index = boundary.index
        finding.delta = boundary.delta
        finding.observations_since_change = max(0, observations - boundary.index)
        finding.previous = _rate_of(
            values[: boundary.index], trials[: boundary.index], metric
        )
        if finding.current is None or not result.change_points:
            finding.current = _rate_of(
                values[boundary.index :], trials[boundary.index :], metric
            )
        if 0 <= boundary.index < len(context):
            finding.change_game = context[boundary.index]
            finding.change_team_game_index = context[boundary.index]["team_game_index"]
        finding.change_window = _window_in_team_games(context, boundary)
        if finding.change_team_game_index is not None and context:
            latest = context[-1]["team_game_index"]
            finding.games_since_change = max(0, latest - finding.change_team_game_index)
        finding.review_games = _review_window(context, boundary.index)

    reference = finding.current or finding.overall
    if reference is not None and metric.family == "binomial" and league_trials > 0:
        finding.vs_league = reference.point - league_rate
        league_interval = wilson(
            int(round(league_rate * league_trials)), league_trials, reference.confidence
        )
        finding.league_separated = not intervals_overlap(reference, league_interval)
    elif reference is not None:
        finding.vs_league = reference.point - league_rate

    finding.priority = _priority(finding)
    finding.headline = _headline(finding)
    return finding


def _rate_of(
    values: list[float], trials: list[float], metric: Metric, confidence: float = 0.95
) -> Rate | None:
    """Summarise a window as a rate, or as a mean for continuous metrics."""
    if not values:
        return None
    if metric.family == "binomial":
        successes = int(round(sum(values)))
        total = int(round(sum(trials))) if trials else len(values)
        if total <= 0:
            return None
        return wilson(min(successes, total), total, confidence)

    # Continuous metrics reuse the Rate container so the API shape stays
    # uniform. ``successes`` is meaningless here and is set to the count.
    count = len(values)
    mean = sum(values) / count
    if count > 1:
        variance = sum((v - mean) ** 2 for v in values) / (count - 1)
        stderr = (variance / count) ** 0.5
        half = 1.96 * stderr
    else:
        half = 0.0
    return Rate(
        successes=count,
        trials=count,
        point=mean,
        low=mean - half,
        high=mean + half,
        confidence=confidence,
    )


def _window_in_team_games(
    context: list[dict[str, Any]], boundary: cp.ChangePoint
) -> tuple[int | None, int | None]:
    """Translate the detector's timing interval into the team's game numbers."""
    if not context:
        return (None, None)

    def lookup(position: int | None) -> int | None:
        if position is None:
            return None
        clamped = max(0, min(len(context) - 1, position))
        return context[clamped]["team_game_index"]

    return (lookup(boundary.position_low), lookup(boundary.position_high))


def _review_window(
    context: list[dict[str, Any]], index: int, span: int = 3
) -> list[dict[str, Any]]:
    """Games either side of the boundary, tagged for a VOD review queue.

    A drift flag that cannot be checked is a number to argue about. These rows
    give an analyst the exact games to watch, and which side of the change each
    one sits on.
    """
    low = max(0, index - span)
    high = min(len(context), index + span)
    rows: list[dict[str, Any]] = []
    for position in range(low, high):
        row = dict(context[position])
        row["regime"] = "before" if position < index else "after"
        row["is_boundary"] = position == index
        rows.append(row)
    return rows


def _priority(finding: DriftFinding) -> float:
    """Rank findings by how much they should change preparation."""
    if finding.status in (STATUS_STABLE, STATUS_INSUFFICIENT):
        # A stable tendency still matters when it is far from the league norm:
        # that is the classic scouting read, and it should not be buried.
        return 0.25 * abs(finding.vs_league) * (1.0 if finding.league_separated else 0.4)

    magnitude = abs(finding.delta)
    if finding.metric.family == "continuous" and finding.metric.unit == "min":
        # Put a shift in minutes on the same 0-to-1 scale as a proportion.
        # Six minutes of game length is about as large a change as a team
        # makes, so that is the top of the scale.
        magnitude = min(1.0, magnitude / 6.0)

    recency = 1.0
    if finding.games_since_change is not None and finding.games_since_change > RECENCY_WINDOW:
        recency = max(0.35, RECENCY_WINDOW / finding.games_since_change)

    confidence = finding.prob_change
    support = 1.0
    if finding.reliability:
        skill = finding.reliability.get("skill")
        if isinstance(skill, (int, float)):
            support = 0.6 + 0.8 * max(0.0, min(1.0, float(skill)))
    return confidence * magnitude * recency * support


def format_value(value: float, metric: Metric) -> str:
    """Render a metric value the way a coach would say it."""
    if metric.family == "binomial" or metric.unit == "share":
        return f"{value * 100:.0f}%"
    if metric.unit == "min":
        return f"{value:.1f} min"
    return f"{value:.2f}{(' ' + metric.unit) if metric.unit else ''}"


def _headline(finding: DriftFinding) -> str:
    """One sentence a coach can read without decoding the statistics."""
    metric = finding.metric
    current = finding.current or finding.overall
    if current is None:
        return "No data."

    now = format_value(current.point, metric)
    league = format_value(finding.league_rate, metric)

    if finding.status == STATUS_INSUFFICIENT:
        return f"Not enough games to score {metric.label.lower()}."

    if finding.status == STATUS_STABLE:
        comparison = "in line with" if not finding.league_separated else (
            "above" if finding.vs_league > 0 else "below"
        )
        return (
            f"{metric.label} has been stable at {now}, {comparison} the league's {league}."
        )

    previous = finding.previous
    if previous is None:
        return f"{metric.label} may have shifted; now {now} against a league average of {league}."

    was = format_value(previous.point, metric)
    when = finding.games_since_change
    timing = f"over their last {when} games" if when else "very recently"
    verb = {
        STATUS_CONFIRMED: "has changed",
        STATUS_POSSIBLE: "may have changed",
        STATUS_WATCH: "shows early signs of changing",
    }.get(finding.status, "may have changed")
    certainty = f"{finding.prob_change * 100:.0f}% confidence"
    return (
        f"{metric.label} {verb} from {was} to {now} {timing} "
        f"({certainty}); league average is {league}."
    )


# ---------------------------------------------------------------------------
# Team and league views
# ---------------------------------------------------------------------------


def analyse_team(
    con: duckdb.DuckDBPyConnection,
    team_id: str,
    settings: Settings,
    metric_keys: list[str] | None = None,
) -> list[DriftFinding]:
    """All findings for one team, ranked."""
    keys = metric_keys or drift_metric_keys(con)
    findings = [analyse_team_metric(con, team_id, key, settings) for key in keys]
    findings.sort(key=lambda f: -f.priority)
    return findings


def league_radar(
    con: duckdb.DuckDBPyConnection,
    settings: Settings,
    metric_keys: list[str] | None = None,
    limit: int = 40,
) -> list[DriftFinding]:
    """The highest-priority findings across every team.

    This is the view a head coach opens on a Monday: not "tell me about one
    opponent" but "what moved in the league last week".
    """
    keys = metric_keys or drift_metric_keys(con)
    team_ids = [
        row[0]
        for row in con.execute(
            "SELECT team_id FROM team_games GROUP BY 1 HAVING COUNT(*) >= ? ORDER BY 1",
            [settings.min_sample],
        ).fetchall()
    ]
    findings: list[DriftFinding] = []
    for team_id in team_ids:
        for key in keys:
            finding = analyse_team_metric(con, team_id, key, settings)
            if finding.status in (STATUS_CONFIRMED, STATUS_POSSIBLE, STATUS_WATCH):
                findings.append(finding)
    findings.sort(key=lambda f: -f.priority)
    return findings[:limit]


# ---------------------------------------------------------------------------
# Pre-specified window comparison
# ---------------------------------------------------------------------------


def compare_windows(
    con: duckdb.DuckDBPyConnection,
    team_id: str,
    metric_key: str,
    split_at: int | None = None,
    recent_games: int | None = None,
    patch: str | None = None,
) -> dict[str, Any]:
    """Compare two windows of a team's history at a split the *user* chooses.

    This is the companion to automatic detection, and it exists because of a
    real statistical trade-off rather than as a convenience. The radar scans
    every game for a boundary, and paying for that search is what keeps its
    false-positive rate near 1%; the price is power. When a coach already has a
    hypothesis, there is no search to pay for, and a pre-specified two-sample
    test on the same data can resolve a shift the scan reports at 30%.

    The split can be given three ways: an explicit team game number, a count of
    recent games, or the patch the team moved onto. All three are the analyst's
    hypothesis, declared before looking.
    """
    metric = METRICS_BY_KEY[metric_key]
    values, trials, context = metric_series(con, team_id, metric_key)
    if not values:
        return {
            "team_id": team_id,
            "metric": metric_key,
            "status": "no_data",
            "message": f"No {metric.label.lower()} observations for this team.",
        }

    boundary, basis = _resolve_split(context, values, split_at, recent_games, patch)
    if boundary is None:
        return {
            "team_id": team_id,
            "metric": metric_key,
            "status": "no_split",
            "message": "Could not place the requested split inside this team's history.",
            "basis": basis,
        }
    if boundary < 3 or len(values) - boundary < 3:
        return {
            "team_id": team_id,
            "metric": metric_key,
            "status": "window_too_small",
            "message": (
                "Each side of the split needs at least three observations; "
                f"this split gives {boundary} and {len(values) - boundary}."
            ),
            "basis": basis,
        }

    before = _rate_of(values[:boundary], trials[:boundary], metric)
    after = _rate_of(values[boundary:], trials[boundary:], metric)
    assert before is not None and after is not None

    payload: dict[str, Any] = {
        "team_id": team_id,
        "metric": metric_key,
        "metric_label": metric.label,
        "family": metric.family,
        "unit": metric.unit,
        "status": "ok",
        "basis": basis,
        "split_index": boundary,
        "split_team_game_index": context[boundary]["team_game_index"],
        "split_game": context[boundary],
        "before": before.as_dict(),
        "after": after.as_dict(),
        "delta": round(after.point - before.point, 4),
        "separated": not intervals_overlap(before, after),
        "before_label": format_value(before.point, metric),
        "after_label": format_value(after.point, metric),
    }

    if metric.family == "binomial":
        from .stats import two_proportion_z

        z, p_value = two_proportion_z(
            before.successes, before.trials, after.successes, after.trials
        )
        payload["test"] = "two-proportion z"
        payload["z"] = round(z, 3)
        payload["p_value"] = round(p_value, 5)
    else:
        z, p_value = _welch(values[:boundary], values[boundary:])
        payload["test"] = "Welch t"
        payload["t"] = round(z, 3)
        payload["p_value"] = round(p_value, 5)

    payload["verdict"] = _verdict(payload["p_value"], payload["delta"], metric)
    return payload


def _resolve_split(
    context: list[dict[str, Any]],
    values: list[float],
    split_at: int | None,
    recent_games: int | None,
    patch: str | None,
) -> tuple[int | None, str]:
    """Translate a user-chosen split into an index into the metric series."""
    if patch:
        for position, row in enumerate(context):
            if row.get("patch") == patch:
                return (position, f"first game on patch {patch}")
        return (None, f"patch {patch} not found in this team's history")

    if recent_games:
        boundary = len(values) - recent_games
        if boundary <= 0:
            return (None, f"team has only {len(values)} observations")
        return (boundary, f"last {recent_games} observations against everything earlier")

    if split_at is not None:
        for position, row in enumerate(context):
            if row["team_game_index"] >= split_at:
                return (position, f"from team game {split_at} onward")
        return (None, f"team game {split_at} is beyond this team's history")

    boundary = max(1, len(values) // 2)
    return (boundary, "midpoint of available history")


def _welch(a: list[float], b: list[float]) -> tuple[float, float]:
    """Welch's t test with a normal approximation to the tail."""
    import math

    from .stats import _normal_cdf

    n_a, n_b = len(a), len(b)
    if n_a < 2 or n_b < 2:
        return (0.0, 1.0)
    mean_a, mean_b = sum(a) / n_a, sum(b) / n_b
    var_a = sum((v - mean_a) ** 2 for v in a) / (n_a - 1)
    var_b = sum((v - mean_b) ** 2 for v in b) / (n_b - 1)
    denominator = var_a / n_a + var_b / n_b
    if denominator <= 0:
        return (0.0, 1.0)
    t = (mean_b - mean_a) / math.sqrt(denominator)
    return (t, 2.0 * (1.0 - _normal_cdf(abs(t))))


def _verdict(p_value: float, delta: float, metric: Metric) -> str:
    direction = "up" if delta > 0 else "down"
    size = format_value(abs(delta), metric)
    if p_value < 0.01:
        return f"Clear change: {direction} {size} (p < 0.01)."
    if p_value < 0.05:
        return f"Change supported: {direction} {size} (p = {p_value:.3f})."
    if p_value < 0.15:
        return f"Suggestive only: {direction} {size} (p = {p_value:.3f}). Needs more games."
    return f"No support for a change at this split (p = {p_value:.2f})."
