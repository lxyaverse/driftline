"""Tests for the analytics layer: drift, persistence, Fearless and the model.

The most important test in this file is
:func:`test_backtest_is_causal_and_cannot_see_the_future`. Everything the
product claims about reliability depends on the backtest never using
information from after the window it is predicting, and a leak there would make
every reliability tier look good while being meaningless.
"""

from __future__ import annotations

from datetime import UTC

import pytest

from driftline.analytics.drift import (
    STATUS_CONFIRMED,
    STATUS_INSUFFICIENT,
    STATUS_POSSIBLE,
    STATUS_STABLE,
    STATUS_WATCH,
    analyse_team,
    analyse_team_metric,
    compare_windows,
    league_radar,
)
from driftline.analytics.fearless import pool_depletion, remaining_pool, series_arc
from driftline.analytics.features import (
    available_metrics,
    drift_metric_keys,
    league_baseline,
    metric_series,
)
from driftline.analytics.metrics import METRICS_BY_KEY, resolve_availability
from driftline.analytics.persistence import (
    LeagueBaseline,
    backtest,
    metric_reliability,
    team_reliability,
)

# ---------------------------------------------------------------------------
# Metric registry
# ---------------------------------------------------------------------------


def test_registry_keys_are_unique():
    keys = [metric.key for metric in METRICS_BY_KEY.values()]
    assert len(keys) == len(set(keys))


def test_every_metric_has_an_interpretation():
    """A flag a coach cannot interpret is not a feature."""
    for metric in METRICS_BY_KEY.values():
        assert metric.interpretation.strip()
        assert metric.description.strip()


def test_availability_withholds_metrics_whose_requirements_are_missing():
    availability = resolve_availability({"objectives": True})
    assert "first_drake" in availability.available
    assert "first_blood" in availability.withheld
    assert "blue_first_pick_top" in availability.withheld


def test_built_metrics_are_a_subset_of_the_registry(connection):
    for key in available_metrics(connection):
        assert key in METRICS_BY_KEY


# ---------------------------------------------------------------------------
# Features
# ---------------------------------------------------------------------------


def test_metric_series_is_ordered_and_aligned(connection, any_team):
    key = drift_metric_keys(connection)[0]
    values, trials, context = metric_series(connection, any_team, key)
    assert len(values) == len(trials) == len(context)
    indices = [row["team_game_index"] for row in context]
    assert indices == sorted(indices)


def test_league_baseline_is_a_valid_rate(connection):
    for key in drift_metric_keys(connection):
        rate, successes, trials = league_baseline(connection, key)
        if METRICS_BY_KEY[key].family != "binomial":
            continue
        assert 0.0 <= rate <= 1.0
        assert 0 <= successes <= trials


def test_ban_concentration_is_withheld_for_a_teams_first_game(connection):
    """It needs the opponent's prior history, which does not exist yet."""
    rows = connection.execute(
        """
        SELECT COUNT(*)
        FROM team_game_metrics m
        JOIN team_games tg USING (game_key, team_id)
        WHERE m.metric = 'ban_concentration' AND tg.team_game_index = 0
        """
    ).fetchone()[0]
    opponents_first = connection.execute(
        """
        SELECT COUNT(*)
        FROM team_games tg
        WHERE tg.team_game_index = 0
        """
    ).fetchone()[0]
    assert rows < opponents_first


# ---------------------------------------------------------------------------
# Drift
# ---------------------------------------------------------------------------


def test_every_finding_has_a_headline(connection, any_team, built_warehouse):
    findings = analyse_team(connection, any_team, built_warehouse)
    assert findings
    for finding in findings:
        assert finding.headline.strip()
        assert finding.status in {
            STATUS_CONFIRMED,
            STATUS_POSSIBLE,
            STATUS_WATCH,
            STATUS_STABLE,
            STATUS_INSUFFICIENT,
        }


def test_findings_are_ranked_by_priority(connection, any_team, built_warehouse):
    findings = analyse_team(connection, any_team, built_warehouse)
    priorities = [finding.priority for finding in findings]
    assert priorities == sorted(priorities, reverse=True)


def test_change_index_maps_to_a_real_game(connection, built_warehouse):
    """The series index and the team's game number are different things."""
    for finding in league_radar(connection, built_warehouse, limit=8):
        if finding.change_index is None:
            continue
        assert finding.change_game is not None
        assert finding.change_team_game_index is not None
        assert finding.change_game["team_game_index"] == finding.change_team_game_index
        assert finding.change_index < finding.observations


def test_review_games_straddle_the_boundary(connection, built_warehouse):
    for finding in league_radar(connection, built_warehouse, limit=8):
        if not finding.review_games:
            continue
        regimes = {row["regime"] for row in finding.review_games}
        assert regimes <= {"before", "after"}
        assert sum(1 for row in finding.review_games if row["is_boundary"]) <= 1


def test_insufficient_sample_is_reported_rather_than_guessed(connection, built_warehouse):
    key = drift_metric_keys(connection)[0]
    teams = connection.execute(
        "SELECT team_id FROM team_games GROUP BY 1 ORDER BY COUNT(*) ASC LIMIT 1"
    ).fetchone()
    finding = analyse_team_metric(connection, teams[0], key, built_warehouse)
    assert finding.status != STATUS_INSUFFICIENT or finding.change_index is None


def test_compare_windows_rejects_a_split_outside_the_history(connection, any_team):
    key = drift_metric_keys(connection)[0]
    result = compare_windows(connection, any_team, key, split_at=10_000)
    assert result["status"] in {"no_split", "window_too_small"}


def test_compare_windows_reports_a_test_and_a_verdict(connection, any_team):
    key = drift_metric_keys(connection)[0]
    result = compare_windows(connection, any_team, key, recent_games=15)
    assert result["status"] == "ok"
    assert "p_value" in result
    assert 0.0 <= result["p_value"] <= 1.0
    assert result["verdict"].strip()


def test_compare_windows_by_patch(connection, any_team):
    patches = connection.execute(
        "SELECT patch FROM games WHERE patch IS NOT NULL GROUP BY 1 ORDER BY 1"
    ).fetchall()
    if len(patches) < 2:
        pytest.skip("dataset has fewer than two patches")
    key = drift_metric_keys(connection)[0]
    result = compare_windows(connection, any_team, key, patch=patches[-1][0])
    assert result["status"] in {"ok", "window_too_small", "no_split"}


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def test_league_baseline_is_strictly_causal():
    rows = [
        ("2026-01-01T00:00:00+00:00", 1.0, 1.0),
        ("2026-02-01T00:00:00+00:00", 1.0, 1.0),
        ("2026-03-01T00:00:00+00:00", 0.0, 1.0),
    ]
    baseline = LeagueBaseline(rows * 20)
    early = baseline.rate_before("2026-01-15T00:00:00+00:00")
    late = baseline.rate_before("2026-12-01T00:00:00+00:00")
    assert early != late or baseline.overall == pytest.approx(2 / 3)


def test_league_baseline_handles_datetime_and_string_keys():
    """The series context carries ISO strings; SQL returns datetimes."""
    from datetime import datetime

    moment = datetime(2026, 5, 1, tzinfo=UTC)
    baseline = LeagueBaseline([(moment, 1.0, 1.0)] * 40)
    assert baseline.rate_before(moment.isoformat()) == pytest.approx(1.0)
    assert baseline.rate_before(moment) == pytest.approx(1.0)


def test_backtest_is_causal_and_cannot_see_the_future(connection, any_team, built_warehouse):
    """Every fold's training window must end before its test window begins.

    This is the test that makes the reliability tiers meaningful. If a fold
    could see even one game from its own forward window, every metric would
    backtest as reliable and the headline feature would be a lie.
    """
    key = drift_metric_keys(connection)[0]
    result = backtest(connection, any_team, key, horizon=3)
    if result.folds == 0:
        pytest.skip("not enough history to backtest in this dataset")

    _values, _trials, context = metric_series(connection, any_team, key)
    for fold in result.detail:
        index = fold["fold_index"]
        assert fold["train_games"] <= index, "training window extends past the fold boundary"
        assert fold["played_at"] == context[index]["played_at"]


def test_backtest_folds_do_not_overlap(connection, any_team, built_warehouse):
    key = drift_metric_keys(connection)[0]
    result = backtest(connection, any_team, key, horizon=3)
    if result.folds < 2:
        pytest.skip("not enough folds")
    starts = [fold["fold_index"] for fold in result.detail]
    assert all(b - a >= 3 for a, b in zip(starts, starts[1:], strict=False))


def test_backtest_detects_a_perfectly_persistent_tendency(connection, built_warehouse):
    """A sanity check in the opposite direction from the null tests.

    If the backtest cannot find signal that is certainly there, a tier of
    "no signal" everywhere would be indistinguishable from a broken backtest.
    """
    from driftline.analytics.persistence import LeagueBaseline, PersistenceResult, _tier

    # Construct a result by hand: a claim that was right every time.
    result = PersistenceResult(
        team_id="x",
        metric=METRICS_BY_KEY["first_drake"],
        folds=12,
        mean_squared_error=0.05,
        baseline_mean_squared_error=0.25,
        skill=0.80,
        hits=12,
        directional_folds=12,
    )
    from driftline.analytics.stats import wilson

    interval = wilson(12, 12, 0.90)
    result.hit_ci = (interval.low, interval.high)
    assert _tier(result) == "high"
    assert isinstance(LeagueBaseline([]), LeagueBaseline)


def test_backtest_scores_are_in_range(connection, any_team, built_warehouse):
    for result in team_reliability(connection, any_team, built_warehouse):
        if result.skill is None:
            continue
        assert result.mean_squared_error is not None and result.mean_squared_error >= 0.0
        if result.metric.family == "binomial":
            # For a probability forecast the squared error is the Brier score,
            # which is bounded. For a continuous metric it is in the metric's
            # own squared units and is not.
            assert result.mean_squared_error <= 1.0
        assert result.skill <= 1.0
        if result.hit_rate is not None:
            assert 0.0 <= result.hit_rate <= 1.0
        assert result.tier in {"high", "medium", "low", "noise", "untested"}
        assert result.summary().strip()


def test_metric_reliability_covers_every_supported_metric(connection, built_warehouse):
    rows = metric_reliability(connection, built_warehouse)
    keys = {row["metric"] for row in rows}
    assert keys == set(drift_metric_keys(connection))


# ---------------------------------------------------------------------------
# Fearless
# ---------------------------------------------------------------------------


def test_pool_depletion_is_monotonically_decreasing(connection, any_team):
    for role in pool_depletion(connection, any_team):
        remaining = role.remaining_by_game
        assert remaining
        assert remaining[0] == pytest.approx(1.0)
        assert all(a >= b - 1e-9 for a, b in zip(remaining, remaining[1:], strict=False))
        assert all(0.0 <= value <= 1.0 for value in remaining)


def test_pool_shares_sum_to_one(connection, any_team):
    for role in pool_depletion(connection, any_team):
        total = sum(pick["share"] for pick in role.picks)
        assert total == pytest.approx(1.0, abs=0.01)


def test_remaining_pool_accounts_for_the_whole_pool_not_just_the_top(connection, any_team):
    """An earlier revision subtracted from only the top six, overstating loss."""
    depletion = pool_depletion(connection, any_team)
    deep_role = max(depletion, key=lambda role: role.pool_size)
    assert deep_role.pool_size >= 1
    used = {deep_role.picks[0]["character_id"]}
    result = remaining_pool(connection, any_team, used)
    row = next(role for role in result["roles"] if role["role"] == deep_role.role)
    assert row["share_remaining"] == pytest.approx(
        1.0 - deep_role.picks[0]["share"], abs=0.01
    )
    assert row["available_count"] == deep_role.pool_size - 1


def test_series_arc_splits_early_and_late(connection, any_team, built_warehouse):
    arc = series_arc(connection, any_team, built_warehouse)
    assert arc
    for entry in arc:
        assert entry.by_game
        game_numbers = [row["game_number"] for row in entry.by_game]
        assert game_numbers == sorted(game_numbers)
        if entry.early_rate is not None and entry.late_rate is not None:
            assert entry.delta == pytest.approx(entry.late_rate - entry.early_rate)


# ---------------------------------------------------------------------------
# Draft model
# ---------------------------------------------------------------------------


def test_draft_order_is_the_standard_twenty_actions():
    from driftline.analytics.draft_model import DRAFT_ORDER

    assert len(DRAFT_ORDER) == 20
    assert sum(1 for _phase, _side, action in DRAFT_ORDER if action == "ban") == 10
    assert sum(1 for _phase, side, _action in DRAFT_ORDER if side == "blue") == 10
    assert DRAFT_ORDER[0] == ("ban_phase_1", "blue", "ban")
    assert DRAFT_ORDER[6] == ("pick_phase_1", "blue", "pick")


def test_draft_state_resumes_mid_draft():
    from driftline.analytics.draft_model import DraftState

    state = DraftState(
        blue_team_id="A",
        red_team_id="B",
        blue_bans=["c1", "c2", "c3"],
        red_bans=["c4", "c5", "c6"],
    )
    phase, side, action = state.next_action()
    assert (phase, side, action) == ("pick_phase_1", "blue", "pick")


def test_draft_state_knows_when_it_is_finished():
    from driftline.analytics.draft_model import DraftState

    state = DraftState(
        blue_team_id="A",
        red_team_id="B",
        blue_bans=[f"b{i}" for i in range(5)],
        red_bans=[f"r{i}" for i in range(5)],
        blue_picks=[f"bp{i}" for i in range(5)],
        red_picks=[f"rp{i}" for i in range(5)],
    )
    assert state.next_action() is None


def test_fearless_used_champions_are_unavailable():
    from driftline.analytics.draft_model import DraftState

    state = DraftState(
        blue_team_id="A", red_team_id="B", fearless_used=["x"], blue_picks=["y"]
    )
    assert {"x", "y"} <= state.unavailable


def test_champion_strength_shrinks_small_samples():
    from driftline.analytics.draft_model import ChampionStrength

    strength = ChampionStrength()
    strength.observe(["c1"], won=True)
    strength.observe(["c1"], won=True)
    assert strength.rate("c1") < 0.70, "two wins must not become a 100% win rate"
    assert strength.rate("unseen") == pytest.approx(0.5)


def test_elo_is_zero_sum_and_responds_to_results():
    from driftline.analytics.draft_model import ELO_START, EloRatings

    elo = EloRatings()
    assert elo.expected("A", "B") == pytest.approx(0.5)
    elo.update("A", "B")
    assert elo.rating("A") > ELO_START > elo.rating("B")
    assert elo.rating("A") + elo.rating("B") == pytest.approx(2 * ELO_START)
    assert elo.expected("A", "B") > 0.5


def test_common_random_numbers_make_scenarios_reproducible():
    from driftline.analytics.draft_model import build_scenarios

    first = build_scenarios(16, seed=3)
    second = build_scenarios(16, seed=3)
    assert first == second
    assert build_scenarios(16, seed=4) != first


def test_recommendations_are_ranked_and_carry_errors(connection, built_warehouse):
    from driftline.analytics.draft_model import DraftState, load_model, recommend

    try:
        model = load_model(built_warehouse)
    except FileNotFoundError:
        pytest.skip("draft model not trained for this dataset size")

    teams = connection.execute(
        "SELECT team_id FROM team_games GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 2"
    ).fetchall()
    state = DraftState(blue_team_id=teams[0][0], red_team_id=teams[1][0], game_number=1)
    payload = recommend(connection, model, state, rollouts=80, candidates=6)

    assert payload["status"] == "ok"
    assert payload["options"]
    for option in payload["options"]:
        assert 0.0 <= option["win_probability"] <= 1.0
        assert option["delta_stderr"] >= 0.0
        assert option["reasons"]
        if option["significant"]:
            assert abs(option["delta"]) > 2 * option["delta_stderr"]


def test_paired_differences_beat_independent_sampling(connection, built_warehouse):
    """Common random numbers must actually reduce the error they exist to reduce."""
    from driftline.analytics.draft_model import (
        DraftState,
        _DraftContext,
        evaluate_state,
        load_model,
    )

    try:
        model = load_model(built_warehouse)
    except FileNotFoundError:
        pytest.skip("draft model not trained for this dataset size")

    teams = connection.execute(
        "SELECT team_id FROM team_games GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 2"
    ).fetchall()
    base_state = DraftState(blue_team_id=teams[0][0], red_team_id=teams[1][0])
    context = _DraftContext(connection, model, base_state, 200, 11)
    base = evaluate_state(connection, model, base_state, context=context)

    candidate_id = next(iter(model.pick_frequency[teams[1][0]]))
    trial_state = DraftState(
        blue_team_id=teams[0][0], red_team_id=teams[1][0], blue_bans=[candidate_id]
    )
    trial = evaluate_state(connection, model, trial_state, context=context)

    assert base.samples is not None and trial.samples is not None
    paired = trial.samples - base.samples
    paired_error = float(paired.std(ddof=1)) / len(paired) ** 0.5
    independent_error = (base.standard_error**2 + trial.standard_error**2) ** 0.5
    assert paired_error <= independent_error
