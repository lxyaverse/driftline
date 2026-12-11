"""Interval estimation and comparison helpers.

Scouting is small-sample work. A team plays a few dozen games in a split, and a
tendency measured over nine games is routinely reported as though it were a
fact. Everything in this module exists to put an honest width on a rate before
it reaches a coach.

Wilson score intervals are used rather than the normal approximation because
they stay inside ``[0, 1]`` and behave sensibly at the extremes, which is
exactly where scouting numbers live: 0 for 7 and 11 for 12 are both common and
both break the textbook interval.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: Two-sided critical values for the confidence levels the UI offers.
Z_SCORES = {0.80: 1.2816, 0.90: 1.6449, 0.95: 1.9600, 0.99: 2.5758}


def z_for(confidence: float) -> float:
    if confidence in Z_SCORES:
        return Z_SCORES[confidence]
    # Acklam's inverse normal CDF approximation, adequate well beyond the
    # precision any scouting report needs.
    p = (1.0 + confidence) / 2.0
    return _inverse_normal_cdf(p)


def _inverse_normal_cdf(p: float) -> float:
    if not 0.0 < p < 1.0:
        raise ValueError("p must be in (0, 1)")
    a = [-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00]
    b = [-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00,
         3.754408661907416e00]
    p_low, p_high = 0.02425, 1 - 0.02425
    if p < p_low:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    if p > p_high:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (
        ((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1
    )


@dataclass(frozen=True)
class Rate:
    """A proportion with an interval and the sample it came from."""

    successes: int
    trials: int
    point: float
    low: float
    high: float
    confidence: float

    @property
    def width(self) -> float:
        return self.high - self.low

    def as_dict(self) -> dict[str, float | int]:
        return {
            "successes": self.successes,
            "trials": self.trials,
            "rate": round(self.point, 4),
            "ci_low": round(self.low, 4),
            "ci_high": round(self.high, 4),
            "ci_width": round(self.width, 4),
            "confidence": self.confidence,
        }


def wilson(successes: int, trials: int, confidence: float = 0.95) -> Rate:
    """Wilson score interval for a binomial proportion."""
    if trials < 0 or successes < 0 or successes > trials:
        raise ValueError(f"invalid counts: {successes}/{trials}")
    if trials == 0:
        return Rate(0, 0, 0.0, 0.0, 1.0, confidence)

    z = z_for(confidence)
    n = float(trials)
    phat = successes / n
    denominator = 1.0 + z * z / n
    centre = (phat + z * z / (2 * n)) / denominator
    spread = (z / denominator) * math.sqrt(phat * (1 - phat) / n + z * z / (4 * n * n))
    return Rate(
        successes=successes,
        trials=trials,
        point=phat,
        low=max(0.0, centre - spread),
        high=min(1.0, centre + spread),
        confidence=confidence,
    )


def intervals_overlap(a: Rate, b: Rate) -> bool:
    return a.low <= b.high and b.low <= a.high


def two_proportion_z(
    successes_a: int, trials_a: int, successes_b: int, trials_b: int
) -> tuple[float, float]:
    """Pooled two-proportion z test. Returns ``(z, two_sided_p)``.

    Used to ask whether two samples of the same team differ, for instance
    games one and two of a Fearless series against games three onward.
    """
    if trials_a == 0 or trials_b == 0:
        return (0.0, 1.0)
    p_a = successes_a / trials_a
    p_b = successes_b / trials_b
    pooled = (successes_a + successes_b) / (trials_a + trials_b)
    variance = pooled * (1 - pooled) * (1 / trials_a + 1 / trials_b)
    if variance <= 0:
        return (0.0, 1.0)
    z = (p_a - p_b) / math.sqrt(variance)
    return (z, 2.0 * (1.0 - _normal_cdf(abs(z))))


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def brier_score(predictions: list[float], outcomes: list[int]) -> float:
    """Mean squared error of probabilistic predictions."""
    if not predictions or len(predictions) != len(outcomes):
        raise ValueError("predictions and outcomes must be equal-length and non-empty")
    return sum((p - o) ** 2 for p, o in zip(predictions, outcomes, strict=False)) / len(predictions)


def brier_skill_score(
    predictions: list[float], baseline: list[float], outcomes: list[int]
) -> float:
    """Skill of ``predictions`` over ``baseline``: 1 is perfect, 0 is no better.

    This is the number that decides whether a scouting claim earns its place.
    A tendency that is real but no more predictive than the league average
    scores near zero and is reported as such.
    """
    model = brier_score(predictions, outcomes)
    reference = brier_score(baseline, outcomes)
    if reference <= 0:
        return 0.0
    return 1.0 - model / reference


def log_beta(a: float, b: float) -> float:
    """Log of the Beta function, via lgamma."""
    return math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
