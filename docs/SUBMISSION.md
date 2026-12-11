# Devpost submission copy

Paste-ready text for each field. Replace anything in `<angle brackets>`.

---

## Project title

Driftline

## Tagline (short description)

Scouting that detects when a team's behaviour changed, models how a Fearless
series thins their pool, and backtests every claim before a coach acts on it.

## Category

Category 2 — Macro Scouting & Draft Management (League of Legends)

## Built with

Python · DuckDB · Parquet · zstandard · scikit-learn · NumPy · FastAPI ·
React · TypeScript · Vite · Playwright · Pytest

---

## Detailed description

### The problem

A team that avoided the grub fight for nine weeks and then started taking it
every game has a season average near 50%. That number describes neither the
team you watched nor the team you are about to play.

Every League scouting tool reports averages, and that leaves three gaps.
Nothing tells a coach *when* a team changed — averages and rolling windows blur
a regime shift instead of locating it. Fearless draft breaks the pooled average
entirely, because by game three a team is drafting from a thinner pool, so a
report built on pooled games describes their game one and nothing after it. And
nothing reports whether a tendency is real: a rate from nineteen games arrives
with the same authority as one from ninety.

### What Driftline does

**Drift radar.** Exact Bayesian change-point inference over each team's match
history, by dynamic programming over every admissible segmentation. It returns
the posterior probability that a team's behaviour changed, the posterior
probability that the boundary sits at each individual game, and a 90% credible
window for the timing. A flag arrives with the games either side of it attached,
so it becomes a VOD review list rather than a number to argue about.

**Fearless arc.** Models how a series thins each role's champion pool from the
team's own pick-frequency distribution, and tests what they actually do from
game three onward with a split fixed in advance rather than searched for.

**Receipts.** A walk-forward backtest on every claim. Each fold trains on a
trailing 18 games, predicts the next 3, and is scored against the league rate
computed only from games played *before* that window. Forward windows do not
overlap. The output is a skill score: did knowing this team's own history beat
knowing only the league average, out of sample? Every tendency in the product
carries the resulting tier, including the ones that come back as noise.

**Draft board.** A live Fearless board that knows the lockout, ranks each pick
and ban by Monte Carlo counterfactual with common random numbers for variance
reduction, reports the standard error on every delta, and prices what a pick
costs the team's pool for games four and five.

**Window test.** When a coach already has a hypothesis — a patch, a roster
change — scanning every game is the wrong tool because the search costs
statistical power. Naming the split tests the same data at full strength.

### What makes it different

Other tools tell a coach what a team does. Driftline tells them what the team
changed, and whether that claim has ever held up.

The second half is the part no other entry does. Half the tendencies in this
dataset come back from the backtest as no signal — first tower, first blood,
grub majority — and Driftline says so about its own output rather than
reporting them with the same confidence as the ones that work.

### Validation

`driftline validate` scores the analytics against ground truth the synthetic
generator writes to a file the pipeline never reads:

- 5 of 6 known regime shifts confirmed at the 80% reporting threshold
- median timing error 1 game; 4 of 6 with the true game inside the credible
  window
- false-positive rate at most 1.2% on stationary seasons, measured over 480
  sequences
- draft model test AUC 0.573 against a measured draft-time ceiling of 0.693
- 110 tests passing

Every figure is measured on the synthetic dataset and labelled as such.
`METHODOLOGY.md` records what each number does *not* say, and the three
statistical decisions that were made the wrong way first and corrected by
measurement.

### Running it

No dataset required:

```bash
cd backend && pip install -e ".[dev]"
cd ../frontend && npm install && npm run build
cd ../backend && driftline build && driftline serve
```

With the real dataset, set `STL_DATA_DIR` and run `driftline probe` first: the
starter repository documents the LoL event types but does not guarantee which
state fields are populated per tournament, so Driftline measures what a dataset
supports and withholds metrics it cannot compute, with the reason recorded.

### Data handling

The GRID dataset is proprietary. No record, extract, cache or database built
from it is in the repository; `.gitignore` blocks the warehouse and every
`*.jsonl.zst`, `*.parquet` and `*.duckdb` artifact. The API binds to loopback.
Every response carries a provenance block naming the dataset behind it, and the
interface renders it as a banner that cannot be dismissed, so a simulated number
cannot be mistaken for a real one. See `DATA_POLICY.md`.

---

## Technical methodology (short form)

Ingestion streams zstd JSONL, maintains cumulative series state by deep-merging
deltas, honours `!` reversal events, and resets on a concatenated session
restart. Extraction records whether each timestamp came from the in-game clock
or was inferred, so a measured objective time is distinguishable from an
inferred one.

Features are built strictly causally: `ban_concentration` compares a game's
bans against the opponent's picks in their *previous* ten games only, and a
team's first game against an opponent produces no value rather than one
computed with hindsight. The persistence backtest depends on that being true,
so it is enforced where the history is assembled rather than trusted
downstream.

Change-point inference uses conjugate block likelihoods (Beta-Binomial;
Normal-Inverse-Gamma) so any block is an `O(1)` lookup after prefix sums, then
forward and backward recursions give the exact posterior over regime counts and
boundary positions in `O(n²K)`. A recursive binary-segmentation implementation
was built first and rejected: a single-split test averages its evidence over
candidate cuts, so a three-regime sequence dilutes its own signal and the first
split is rejected.

The draft model is a logistic regression on class counts, Elo and shrunk
champion win rates, evaluated on a chronological split with regularisation
chosen by forward-chaining cross-validation inside the training window.

## JetBrains tool usage

`<Complete this from AI_SHOWCASE.md section 4 before submitting. The repository
keeps .idea/, .junie/ and .air/ rather than ignoring them, as the starter
repository encourages.>`

## AI workflow (bonus category)

The story is the loop, not that an AI wrote code. A generator that writes down
the right answers, analytics scored against them automatically by
`driftline validate`, and a developer who treats a surprising number as a bug.

Three statistical decisions in this project were made the wrong way first and
corrected by measurement: a continuous encoding of grub control that looked
strictly better and had half the detection power; recency-weighted champion
win rates that were worse at all three half-lives tested; and a draft
recommender whose Monte Carlo error exceeded its own signal until common random
numbers cut it eighteen-fold. Each is recorded in `AI_SHOWCASE.md` with the
numbers. A showcase that records only successes is less convincing than one
that does not.

## Links

- Repository: `<https://github.com/your-handle/driftline>`
- Demo video: `<YouTube link, 3 minutes or less>`
- Methodology: `METHODOLOGY.md`
- AI workflow: `AI_SHOWCASE.md`
- Data policy: `DATA_POLICY.md`

## Submission checklist

- [ ] Public repository with an open-source `LICENSE` at the root — MIT, present
- [ ] Working demo or judge-accessible build — runs in two commands, no dataset needed
- [ ] YouTube demo video, 3 minutes or less — script in `docs/DEMO.md`
- [ ] Methodology write-up — `METHODOLOGY.md`
- [ ] Tooling explanation — `AI_SHOWCASE.md`, **section 4 completed**
- [ ] At least one JetBrains tool used and documented — **outstanding**
- [ ] `.idea/`, `.junie/`, `.air/` committed — `.gitignore` already keeps them
- [ ] Deck slide 6 and `docs/architecture.svg` updated with real JetBrains usage
- [ ] Confirm no GRID data, extract or warehouse is tracked: `git ls-files | grep -iE "parquet|duckdb|jsonl|zst"` returns nothing
