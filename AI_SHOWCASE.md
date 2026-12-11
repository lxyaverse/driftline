# AI workflow

## Read this first

This file documents how Driftline was actually built. It also contains a
section you must complete yourself before submitting, and it is important that
you read that section rather than submitting this file as it stands.

**The hackathon requires that at least one JetBrains tool was used — an IDE,
Air, or Junie. Driftline's code was not written inside one.** It was built in a
headless Linux environment by an AI agent working through a shell: writing
files, running `pytest`, querying DuckDB, driving the interface with Playwright
and reading back the rendered screenshots. No IDE was involved, so this
document does not claim one was. Section 4 sets out exactly what to do about
that, and it is genuinely quick: the project is structured so a real IDE pass
has obvious work to do.

Everything in sections 1 to 3 happened and is checkable against the repository.

---

## 1. How the work was actually done

The development loop was: write a module, run it against generated data,
**look at what came back**, and treat anything surprising as a defect in the
code rather than a quirk of the data. That loop is the reason the methodology
document has a "tried and rejected" section at all. Several decisions in this
project were made by measuring, not by reasoning.

The agent had three things that made this possible:

- **A shell**, so every claim could be checked immediately. The detector's
  false-positive rate is 1.2% because 480 stationary sequences were generated
  and counted, not because a prior felt reasonable.
- **A data generator with ground truth**, so analytics could be scored rather
  than admired. The generator writes which team-metric pairs it shifted and
  when, to a file the pipeline never reads.
- **Playwright**, so the interface could be driven and the rendered pixels read
  back. Two real rendering bugs were found this way that no type checker or
  unit test would have caught.

## 2. Defects found by measurement, not by reading code

These are the moments where running something beat thinking about it. Each is
traceable to a commit-sized change and a comment in the source.

**The recursive detector had a blind spot.** The first change-point
implementation was recursive binary segmentation. On a sequence with three
regimes (25 games at 15%, 25 at 80%, 25 at 35%) it found nothing. A single-split
test averages its evidence over every candidate cut, so a multi-regime sequence
dilutes its own signal. Replaced with exact dynamic programming over all
segmentations, which has the multi-regime case inside the model class. The
comment in `changepoint.py` records this, because the greedy version is the
obvious implementation and someone will be tempted back to it.

**The draft recommendations were Monte Carlo noise.** The first draft board
returned deltas of ±0.004 and ranked them confidently. Measuring the standard
error showed it was ±0.007 — larger than the signal. The ranking was random,
presented as advice. Fixed with common random numbers: every option scored
against the same pre-drawn scenarios, delta taken as the mean of paired
differences. Standard error fell about eighteen-fold. The interface now reports
that error and marks options inside it as not significant.

**A model feature was reading its own missing data.** `red_picks` came out as
the strongest coefficient in an early fit. It was a data-gap indicator: a
handful of games had an incomplete draft, and "fewer picks recorded" correlated
with something that was not about the game. Chasing it found the root cause in
the generator — 55 champions is too few for a Bo5 Fearless draft to complete,
because 40 are locked out by game five — and the roster was expanded to 110.

**A chart was plotting counts against a 0-to-1 axis.** Targeted bans scores
five bans per game, so its raw values run 0 to 5. The regime chart plotted them
directly and the line left the axis entirely. Caught by screenshotting the
running interface and looking at it, not by the type checker, which was
perfectly happy. Fixed by carrying trials through the API alongside the value.

**A falsy zero miscounted the validation report.** `(p_value or 1.0) < 0.05`
reports a p-value of exactly 0.0 as a miss, because `0.0` is falsy in Python.
The validation summary said the window test recovered three of six when the
detail table plainly showed five. Found by reading the detail against the
summary and noticing they disagreed.

**Two metric encodings were rejected on measurement.** Grub control as a
continuous share looked strictly better than a majority flag and had the larger
standardised effect; measured over 120 trials it had half the detection power,
because the share is bimodal and a Gaussian is misspecified for it.
Recency-weighted champion win rates should have helped given that the meta
moves each patch; tested at three half-lives, all three were worse than a flat
average. Both results are recorded in `METHODOLOGY.md` with the numbers.

## 3. Where AI assistance helped, and where it did not

**Helped:** writing a large volume of structurally similar code quickly (the
five routers, the chart components, the test suite), mechanical refactors
across both languages (renaming the grub metric touched Python and TypeScript),
and holding the whole system in view while changing one part of it — the chart
fix above required a change in `features.py`, `api.ts`, `charts.tsx` and
`TeamPage.tsx` at once.

**Did not help:** every statistical decision in this project. The prior, the
encoding of each metric, the variance-reduction design, and the choice to use a
chronological split were all settled by generating data and counting outcomes.
Plausible-sounding reasoning produced the wrong answer three separate times —
the continuous share, the recency weighting, and the first recursive detector —
and in each case the only thing that caught it was running the experiment. The
"tried and rejected" section of `METHODOLOGY.md` is the honest record of that.

---

## 4. What you need to do before submitting

The hackathon requires a JetBrains tool. Here is what to do, in rough order of
effort, and what to change afterwards.

### Minimum: open it and commit the configuration

1. Open `backend/` in **PyCharm** and `frontend/` in **WebStorm** (or the whole
   repository in IntelliJ IDEA Ultimate).
2. Configure the Python interpreter and mark `backend` as a sources root.
3. Add run configurations for `driftline build`, `driftline serve` and
   `pytest`. These land in `.idea/runConfigurations/`.
4. **Commit `.idea/`.** The starter repository explicitly encourages committing
   `.idea/`, `.junie/` and `.air/`, and `.gitignore` in this project is already
   set up to keep them rather than ignore them.

### Better: use Junie on something real, and record it

There is genuine work left that Junie is well suited to, and doing it gives you
something true to write here:

- **Write the missing frontend tests.** There are none. A Vitest suite over
  `lib/format.ts` and the chart geometry helpers is a well-specified task.
- **Add the `driftline export` command.** A coach wants the radar as a PDF or
  CSV for a team meeting. The analytics all return plain dictionaries, so this
  is a presentation-layer task with a clear contract.
- **Broaden the metric registry.** `metrics.py` is a registry with a declared
  capability gate; adding a metric is a bounded change in a known shape.

Keep the prompts and what came back. Replace this section with what actually
happened, including anything Junie got wrong — a showcase that records only
successes is less convincing than one that does not.

### Then update these three places

If you skip this, the deck and the diagram will overstate your JetBrains usage.

| Where | What it currently says | What to do |
| --- | --- | --- |
| `deck/build.js`, slide 6 | A "JetBrains tooling, as actually used" row naming PyCharm, WebStorm and Junie with specific claims | Replace with what you actually did, then `node deck/build.js` |
| `docs/architecture.svg` | A footer line "Built with PyCharm, WebStorm and Junie" | Edit the text, re-render with the snippet in `docs/README-diagram.md` |
| This file, sections 1 to 3 | Describes an agent working through a shell | Keep it, and add your own IDE work alongside. A hybrid account is both true and more interesting than either half |

### On the bonus category

"Best AI-Powered Workflow Story" rewards a real account of how AI changed the
work. The strongest version of this project's story is not "an AI wrote it" —
that is now unremarkable. It is **the loop**: a generator that writes down the
right answers, analytics scored against them automatically, and a developer who
treats a surprising number as a bug. Three statistical decisions in this
project were made the wrong way first and corrected by measurement. That is the
story worth telling, and `driftline validate` is the artifact that proves the
loop exists.

## 5. Data handling

No GRID records were pasted into any AI tool. Work against the real dataset is
done by code; the agent-assisted work in this repository was done against the
synthetic generator and the documented schema. Any AI tooling used from here
should have training and retention opt-out enabled, which the starter
repository's `AGENTS.md` requires for any tool that offers the setting.
