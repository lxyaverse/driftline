"""Tests for the statistical core.

These are the tests that matter most. Everything the product claims rests on
the change-point detector being calibrated and the backtest being causal, and
both are the kind of code that silently produces plausible-looking wrong
numbers. Each test here pins a property, not an output value.
"""

from __future__ import annotations

import math
import random

import pytest

from driftline.analytics import changepoint as cp
from driftline.analytics.stats import (
    brier_score,
    brier_skill_score,
    two_proportion_z,
    wilson,
)

# ---------------------------------------------------------------------------
# Interval estimation
# ---------------------------------------------------------------------------


def test_wilson_contains_point_estimate():
    rate = wilson(7, 20)
    assert rate.low < rate.point < rate.high
    assert rate.point == pytest.approx(0.35)


def test_wilson_stays_inside_zero_one_at_the_extremes():
    """The normal approximation fails here, which is why Wilson is used."""
    for successes, trials in ((0, 7), (7, 7), (0, 1), (1, 1), (0, 200), (200, 200)):
        rate = wilson(successes, trials)
        assert 0.0 <= rate.low <= rate.high <= 1.0


def test_wilson_interval_narrows_with_sample_size():
    small = wilson(5, 10)
    large = wilson(500, 1000)
    assert large.width < small.width


def test_wilson_rejects_impossible_counts():
    with pytest.raises(ValueError):
        wilson(11, 10)
    with pytest.raises(ValueError):
        wilson(-1, 10)


def test_wilson_zero_trials_is_maximally_uncertain():
    rate = wilson(0, 0)
    assert (rate.low, rate.high) == (0.0, 1.0)


def test_two_proportion_z_detects_a_real_difference():
    _z, p_value = two_proportion_z(10, 40, 30, 40)
    assert p_value < 0.001


def test_two_proportion_z_is_quiet_on_identical_samples():
    _z, p_value = two_proportion_z(20, 40, 20, 40)
    assert p_value == pytest.approx(1.0)


def test_brier_skill_is_zero_against_itself():
    predictions = [0.3, 0.7, 0.5, 0.9]
    outcomes = [0, 1, 1, 1]
    assert brier_skill_score(predictions, predictions, outcomes) == pytest.approx(0.0)


def test_brier_skill_rewards_a_better_forecast():
    outcomes = [1, 1, 0, 0]
    good = [0.9, 0.8, 0.2, 0.1]
    poor = [0.5, 0.5, 0.5, 0.5]
    assert brier_score(good, outcomes) < brier_score(poor, outcomes)
    assert brier_skill_score(good, poor, outcomes) > 0.5


# ---------------------------------------------------------------------------
# Change-point detection
# ---------------------------------------------------------------------------


def _bernoulli(seed: int, spec: list[tuple[float, int]]) -> list[float]:
    rng = random.Random(seed)
    out: list[float] = []
    for rate, count in spec:
        out.extend(1.0 if rng.random() < rate else 0.0 for _ in range(count))
    return out


def test_detects_an_obvious_two_regime_change():
    sequence = _bernoulli(1, [(0.1, 30), (0.9, 30)])
    result = cp.segment(sequence, threshold=0.8)
    assert result.prob_change > 0.9
    assert result.change_points
    assert abs(result.change_points[0].index - 30) <= 6


def test_recovers_three_regimes():
    """A greedy single-split test fails here; the exact DP is why this passes."""
    sequence = _bernoulli(2, [(0.1, 25), (0.85, 25), (0.3, 25)])
    result = cp.segment(sequence, threshold=0.8)
    assert len(result.segments) >= 3
    indices = [point.index for point in result.change_points]
    assert any(abs(index - 25) <= 6 for index in indices)
    assert any(abs(index - 50) <= 6 for index in indices)


def test_stays_quiet_on_stationary_data():
    """False positives are the failure that destroys trust in a scouting tool."""
    flagged = 0
    trials = 120
    for trial in range(trials):
        sequence = _bernoulli(500 + trial, [(0.5, 60)])
        if cp.segment(sequence, threshold=0.8).change_points:
            flagged += 1
    assert flagged / trials < 0.05, f"false positive rate {flagged / trials:.3f} is too high"


def test_posterior_over_regime_counts_is_a_distribution():
    sequence = _bernoulli(3, [(0.2, 30), (0.8, 30)])
    result = cp.segment(sequence, threshold=0.8)
    assert result.segment_count_posterior
    assert sum(result.segment_count_posterior) == pytest.approx(1.0, abs=1e-6)
    assert all(0.0 <= value <= 1.0 for value in result.segment_count_posterior)


def test_boundary_posterior_concentrates_near_the_truth():
    sequence = _bernoulli(4, [(0.05, 40), (0.95, 40)])
    result = cp.segment(sequence, threshold=0.8)
    peak = max(range(len(result.boundary_posterior)), key=lambda i: result.boundary_posterior[i])
    assert abs(peak - 40) <= 5


def test_boundary_mass_approximates_the_expected_number_of_changes():
    sequence = _bernoulli(5, [(0.1, 30), (0.9, 30)])
    result = cp.segment(sequence, threshold=0.8)
    assert 0.7 < sum(result.boundary_posterior) < 2.5


def test_credible_window_contains_the_reported_index():
    sequence = _bernoulli(6, [(0.15, 35), (0.8, 35)])
    result = cp.segment(sequence, threshold=0.8)
    assert result.change_points
    point = result.change_points[0]
    assert point.position_low is not None and point.position_high is not None
    assert point.position_low <= point.index <= point.position_high


def test_minimum_segment_length_is_respected():
    sequence = _bernoulli(7, [(0.5, 40)]) + [1.0, 1.0]
    result = cp.segment(sequence, threshold=0.5, min_segment=6)
    for segment in result.segments:
        assert segment.length >= 6 or segment is result.segments[-1]


def test_short_history_yields_no_change_points():
    assert cp.segment([1.0, 0.0, 1.0], threshold=0.8).change_points == []
    assert cp.detect_single([1.0, 0.0, 1.0]) is None


def test_empty_sequence_is_handled():
    result = cp.segment([], threshold=0.8)
    assert result.n == 0
    assert result.change_points == []


def test_multi_trial_binomial_sequences_work():
    """Metrics such as targeted bans carry several trials per game."""
    values = [1.0] * 20 + [4.0] * 20
    trials = [5.0] * 40
    result = cp.segment(values, trials, threshold=0.8)
    assert result.prob_change > 0.9
    assert abs(result.change_points[0].index - 20) <= 5


def test_continuous_family_detects_a_mean_shift():
    rng = random.Random(11)
    sequence = [rng.gauss(32.0, 2.0) for _ in range(30)] + [
        rng.gauss(26.0, 2.0) for _ in range(30)
    ]
    result = cp.segment(sequence, family="continuous", threshold=0.8)
    assert result.prob_change > 0.9
    assert result.change_points
    assert result.change_points[0].before_mean > result.change_points[0].after_mean


def test_continuous_family_is_quiet_without_a_shift():
    rng = random.Random(12)
    sequence = [rng.gauss(30.0, 2.0) for _ in range(60)]
    assert cp.segment(sequence, family="continuous", threshold=0.8).change_points == []


def test_continuous_means_are_reported_on_the_original_scale():
    """Inference standardises internally; output must not leak that."""
    rng = random.Random(13)
    sequence = [rng.gauss(1900.0, 60.0) for _ in range(25)] + [
        rng.gauss(1500.0, 60.0) for _ in range(25)
    ]
    result = cp.segment(sequence, family="continuous", threshold=0.8)
    assert result.segments[0].mean > 1700
    assert result.segments[-1].mean < 1700


def test_marginal_likelihood_is_finite_for_degenerate_blocks():
    for successes, trials in ((0.0, 10.0), (10.0, 10.0), (0.0, 1.0)):
        assert math.isfinite(cp._log_ml_binomial(successes, trials))


def test_segmentation_scales_to_a_full_season():
    """A season is roughly 100 games; the exact DP must stay interactive."""
    import time

    sequence = _bernoulli(9, [(0.3, 60), (0.7, 60)])
    started = time.perf_counter()
    cp.segment(sequence, threshold=0.8)
    assert (time.perf_counter() - started) < 2.0
