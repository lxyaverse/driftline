"""Score Driftline's own analytics against ground truth.

Most analytics tools ask to be believed. This one can be checked, and
``driftline validate`` is how.

On the synthetic dataset the generator writes down what it did: which
``(team, metric)`` pairs it shifted and when, and the exact margin behind every
game result. Neither file reaches the event stream, so nothing downstream can
read the answers; they exist only so the detector can be *scored* rather than
admired. Three things get measured.

**Change-point recall and timing.** Every scripted shift is checked: did the
radar flag it, how far off was the estimated game, and did the credible
interval contain the truth. A detector that finds changes but cannot place them
is not useful for VOD review, so the timing error is reported, not just the
hit.

**False positives.** Stationary sequences are generated at the same length and
run through the detector, giving a measured false-positive rate for the
reporting threshold rather than an assumed one.

**The draft model against its own ceiling.** The generative margin says how
much of each result was knowable at draft time. Comparing the model to that
bound answers a question a test AUC on its own cannot: is this model weak, or
is the signal thin?

With GRID data there is no ground truth to score against, so the command
reports what it can measure there instead: dataset coverage, the metrics the
schema supports, and the model's held-out performance. That is a different
report, and it says so rather than pretending the synthetic numbers carry over.
"""

from __future__ import annotations

import contextlib
import json
import logging
import random
from typing import Any

import duckdb

from ..config import SOURCE_SYNTHETIC, Settings
from . import changepoint as cp
from .drift import analyse_team, compare_windows
from .features import drift_metric_keys
from .metrics import METRICS_BY_KEY
from .persistence import metric_reliability

LOGGER = logging.getLogger("driftline.analytics.validate")

#: Tolerance, in team games, for calling a change point correctly located.
TIMING_TOLERANCE = 8


def run_validation(settings: Settings, write: bool = True) -> dict[str, Any]:
    """Run every available check and return a report."""
    if not settings.db_path.exists():
        return {"status": "no_warehouse", "message": "Run 'driftline build' first."}

    manifest_path = settings.manifest_path
    source = SOURCE_SYNTHETIC
    if manifest_path.exists():
        with contextlib.suppress(json.JSONDecodeError):
            source = json.loads(manifest_path.read_text()).get("source", SOURCE_SYNTHETIC)

    report: dict[str, Any] = {"status": "ok", "source": source}

    with duckdb.connect(str(settings.db_path), read_only=True) as con:
        report["coverage"] = _coverage(con)
        report["metrics_supported"] = drift_metric_keys(con)
        report["reliability"] = metric_reliability(con, settings)

        truth_dir = settings.synthetic_dir
        changepoints_file = truth_dir / "changepoints.json"
        game_truth_file = truth_dir / "game_truth.json"

        if source == SOURCE_SYNTHETIC and changepoints_file.exists():
            report["changepoint_recall"] = _changepoint_recall(
                con, settings, json.loads(changepoints_file.read_text())
            )
            report["false_positive_rate"] = _false_positive_rate(settings)
        else:
            report["changepoint_recall"] = {
                "status": "unavailable",
                "reason": (
                    "Ground-truth change points exist only for the synthetic dataset. "
                    "On GRID data there is nothing to score recall against."
                ),
            }
            report["false_positive_rate"] = _false_positive_rate(settings)

        if source == SOURCE_SYNTHETIC and game_truth_file.exists():
            report["draft_model_ceiling"] = _draft_ceiling(
                settings, json.loads(game_truth_file.read_text())
            )
        else:
            report["draft_model_ceiling"] = {
                "status": "unavailable",
                "reason": "The generative margin exists only for the synthetic dataset.",
            }

    report["verdict"] = _verdict(report)
    if write:
        (settings.warehouse / "validation.json").write_text(
            json.dumps(report, indent=2, default=str)
        )
    return report


def _coverage(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    def scalar(sql: str) -> Any:
        row = con.execute(sql).fetchone()
        return row[0] if row else None

    return {
        "series": scalar("SELECT COUNT(*) FROM series"),
        "games": scalar("SELECT COUNT(*) FROM games"),
        "teams": scalar("SELECT COUNT(DISTINCT team_id) FROM team_games"),
        "team_games": scalar("SELECT COUNT(*) FROM team_games"),
        "draft_actions": scalar("SELECT COUNT(*) FROM draft_actions"),
        "objectives": scalar("SELECT COUNT(*) FROM objectives"),
        "kills": scalar("SELECT COUNT(*) FROM kills"),
        "metric_rows": scalar("SELECT COUNT(*) FROM team_game_metrics"),
        "games_with_winner": scalar(
            "SELECT COUNT(*) FROM games WHERE winner_team_id IS NOT NULL"
        ),
        "median_games_per_team": scalar(
            "SELECT MEDIAN(c) FROM (SELECT team_id, COUNT(*) c FROM team_games GROUP BY 1)"
        ),
        "measured_clock_share": scalar(
            """
            SELECT ROUND(
                SUM(CASE WHEN clock_source = 'state_clock' THEN 1 ELSE 0 END)
                / GREATEST(1, COUNT(*)), 4)
            FROM objectives
            """
        ),
    }


def _changepoint_recall(
    con: duckdb.DuckDBPyConnection, settings: Settings, truth: list[dict[str, Any]]
) -> dict[str, Any]:
    """Score the radar against every scripted shift."""
    rows: list[dict[str, Any]] = []
    cache: dict[str, list[Any]] = {}

    for record in truth:
        team_id = record["team_id"]
        metric_key = record["metric"]
        if metric_key not in METRICS_BY_KEY:
            continue
        if team_id not in cache:
            cache[team_id] = analyse_team(con, team_id, settings)
        finding = next(
            (f for f in cache[team_id] if f.metric.key == metric_key), None
        )
        if finding is None:
            continue

        truth_index = int(record["team_game_index"])
        found = finding.change_team_game_index
        low, high = finding.change_window
        window_contains = (
            low is not None and high is not None and low <= truth_index <= high
        )
        error = abs(found - truth_index) if found is not None else None

        # The companion pre-specified test, which is what an analyst would run
        # once the radar pointed them at a window.
        window_test = compare_windows(con, team_id, metric_key, split_at=truth_index)

        rows.append(
            {
                "team_id": team_id,
                "team_name": record.get("team_name"),
                "metric": metric_key,
                "metric_label": METRICS_BY_KEY[metric_key].label,
                "truth_team_game_index": truth_index,
                "latent_rate_before": record.get("rate_before"),
                "latent_rate_after": record.get("rate_after"),
                "status": finding.status,
                "prob_change": round(finding.prob_change, 4),
                "found_team_game_index": found,
                "timing_error_games": error,
                "credible_window": {"low": low, "high": high},
                "truth_inside_window": window_contains,
                "observed_before": (
                    round(finding.previous.point, 4) if finding.previous else None
                ),
                "observed_after": (
                    round(finding.current.point, 4) if finding.current else None
                ),
                "window_test_p_value": window_test.get("p_value"),
                "window_test_verdict": window_test.get("verdict"),
            }
        )

    confirmed = sum(1 for row in rows if row["status"] == "shift_confirmed")
    flagged = sum(
        1 for row in rows if row["status"] in ("shift_confirmed", "shift_possible")
    )
    surfaced = sum(
        1
        for row in rows
        if row["status"] in ("shift_confirmed", "shift_possible", "watch")
    )
    located = sum(
        1
        for row in rows
        if row["timing_error_games"] is not None
        and row["timing_error_games"] <= TIMING_TOLERANCE
    )
    # Explicit None check: a p-value of exactly 0.0 is falsy, and an `or`
    # default silently turned the strongest results into misses.
    window_found = sum(
        1
        for row in rows
        if row["window_test_p_value"] is not None and row["window_test_p_value"] < 0.05
    )
    errors = [
        row["timing_error_games"] for row in rows if row["timing_error_games"] is not None
    ]

    return {
        "status": "ok",
        "scripted_changes": len(rows),
        "confirmed": confirmed,
        "flagged_at_or_above_possible": flagged,
        "surfaced_at_or_above_watch": surfaced,
        "located_within_tolerance": located,
        "timing_tolerance_games": TIMING_TOLERANCE,
        "median_timing_error": (
            sorted(errors)[len(errors) // 2] if errors else None
        ),
        "truth_inside_credible_window": sum(
            1 for row in rows if row["truth_inside_window"]
        ),
        "window_test_significant": window_found,
        "note": (
            "The scan pays a search penalty across every candidate game, which is what "
            "holds its false-positive rate near one percent; the cost is power. The "
            "pre-specified window test on the same data is the companion for a hypothesis "
            "worth confirming, and it recovers shifts the scan reports only as 'watch'."
        ),
        "detail": rows,
    }


def _false_positive_rate(
    settings: Settings, trials: int = 160, lengths: tuple[int, ...] = (40, 60, 90)
) -> dict[str, Any]:
    """Measure, do not assume, how often a stationary team is flagged."""
    results: list[dict[str, Any]] = []
    for length in lengths:
        flagged = 0
        for trial in range(trials):
            rng = random.Random(90_000 + length * 1_000 + trial)
            sequence = [1.0 if rng.random() < 0.5 else 0.0 for _ in range(length)]
            outcome = cp.segment(
                sequence,
                threshold=settings.changepoint_threshold,
                min_segment=4,
            )
            if outcome.change_points:
                flagged += 1
        results.append(
            {
                "games": length,
                "trials": trials,
                "flagged": flagged,
                "false_positive_rate": round(flagged / trials, 4),
            }
        )
    return {
        "status": "ok",
        "threshold": settings.changepoint_threshold,
        "by_length": results,
        "note": (
            "Stationary coin-flip sequences at realistic season lengths. A reported change "
            "point on one of these is a false positive by construction."
        ),
    }


def _draft_ceiling(settings: Settings, truth: dict[str, Any]) -> dict[str, Any]:
    """Compare the draft model against the signal actually available to it."""
    try:
        import numpy as np
        from sklearn.metrics import roc_auc_score
    except ImportError:  # pragma: no cover
        return {"status": "unavailable", "reason": "numpy/scikit-learn missing"}

    keys = sorted(truth)
    if len(keys) < 50:
        return {"status": "insufficient", "games": len(keys)}

    outcomes = np.array([truth[key]["blue_won"] for key in keys])
    if len(set(outcomes.tolist())) < 2:
        return {"status": "insufficient", "games": len(keys)}

    def auc(values: list[float]) -> float:
        return round(float(roc_auc_score(outcomes, np.array(values))), 4)

    sources = {
        "oracle_full_margin": [truth[k]["margin"] for k in keys],
        "deterministic_no_noise": [truth[k]["margin"] - truth[k]["noise"] for k in keys],
        "knowable_at_draft": [
            truth[k]["strength_edge"] + truth[k]["draft_edge"] + truth[k]["side_edge"]
            for k in keys
        ],
        "draft_only": [truth[k]["draft_edge"] for k in keys],
        "champion_power_only": [truth[k]["champion_edge"] for k in keys],
        "composition_only": [truth[k]["composition_edge"] for k in keys],
        "team_strength_only": [truth[k]["strength_edge"] for k in keys],
    }
    ceilings = {name: auc(values) for name, values in sources.items()}

    variance: dict[str, float] = {}
    for component in (
        "strength_edge",
        "draft_edge",
        "champion_edge",
        "composition_edge",
        "event_edge",
        "noise",
    ):
        values = np.array([truth[k][component] for k in keys])
        variance[component] = float(np.var(values))
    total = sum(variance.values()) or 1.0

    model = {"status": "not_trained"}
    model_file = settings.warehouse / "draft_model.json"
    if model_file.exists():
        with contextlib.suppress(json.JSONDecodeError):
            model = json.loads(model_file.read_text())

    test_auc = (model.get("test") or {}).get("auc")
    ceiling = ceilings["knowable_at_draft"]
    captured = None
    if isinstance(test_auc, (int, float)) and ceiling > 0.5:
        captured = round((float(test_auc) - 0.5) / (ceiling - 0.5), 4)

    return {
        "status": "ok",
        "games": len(keys),
        "ceilings_auc": ceilings,
        "variance_share": {
            name: round(value / total, 4) for name, value in variance.items()
        },
        "model_test_auc": test_auc,
        "model_train_auc": (model.get("train") or {}).get("auc"),
        "share_of_available_signal_captured": captured,
        "note": (
            "'knowable_at_draft' is the AUC of the generative margin with noise and "
            "in-game events removed: the best any draft-time model could do on this data. "
            "The share captured is how much of the gap from a coin flip to that bound the "
            "model closes. These figures describe the synthetic dataset only."
        ),
    }


def _verdict(report: dict[str, Any]) -> dict[str, Any]:
    recall = report.get("changepoint_recall") or {}
    false_positives = report.get("false_positive_rate") or {}
    lines: list[str] = []

    if recall.get("status") == "ok":
        lines.append(
            f"Change points: {recall['surfaced_at_or_above_watch']} of "
            f"{recall['scripted_changes']} scripted shifts surfaced, "
            f"{recall['confirmed']} confirmed at the reporting threshold, "
            f"{recall['truth_inside_credible_window']} with the true game inside the "
            f"credible window."
        )
        if recall.get("median_timing_error") is not None:
            error = recall["median_timing_error"]
            lines.append(
                f"Timing: median error {error} game{'' if error == 1 else 's'}."
            )
        lines.append(
            f"Pre-specified window test recovered {recall['window_test_significant']} of "
            f"{recall['scripted_changes']} at p < 0.05."
        )

    if false_positives.get("status") == "ok":
        worst = max(
            row["false_positive_rate"] for row in false_positives["by_length"]
        )
        lines.append(
            f"False positives: at most {worst * 100:.1f}% of stationary sequences flagged."
        )

    ceiling = report.get("draft_model_ceiling") or {}
    if ceiling.get("status") == "ok":
        lines.append(
            f"Draft model: test AUC {ceiling.get('model_test_auc')} against a draft-time "
            f"ceiling of {ceiling['ceilings_auc']['knowable_at_draft']}."
        )

    return {"summary": lines}
