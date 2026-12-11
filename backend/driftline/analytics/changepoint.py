"""Change-point detection over a team's match history.

The idea
--------
Scouting reports almost always describe an average: "they contest grubs 61% of
the time." An average is the wrong summary for a team that is actively
developing. A side that spent nine weeks avoiding the grub fight and then
started taking it every game has an average near 50%, which describes neither
the team you watched nor the team you are about to play.

Driftline asks a different question: *did this team change, and when?* The
answer is a segmentation of the team's history into regimes, with the most
recent regime reported as the current read, and a posterior probability
attached to every claim.

Method
------
Exact Bayesian multiple change-point inference by dynamic programming.

Each candidate regime is a contiguous block of games with one parameter.
Because the models are conjugate, a block's marginal likelihood integrates that
parameter out in closed form: a ratio of Beta functions for binomial metrics
such as "won the grub contest", and a Normal-Inverse-Gamma expression for
continuous ones such as game length. With prefix sums, any block's marginal
likelihood is an ``O(1)`` lookup.

A forward recursion then sums over *every* way to cut the history into ``k``
blocks, and a matching backward recursion does the same from the end. Together
they give three things exactly, with no sampling and no tuning:

* the posterior distribution over the **number** of regimes,
* the posterior probability that a regime boundary sits at **each game**, and
* the single most probable segmentation, by Viterbi backtracking.

Two priors keep it honest. Segmentations with the same number of regimes are
equally likely a priori, so the admissible-partition count is divided out and
complexity is controlled only by :data:`SEGMENT_PRIOR_ODDS`. And a minimum
segment length stops the detector from manufacturing a regime out of two games.

Why this rather than a penalised cost method such as PELT, or recursive binary
segmentation: both return a point answer. A coach needs to know how sure the
model is. "An 87% chance their behaviour changed, most likely eight games ago"
can be acted on; "cost reduced by 14.2 units" cannot. Recursive testing has a
second, concrete failure: a single-split test averages its evidence over every
candidate cut, so a team with three regimes dilutes its own signal and the
first split is rejected. The exact DP has the multi-regime case inside the
model class, so it does not have that blind spot.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from .stats import log_beta, wilson

Family = Literal["binomial", "continuous"]

#: Conjugate priors. Both are deliberately weak so the data drives the result.
BETA_PRIOR = (1.0, 1.0)  # uniform on [0, 1]
NIG_PRIOR = (0.0, 0.01, 1.0, 1.0)  # mu0, kappa0, alpha0, beta0 on standardised data

#: Prior odds of adding one more regime.
#:
#: This is the one knob that matters. Driftline runs the test across every team
#: crossed with every metric, which is dozens of simultaneous comparisons, and
#: an uninformative prior produces regimes out of noise: on a stationary
#: coin-flip sequence of 60 games the evidence for "a change somewhere" sits
#: near a Bayes factor of 2, which a 50/50 prior turns into a 65% posterior.
#: 0.15 costs each extra regime a factor of about 1.9 in log evidence, which
#: encodes the honest expectation that most team-metric pairs are stable inside
#: a split and keeps the false-positive rate low enough to be trusted.
SEGMENT_PRIOR_ODDS = 0.15

#: Hard cap on regimes considered. A split is a few dozen games; more than five
#: regimes in that span is noise-fitting, not scouting.
MAX_SEGMENTS = 5

NEG_INF = float("-inf")


# ---------------------------------------------------------------------------
# Marginal likelihoods
# ---------------------------------------------------------------------------


def _log_ml_binomial(successes: float, trials: float) -> float:
    """Log marginal likelihood of a Beta-Binomial block.

    The binomial coefficients are identical under every segmentation and cancel
    in all ratios, so they are omitted.
    """
    a, b = BETA_PRIOR
    return log_beta(a + successes, b + trials - successes) - log_beta(a, b)


def _log_ml_normal(count: int, total: float, total_sq: float) -> float:
    """Log marginal likelihood of a Normal-Inverse-Gamma block."""
    if count <= 0:
        return 0.0
    mu0, kappa0, alpha0, beta0 = NIG_PRIOR
    n = float(count)
    mean = total / n
    sum_sq_dev = max(0.0, total_sq - n * mean * mean)

    kappa_n = kappa0 + n
    alpha_n = alpha0 + n / 2.0
    beta_n = beta0 + 0.5 * sum_sq_dev + (kappa0 * n * (mean - mu0) ** 2) / (2.0 * kappa_n)

    return (
        -(n / 2.0) * math.log(math.pi)
        + 0.5 * (math.log(kappa0) - math.log(kappa_n))
        + alpha0 * math.log(beta0)
        - alpha_n * math.log(beta_n)
        + math.lgamma(alpha_n)
        - math.lgamma(alpha0)
    )


def _logsumexp(values: Sequence[float]) -> float:
    finite = [v for v in values if v > NEG_INF]
    if not finite:
        return NEG_INF
    peak = max(finite)
    return peak + math.log(sum(math.exp(v - peak) for v in finite))


# ---------------------------------------------------------------------------
# Block likelihood table
# ---------------------------------------------------------------------------


class _BlockLikelihood:
    """``O(1)`` marginal likelihood for any contiguous block ``[start, end)``."""

    __slots__ = ("_raw", "_square", "_trials", "_value", "family", "n")

    def __init__(
        self,
        values: Sequence[float],
        trials: Sequence[float] | None,
        family: Family,
    ) -> None:
        self.family = family
        self.n = len(values)
        self._raw = [float(v) for v in values]

        working = list(self._raw)
        if family == "continuous" and self.n > 1:
            # Standardise so the Normal-Inverse-Gamma prior is scale free and
            # the same prior works for seconds, minutes or counts.
            mean = sum(working) / self.n
            variance = sum((v - mean) ** 2 for v in working) / max(1, self.n - 1)
            scale = math.sqrt(variance) if variance > 1e-12 else 1.0
            working = [(v - mean) / scale for v in working]

        self._value = [0.0] * (self.n + 1)
        self._trials = [0.0] * (self.n + 1)
        self._square = [0.0] * (self.n + 1)
        for index, value in enumerate(working):
            weight = 1.0 if trials is None else float(trials[index])
            self._value[index + 1] = self._value[index] + value
            self._square[index + 1] = self._square[index] + value * value
            self._trials[index + 1] = self._trials[index] + (
                weight if family == "binomial" else 1.0
            )

    def log_ml(self, start: int, end: int) -> float:
        if end <= start:
            return NEG_INF
        if self.family == "binomial":
            successes = self._value[end] - self._value[start]
            trials = self._trials[end] - self._trials[start]
            return _log_ml_binomial(successes, trials)
        return _log_ml_normal(
            end - start,
            self._value[end] - self._value[start],
            self._square[end] - self._square[start],
        )

    def block_mean(self, start: int, end: int) -> float:
        """Mean on the original scale, which is what gets reported."""
        if end <= start:
            return 0.0
        if self.family == "binomial":
            successes = self._value[end] - self._value[start]
            trials = self._trials[end] - self._trials[start]
            return successes / trials if trials else 0.0
        return sum(self._raw[start:end]) / (end - start)

    def block_counts(self, start: int, end: int) -> tuple[float, float]:
        if self.family != "binomial":
            return (sum(self._raw[start:end]), float(end - start))
        return (
            self._value[end] - self._value[start],
            self._trials[end] - self._trials[start],
        )


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass
class Segment:
    """One regime: a contiguous run of games with a single estimated parameter."""

    start: int
    end: int  # exclusive
    family: Family
    successes: float
    trials: float
    mean: float
    ci_low: float | None = None
    ci_high: float | None = None

    @property
    def length(self) -> int:
        return self.end - self.start

    def as_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            "start_index": self.start,
            "end_index": self.end,
            "games": self.length,
            "mean": round(self.mean, 4),
        }
        if self.family == "binomial":
            out["successes"] = int(round(self.successes))
            out["trials"] = int(round(self.trials))
        if self.ci_low is not None:
            out["ci_low"] = round(self.ci_low, 4)
            out["ci_high"] = round(self.ci_high or 0.0, 4)
        return out


@dataclass
class ChangePoint:
    """A regime boundary, with the evidence that justified it.

    Two different probabilities are reported, because they answer two different
    questions and conflating them is how a detector ends up either silent or
    credulous.

    ``posterior`` is the probability that a boundary exists *anywhere* in this
    window: split versus merge for the two adjacent regimes, corrected for the
    number of positions the winning split was chosen from. This is what gates
    whether the change is reported at all.

    ``position_posterior`` is the probability the boundary sits on exactly this
    game, with ``position_low`` and ``position_high`` giving the narrowest run
    of games holding 80% of the boundary mass. A real change observed through
    noisy games is rarely pinned to one game, and this is where that honesty
    belongs: "they changed, almost certainly, somewhere around games 28 to 33."
    """

    index: int  # first index of the new regime
    posterior: float
    log_bayes_factor: float
    before_mean: float
    after_mean: float
    before_games: int
    after_games: int
    position_posterior: float = 0.0
    position_low: int | None = None
    position_high: int | None = None

    @property
    def delta(self) -> float:
        return self.after_mean - self.before_mean

    def as_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "posterior": round(self.posterior, 4),
            "position_posterior": round(self.position_posterior, 4),
            "position_low": self.position_low,
            "position_high": self.position_high,
            "log_bayes_factor": round(self.log_bayes_factor, 3),
            "before_mean": round(self.before_mean, 4),
            "after_mean": round(self.after_mean, 4),
            "delta": round(self.delta, 4),
            "before_games": self.before_games,
            "after_games": self.after_games,
        }


@dataclass
class Segmentation:
    """Full inference result for one sequence."""

    family: Family
    n: int
    change_points: list[ChangePoint] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    best_candidate: ChangePoint | None = None
    #: Posterior probability that at least one regime boundary exists.
    prob_change: float = 0.0
    #: ``P(number of regimes = k)`` for k = 1, 2, ...
    segment_count_posterior: list[float] = field(default_factory=list)
    #: ``P(boundary begins at game i)`` for every i. Rendered as a curve so a
    #: coach can see whether the model is confident about *when*, not just
    #: whether, a team changed.
    boundary_posterior: list[float] = field(default_factory=list)
    log_evidence: float = 0.0

    @property
    def changed(self) -> bool:
        return bool(self.change_points)

    @property
    def latest(self) -> ChangePoint | None:
        return self.change_points[-1] if self.change_points else None

    @property
    def current_segment(self) -> Segment | None:
        return self.segments[-1] if self.segments else None

    @property
    def map_segment_count(self) -> int:
        return len(self.segments)

    def as_dict(self) -> dict[str, object]:
        return {
            "family": self.family,
            "observations": self.n,
            "changed": self.changed,
            "prob_change": round(self.prob_change, 4),
            "segment_count_posterior": [round(p, 4) for p in self.segment_count_posterior],
            "boundary_posterior": [round(p, 4) for p in self.boundary_posterior],
            "change_points": [cp.as_dict() for cp in self.change_points],
            "segments": [s.as_dict() for s in self.segments],
            "best_candidate": self.best_candidate.as_dict() if self.best_candidate else None,
        }


# ---------------------------------------------------------------------------
# Exact segmentation
# ---------------------------------------------------------------------------


def segment(
    values: Sequence[float],
    trials: Sequence[float] | None = None,
    family: Family = "binomial",
    threshold: float = 0.80,
    min_segment: int = 4,
    max_segments: int = MAX_SEGMENTS,
    prior_odds: float = SEGMENT_PRIOR_ODDS,
) -> Segmentation:
    """Infer the regime structure of a sequence exactly.

    Parameters
    ----------
    values
        Per-game observations. For binomial metrics, successes in each game
        (normally 0 or 1); for continuous metrics, the measurement itself.
    trials
        Per-game trial counts for binomial metrics. ``None`` means one trial
        per game.
    threshold
        Posterior probability a boundary must reach before it is reported as a
        change point. Inference itself is unaffected; this only gates what is
        shown.
    min_segment
        Fewest games a regime may contain.

    Returns
    -------
    Segmentation
        Posterior over regime counts, per-game boundary probabilities, the most
        probable segmentation, and the subset of its boundaries that clear
        ``threshold``.
    """
    n = len(values)
    result = Segmentation(family=family, n=n, boundary_posterior=[0.0] * n)
    if n == 0:
        return result

    likelihood = _BlockLikelihood(values, trials, family)
    k_max = max(1, min(max_segments, n // max(1, min_segment)))

    # Forward: forward[k][t] = log sum over segmentations of y[0:t] into k
    # blocks, each at least min_segment long.
    forward = _forward_table(likelihood, n, k_max, min_segment)
    backward = _backward_table(likelihood, n, k_max, min_segment)
    partitions = _partition_counts(n, k_max, min_segment)

    # Evidence per regime count, with equal prior weight on every admissible
    # segmentation of the same size and a geometric prior on size.
    log_evidence_by_k: list[float] = []
    for k in range(1, k_max + 1):
        total = forward[k][n]
        count = partitions[k][n]
        if total <= NEG_INF or count == 0:
            log_evidence_by_k.append(NEG_INF)
            continue
        log_evidence_by_k.append(
            total - math.log(count) + (k - 1) * math.log(prior_odds)
        )

    log_z = _logsumexp(log_evidence_by_k)
    if log_z <= NEG_INF:
        result.segments = [_build_segment(likelihood, 0, n, family)]
        result.segment_count_posterior = [1.0]
        return result

    result.log_evidence = log_z
    posterior_k = [
        math.exp(value - log_z) if value > NEG_INF else 0.0 for value in log_evidence_by_k
    ]
    result.segment_count_posterior = posterior_k
    result.prob_change = min(1.0, max(0.0, 1.0 - posterior_k[0]))

    # Per-game boundary marginals: a boundary begins at t when some prefix
    # y[0:t] is split into j blocks and the suffix y[t:n] into k - j.
    boundary = [0.0] * n
    for k in range(2, k_max + 1):
        count = partitions[k][n]
        if count == 0:
            continue
        prior_term = (k - 1) * math.log(prior_odds) - math.log(count)
        for t in range(min_segment, n - min_segment + 1):
            terms = [
                forward[j][t] + backward[k - j][t]
                for j in range(1, k)
                if forward[j][t] > NEG_INF and backward[k - j][t] > NEG_INF
            ]
            if not terms:
                continue
            boundary[t] += math.exp(_logsumexp(terms) + prior_term - log_z)
    result.boundary_posterior = [min(1.0, value) for value in boundary]

    # Most probable segmentation across all regime counts.
    best_k, best_path = _viterbi(likelihood, n, k_max, min_segment, prior_odds, partitions)
    boundaries = [0, *best_path, n]
    result.segments = [
        _build_segment(likelihood, boundaries[i], boundaries[i + 1], family)
        for i in range(len(boundaries) - 1)
    ]

    for position, index in enumerate(best_path):
        before = result.segments[position]
        after = result.segments[position + 1]
        candidate = _describe_boundary(
            likelihood, result, before, after, index, position
        )
        if candidate.posterior >= threshold:
            result.change_points.append(candidate)

    result.best_candidate = _best_candidate(result, likelihood, n, family)
    _ = best_k
    return result


def _describe_boundary(
    likelihood: _BlockLikelihood,
    result: Segmentation,
    before: Segment,
    after: Segment,
    index: int,
    rank: int,
) -> ChangePoint:
    """Score one boundary: does it exist, and how precisely is it located?

    Existence uses the nested quantity that falls straight out of the regime
    count posterior: the ``rank``-th boundary of the most probable segmentation
    exists exactly when there are at least ``rank + 2`` regimes. So the first
    boundary inherits ``P(regimes >= 2)``, the second ``P(regimes >= 3)``, and
    so on. That keeps every reported probability on the same calibrated scale
    as :attr:`Segmentation.prob_change`, and it avoids charging the selection
    penalty twice: the global inference has already divided by the number of
    admissible partitions.
    """
    log_bf = _local_log_bf(likelihood, before, after)

    posterior_k = result.segment_count_posterior
    posterior = sum(posterior_k[rank + 1 :]) if len(posterior_k) > rank + 1 else 0.0
    posterior = min(1.0, max(0.0, posterior))

    low, high = _position_interval(result.boundary_posterior, index)
    return ChangePoint(
        index=index,
        posterior=posterior,
        log_bayes_factor=log_bf,
        before_mean=before.mean,
        after_mean=after.mean,
        before_games=before.length,
        after_games=after.length,
        position_posterior=(
            result.boundary_posterior[index] if index < len(result.boundary_posterior) else 0.0
        ),
        position_low=low,
        position_high=high,
    )


def _position_interval(
    boundary_posterior: list[float], index: int, mass: float = 0.90
) -> tuple[int | None, int | None]:
    """Narrowest run of games around ``index`` holding ``mass`` of the local mass.

    90% rather than 80%, because of what this interval is *for*: it is the set
    of games an analyst will pull for review. An interval that misses the real
    change one time in five sends them to the wrong games, and a couple of
    extra games on the list costs far less than that.

    The boundary marginals are normalised over this neighbourhood rather than
    over the whole sequence, so the interval answers "given that they changed
    here, which games could it have been?"
    """
    if not boundary_posterior or index >= len(boundary_posterior):
        return (None, None)

    # Mass beyond a dozen games either side is treated as "we cannot say" and
    # excluded, so the interval reflects local timing rather than the whole
    # history.
    span = len(boundary_posterior)
    low = high = index
    neighbourhood_total = sum(
        value for position, value in enumerate(boundary_posterior) if abs(position - index) <= 12
    )
    if neighbourhood_total <= 0:
        return (index, index)

    accumulated = boundary_posterior[index]
    while accumulated / neighbourhood_total < mass:
        next_low = low - 1
        next_high = high + 1
        left_value = boundary_posterior[next_low] if next_low >= 0 else -1.0
        right_value = boundary_posterior[next_high] if next_high < span else -1.0
        if left_value < 0 and right_value < 0:
            break
        if right_value >= left_value:
            high = next_high
            accumulated += right_value
        else:
            low = next_low
            accumulated += left_value
        if high - low > 24:
            break
    return (max(0, low), min(span - 1, high))


def _forward_table(
    likelihood: _BlockLikelihood, n: int, k_max: int, min_segment: int
) -> list[list[float]]:
    forward = [[NEG_INF] * (n + 1) for _ in range(k_max + 1)]
    for t in range(min_segment, n + 1):
        forward[1][t] = likelihood.log_ml(0, t)
    for k in range(2, k_max + 1):
        lowest = min_segment * k
        for t in range(lowest, n + 1):
            terms = []
            for s in range(min_segment * (k - 1), t - min_segment + 1):
                previous = forward[k - 1][s]
                if previous > NEG_INF:
                    terms.append(previous + likelihood.log_ml(s, t))
            forward[k][t] = _logsumexp(terms)
    return forward


def _backward_table(
    likelihood: _BlockLikelihood, n: int, k_max: int, min_segment: int
) -> list[list[float]]:
    """``backward[k][t]`` = log sum over segmentations of ``y[t:n]`` into k blocks."""
    backward = [[NEG_INF] * (n + 1) for _ in range(k_max + 1)]
    for t in range(n - min_segment + 1):
        backward[1][t] = likelihood.log_ml(t, n)
    for k in range(2, k_max + 1):
        highest = n - min_segment * k
        for t in range(highest + 1):
            terms = []
            for s in range(t + min_segment, n - min_segment * (k - 1) + 1):
                rest = backward[k - 1][s]
                if rest > NEG_INF:
                    terms.append(likelihood.log_ml(t, s) + rest)
            backward[k][t] = _logsumexp(terms)
    return backward


def _partition_counts(n: int, k_max: int, min_segment: int) -> list[list[int]]:
    """Number of admissible partitions, used to flatten the prior across sizes."""
    counts = [[0] * (n + 1) for _ in range(k_max + 1)]
    for t in range(min_segment, n + 1):
        counts[1][t] = 1
    for k in range(2, k_max + 1):
        for t in range(min_segment * k, n + 1):
            counts[k][t] = sum(
                counts[k - 1][s] for s in range(min_segment * (k - 1), t - min_segment + 1)
            )
    return counts


def _viterbi(
    likelihood: _BlockLikelihood,
    n: int,
    k_max: int,
    min_segment: int,
    prior_odds: float,
    partitions: list[list[int]],
) -> tuple[int, list[int]]:
    """Most probable segmentation, searched jointly over regime count and cuts."""
    best = [[NEG_INF] * (n + 1) for _ in range(k_max + 1)]
    argbest = [[-1] * (n + 1) for _ in range(k_max + 1)]
    for t in range(min_segment, n + 1):
        best[1][t] = likelihood.log_ml(0, t)
    for k in range(2, k_max + 1):
        for t in range(min_segment * k, n + 1):
            for s in range(min_segment * (k - 1), t - min_segment + 1):
                previous = best[k - 1][s]
                if previous <= NEG_INF:
                    continue
                score = previous + likelihood.log_ml(s, t)
                if score > best[k][t]:
                    best[k][t] = score
                    argbest[k][t] = s

    best_k, best_score = 1, NEG_INF
    for k in range(1, k_max + 1):
        count = partitions[k][n]
        if best[k][n] <= NEG_INF or count == 0:
            continue
        score = best[k][n] - math.log(count) + (k - 1) * math.log(prior_odds)
        if score > best_score:
            best_score, best_k = score, k

    path: list[int] = []
    t, k = n, best_k
    while k > 1:
        s = argbest[k][t]
        if s < 0:
            break
        path.append(s)
        t, k = s, k - 1
    path.reverse()
    return best_k, path


def _local_log_bf(
    likelihood: _BlockLikelihood, before: Segment, after: Segment
) -> float:
    """Evidence for splitting this pair of adjacent regimes versus merging them."""
    split = likelihood.log_ml(before.start, before.end) + likelihood.log_ml(
        after.start, after.end
    )
    merged = likelihood.log_ml(before.start, after.end)
    return split - merged


def _best_candidate(
    result: Segmentation,
    likelihood: _BlockLikelihood,
    n: int,
    family: Family,
) -> ChangePoint | None:
    """The single most likely boundary, reported even when below threshold.

    A near-miss is information. "Their first-tower rate may have shifted six
    games ago, 71% confidence" tells an analyst where to point a VOD review,
    which is more use than silence.
    """
    if not result.boundary_posterior:
        return None
    peak = max(result.boundary_posterior)
    if peak <= 0.0:
        return None
    index = result.boundary_posterior.index(peak)
    before = _build_segment(likelihood, 0, index, family)
    after = _build_segment(likelihood, index, n, family)
    candidate = _describe_boundary(likelihood, result, before, after, index, 0)
    candidate.posterior = result.prob_change
    return candidate


def _build_segment(
    likelihood: _BlockLikelihood, start: int, end: int, family: Family
) -> Segment:
    successes, trials = likelihood.block_counts(start, end)
    mean = likelihood.block_mean(start, end)
    if family == "binomial":
        interval = wilson(int(round(successes)), int(round(trials)))
        low, high = interval.low, interval.high
    else:
        count = end - start
        window = [likelihood.block_mean(i, i + 1) for i in range(start, end)]
        if count > 1:
            variance = sum((v - mean) ** 2 for v in window) / (count - 1)
            stderr = math.sqrt(variance / count)
            low, high = mean - 1.96 * stderr, mean + 1.96 * stderr
        else:
            low = high = mean
    return Segment(
        start=start,
        end=end,
        family=family,
        successes=successes,
        trials=trials,
        mean=mean,
        ci_low=low,
        ci_high=high,
    )


# ---------------------------------------------------------------------------
# Single-change convenience test
# ---------------------------------------------------------------------------


def detect_single(
    values: Sequence[float],
    trials: Sequence[float] | None = None,
    family: Family = "binomial",
    min_segment: int = 4,
    prior_odds: float = SEGMENT_PRIOR_ODDS,
) -> ChangePoint | None:
    """Two-regime test: is there one boundary, and where?

    A thin wrapper over :func:`segment` restricted to at most two regimes, kept
    because it is the natural question for a short history and because it makes
    the exact-versus-greedy comparison in the tests direct.
    """
    if len(values) < 2 * min_segment:
        return None
    result = segment(
        values,
        trials,
        family=family,
        threshold=0.0,
        min_segment=min_segment,
        max_segments=2,
        prior_odds=prior_odds,
    )
    return result.best_candidate
