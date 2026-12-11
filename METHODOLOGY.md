# Methodology

What the statistics in Driftline actually do, what was measured, and what was
tried and rejected. Every number here is reproducible with
`driftline build && driftline validate`.

A note on scope before anything else: **the figures in this document were
measured on the synthetic dataset.** Its generator is in the repository, its
properties were chosen, and a result on it is evidence that the method works,
not a claim about League of Legends. The validation harness runs on GRID data
too; it reports what can be measured there and says plainly that recall against
ground truth is not one of those things.

---

## 1. Change-point detection

### What it computes

For each team and each metric, Driftline infers the regime structure of that
team's match history: how many regimes there are, where the boundaries fall,
and how confident it is about each.

A regime is a contiguous block of games sharing one parameter. Because the
models are conjugate, a block's marginal likelihood integrates that parameter
out in closed form:

- **Binomial metrics** (first drake, targeted bans) use a Beta prior, and the
  marginal likelihood is a ratio of Beta functions.
- **Continuous metrics** (game length) use a Normal-Inverse-Gamma prior.

With prefix sums, any block's marginal likelihood is an `O(1)` lookup.

A forward recursion then sums over *every* way to cut the history into `k`
blocks, and a matching backward recursion does the same from the end. Together
they give three things exactly, with no sampling and no tuning:

- the posterior distribution over the **number** of regimes,
- the posterior probability that a boundary sits at **each game**, and
- the single most probable segmentation, by Viterbi backtracking.

Cost is `O(n²K)` for `n` games and `K` regimes; a 120-game history segments in
about 40 ms.

### Why not PELT or recursive binary segmentation

Both return a point answer. A coach needs to know how sure the model is: "an
87% chance their behaviour changed, most likely eight games ago" can be acted
on; "cost reduced by 14.2 units" cannot.

Recursive binary segmentation has a second, concrete failure, and it is the
reason the exact DP is here. A single-split test averages its evidence over
every candidate cut. A team with three regimes dilutes its own signal across
those candidates, and the first split is rejected. This was observed directly
during development: on a sequence of 25 games at 15%, 25 at 80% and 25 at 35%,
the recursive test found nothing, while the exact DP recovers boundaries at
games 25 and 50. The multi-regime case is inside the exact model class, so it
does not have that blind spot.

### Priors, and why they are not uninformative

`SEGMENT_PRIOR_ODDS = 0.15` costs each additional regime a factor of about 1.9
in log evidence. Segmentations with the same number of regimes are equally
likely a priori, so the count of admissible partitions is divided out and
complexity is controlled by this one number.

It is deliberately below 0.5. Driftline runs the test across every team crossed
with every metric, which is dozens of simultaneous comparisons. An
uninformative prior manufactures regimes from noise: on a stationary coin-flip
sequence of 60 games the evidence for "a change somewhere" sits near a Bayes
factor of 2, which a 50/50 prior turns into a 65% posterior. 0.15 encodes the
honest expectation that most team-metric pairs are stable inside a split.

### Two probabilities, not one

Each reported change point carries both:

- **`posterior`** — the probability that a boundary exists at all, taken from
  the nested quantity that falls out of the regime-count posterior: the
  `rank`-th boundary of the most probable segmentation exists exactly when
  there are at least `rank + 2` regimes.
- **`position_posterior`** and a **90% credible window** — where it is. A real
  change observed through noisy games is rarely pinned to one game.

Conflating these is how a detector ends up either silent or credulous. On a
clear 0.2 → 0.8 shift the existence probability is 0.99 while the probability
that the boundary falls on any single specific game peaks at 0.24, spread
across about a dozen games. Both facts are true and the interface shows both:
the review queue covers the window, not just the flagged game.

The window is 90% rather than 80% because of what it is for. It is the set of
games an analyst will pull for review; an interval that misses the real change
one time in five sends them to the wrong games, and a couple of extra games on
the list costs far less than that.

### Measured calibration

| Season length | Trials | Flagged | False-positive rate |
| --- | --- | --- | --- |
| 40 games | 160 | 0 | 0.0% |
| 60 games | 160 | 2 | 1.2% |
| 90 games | 160 | 0 | 0.0% |

Stationary coin-flip sequences at realistic season lengths, at the 80%
reporting threshold. A reported change point on one of these is a false
positive by construction.

### Measured recall

Against six scripted regime changes the generator wrote to a file the pipeline
never reads:

| Team | Metric | True game | Verdict | Found | Error | In window |
| --- | --- | --- | --- | --- | --- | --- |
| Pyrewood Athletic | Targeted bans | 28 | confirmed | 27 | 1 | yes |
| Solstice Union | Blue first pick on top | 30 | confirmed | 29 | 1 | yes |
| Halcyon Esports | Grub majority | 34 | stable | – | – | no |
| Umbra Syndicate | First tower | 36 | confirmed | 35 | 1 | yes |
| Quartz Dynamo | First drake | 40 | confirmed | 42 | 2 | yes |
| Ironbark Gaming | First blood | 44 | confirmed | 37 | 7 | no |

Five of six confirmed, median timing error one game, four of six with the true
game inside the credible window.

**The miss is worth reading.** Halcyon's grub shift reached only a 12%
posterior. The pre-specified window test on the same data also failed to reach
significance (p = 0.126), so the detector and the confirmatory test agree: in
that particular sample the realised shift is genuinely weak. The detector is
not being quiet about something the data shows.

### The power trade-off, stated plainly

Scanning every game for a boundary costs real statistical power. A
pre-specified test of "did they change at game 34" needs far less evidence than
"did they change anywhere", and the search penalty is what keeps the
false-positive rate near 1%.

The cost is that a genuine shift of twenty-odd points in a contested event can
land at 30% confidence rather than 90%. Hiding that as "stable" would be the
wrong trade for a coach, so the interface has three tiers — confirmed (≥80%),
likely (≥50%), watch (≥25%) — and `compare_windows` exists for when there is a
specific hypothesis worth testing properly. On the six scripted changes, the
pre-specified test recovers five at p < 0.05 where the scan confirms five at
80%; they disagree on which one, which is the right kind of disagreement.

---

## 2. Persistence backtesting

### The question

Every scouting tool reports rates. Almost none reports whether its rates are
worth anything. A coach is told "they take first drake 63% of the time" and has
no way to know whether that is a stable property, a patch-specific artefact, or
nineteen games of noise.

### The design

Walk-forward replay of the season, the discipline a trading strategy is held
to.

- **Train** on a trailing 18 games, the way an analyst actually scouts. The
  claim is the Beta(1,1)-smoothed rate over that window, so a team with twelve
  games and no first bloods does not claim 0%.
- **Predict** the next 3 games.
- **Compare** against the **causal** league baseline: the league-wide rate
  computed from games played strictly *before* the test window opened.

Forward windows **do not overlap**. Folds step by a full horizon, so each is a
fresh set of games and the interval on the hit rate is not flattered by reuse.

### The headline number

**Skill score** = `1 − (model error ÷ baseline error)`. Positive means knowing
this team's own history beats knowing only the league average, out of sample.
Zero means the tendency carries no information a coach did not already have.
Negative means acting on it was worse than ignoring it.

For a binomial metric the error is the Brier score. For a continuous metric it
is mean squared error in the metric's own units, which is why the field is
named `mean_squared_error` and not `brier`: a Brier score is bounded and an
error in minutes-squared is not, and naming them the same thing invites a
reader to compare quantities that are not comparable.

### What it found

| Tendency | Teams | Mean skill | Teams positive | Direction held | Verdict |
| --- | --- | --- | --- | --- | --- |
| Targeted bans | 12 | +5.5% | 8/12 | 74% | Usable |
| Blue first pick on top | 12 | +3.4% | 8/12 | 66% | Usable |
| Game length | 12 | +1.7% | 5/12 | 64% | Weak |
| First drake | 12 | −0.8% | 3/12 | 58% | Weak |
| First tower | 12 | −2.3% | 3/12 | 56% | No signal |
| First blood | 12 | −3.4% | 4/12 | 53% | No signal |
| Grub majority | 12 | −5.7% | 1/12 | 41% | No signal |

**Half of these tendencies do not persist, and that is the finding.** Draft
behaviour (which champions a team bans, what they spend first pick on) carries
real information about their next games. Contested early-game events largely do
not: a team's own first-blood rate is a noisy estimate of a quantity that barely
varies, so the stable league average beats it.

This matches what the generator does — contested events run through a function
where the *opponent's* propensity matters as much as the team's — and it
matches what is generally believed about pro League. But the point is not that
Driftline reproduces a known fact. The point is that it is the kind of claim a
scouting tool can and should make about its own output, and that running the
same backtest on GRID data would answer it for real teams.

### What would break it

A leak. If a fold could see even one game from its own forward window, every
metric would backtest as reliable and the tiers would be decoration.
`test_backtest_is_causal_and_cannot_see_the_future` asserts that each fold's
training window ends before its test window begins, and that the baseline is
built only from earlier games.

---

## 3. Fearless arc

Under Fearless draft every champion either side picks is removed for the rest
of the series, so a Fearless series is a different object from five independent
games.

**Pool depletion.** Each role's recent picks give a frequency distribution.
Fearless removes picks in roughly descending order of preference, because a
team plays its best option first, so game `k` has had the top `k − 1` removed.
The remaining share is what is left of the distribution's mass. A role whose
top two picks are most of its history is thin by game three however many
champions sit below them. This is a model, not a measurement, and it is stated
as one; the live remaining-pool view on the draft board is the measured version.

**The arc.** Metrics are recomputed per game number inside the series, and
games one and two are compared against three onward with a two-proportion test.
The split at game three is **fixed in advance, not searched**, so these p-values
mean what they say — the same reason `compare_windows` exists.

---

## 4. Draft model

A calibrated logistic regression on draft composition and causal team form,
predicting whether blue side wins. Deliberately small and deliberately linear.

Features: class counts per side across six champion classes; each side's mean
champion win rate, shrunk toward even; an Elo rating difference; and the game
number within the series.

Evaluated on a **chronological** split: trained on the earliest 70% of games
and tested on the most recent 30%. Regularisation strength is chosen by
forward-chaining cross-validation *inside the training window*, never on the
held-out block.

### Honest numbers

| | Train | Test |
| --- | --- | --- |
| AUC | 0.646 | **0.573** |
| Accuracy | 61.9% | 56.6% |
| Brier skill vs base rate | +5.7% | +1.7% |

### Against its own ceiling

A test AUC of 0.573 reads as weak until you ask how much signal is available.
The generator records the margin behind every result, so the ceiling can be
measured rather than guessed:

| Information source | AUC |
| --- | --- |
| Oracle, full margin including noise | 0.815 |
| Deterministic part, noise removed | 0.720 |
| **Everything knowable at draft time** | **0.693** |
| Draft only (champion power + composition) | 0.676 |
| Team strength only | 0.611 |

Share of outcome variance: irreducible noise 40%, draft 22%, team strength 10%,
in-game events 5%.

So the ceiling for *any* draft-time model on this data is 0.693, and Driftline
captures about 38% of the distance from a coin flip to that bound. A random
split scores the same as a chronological one (0.586 against 0.577), so the gap
from the training figure is ordinary estimation error rather than drift.

**Where the remaining gap is.** Team strength and champion power must be
estimated from history, and those estimates are noisy at this sample size. A
perfect estimator of both would reach 0.693; Driftline's Elo and shrunk
champion rates do not.

### Counterfactual evaluation, and the variance problem

A win probability is not advice. What a coach needs at pick four is which of
the available actions is best.

For each candidate action, the draft is completed by Monte Carlo: remaining
picks are sampled from each team's own empirical pick frequency, restricted to
what Fearless and the current bans leave available, and the model scores every
completed draft.

The first implementation of this was **statistically worthless and looked
fine**. With 120 independent completions per option, the standard error on a
mean was about 0.7 percentage points while the deltas worth acting on are a few
tenths. The ranking was noise with a plausible presentation.

The fix is **common random numbers**: every option is scored against the same
pre-drawn scenarios, and the delta is the mean of the paired per-scenario
differences, so the variance the two states share cancels. Measured effect: the
standard error on each option's delta fell from ~0.0070 to ~0.0004, about
eighteen-fold. The interface reports that error next to each delta and marks
options inside it as not significant, ranking those by pick frequency instead —
which is the signal that survives a backtest.

---

## 5. Things that were tried and rejected

Recorded because the rejected versions are the evidence that the shipped ones
were chosen rather than assumed.

**Grub control as a continuous share.** A majority flag throws away the
difference between a 3-0 and a 2-1 split, so the per-game share looked
strictly better and has a larger standardised effect. Measured over 120 trials
it had roughly *half* the detection power of the flag. The share is bimodal —
the side that wins the fight takes most of them — so a Gaussian is a
misspecified model for it, and the misspecification costs more evidence than
the extra resolution gains. The flag's Beta-Binomial likelihood is exact for
what is being measured, so that is what ships.

**One trial per grub.** Rejected for the opposite reason: grubs in one game are
won by the same fight and are not independent observations, so counting each as
a trial overstates the evidence and would make the detector overconfident.

**Recency-weighted champion win rates.** The meta moves every patch, so a rate
pooled across six patches should be a blend of regimes. Tested at half-lives of
60, 120 and 250 games it was worse at every setting than a flat average (test
AUC 0.555, 0.560, 0.563 against 0.565). At this sample size each champion has
too few games for a decayed estimate to survive its own variance. Worth
re-measuring on a larger dataset rather than assuming either way.

**Pick counts as a model feature.** Appeared as the strongest feature in an
early revision, with a large negative weight. It was an artefact: a handful of
games had an incomplete draft, and "fewer picks recorded" was standing in for a
data gap rather than anything about the game. Training now requires complete
drafts and the counts are not features, so the model cannot learn from the
shape of its own missing data. The root cause was in the generator — 55
champions is too few for a Bo5 Fearless draft to complete, since 40 are locked
out by game five — and the roster was expanded to 110.

**Targeted bans as a yes/no flag.** Saturated at 0.96: with five bans against
ten games of opponent picks, *some* ban almost always overlaps. Replaced with
the share of bans hitting the opponent's ten most-picked champions, which has
real dynamic range (0.34 to 0.65 across teams) and a meaningful question behind
it: are their bans aimed at this opponent, or at the meta?

---

## 6. What these numbers do not say

- They are measured on a dataset whose generative structure was chosen. They
  are evidence that the methods work and are calibrated; they are not claims
  about any real team or league.
- No time-saved figure is claimed anywhere in this project. It has not been
  measured with a coaching staff, so it is not asserted.
- The draft model's AUC should not be quoted as a League of Legends result.
  Measure it on GRID data with `driftline validate`.
- Recall against ground truth cannot be computed on GRID data, because there is
  no ground truth to score against. The validation command says so rather than
  reporting the synthetic numbers as if they carried over.
