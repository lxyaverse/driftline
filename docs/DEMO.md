# Three-minute demo

The submission video must be three minutes or less. This script runs to about
2:50 spoken at a normal pace, which leaves room to breathe.

**Before recording:** `driftline build && driftline validate && driftline serve`,
then open <http://127.0.0.1:8000> and leave it on the Drift radar. Have a second
tab on the Reliability page so the first load is already cached — the league
backtest takes a moment the first time and you do not want to narrate a spinner.

---

## 0:00 – 0:20 · The problem

> *On the radar, before touching anything.*

"A team that avoided the grub fight for nine weeks and then started taking it
every game has a season average near fifty per cent. That number describes
neither the team you watched nor the team you're about to play.

Every League scouting tool reports averages. Driftline reports what changed."

**On screen:** the radar, untouched. The banner naming the dataset is visible.

---

## 0:20 – 1:00 · Drift radar

> *Point at the top row.*

"This is the league, ranked by how much each finding should change your
preparation. Top row: Pyrewood's targeted bans went from twenty-five per cent
to eighty-three. The model is certain the behaviour changed, and it can say
when.

But look at the second chip. That's not confidence — that's a backtest.
It says this claim held in twenty of twenty-three forward windows, and that
knowing it beat knowing only the league average by thirty per cent."

> *Scroll one row.*

"And here's one marked 'watch' at thirty-six per cent. It's not hidden and it's
not oversold. The tool tells you how sure it is."

**On screen:** the radar list. Hover the confidence meter and the reliability
chip.

---

## 1:00 – 1:45 · The opponent, and the receipts

> *Click the Pyrewood row.*

"Clicking through gives the whole history. The grey line is what they used to
do, the cyan line is what they do now, the dashed line is where the model
thinks it changed, and the faint bars underneath are the probability the change
happened at each individual game.

That matters, because the timing is uncertain even when the change isn't. So
the review queue underneath doesn't give you one game — it gives you the window
and the opponents, which is a VOD list rather than a number to argue about."

> *Scroll to Receipts, then to the window test.*

"And if you already have a hypothesis — a patch, a roster change — the scan is
the wrong tool, because searching every game costs statistical power. State the
split and the same data gets tested at full strength."

**On screen:** regime chart → review queue → the window test result.

---

## 1:45 – 2:15 · Reliability

> *Click Reliability.*

"This is the page I'd want a judge to look at. It's the analytics marking their
own work.

Targeted bans and blue-side first pick beat the league average out of sample.
First tower, first blood, grub majority: no signal. Half the things scouting
tools report about this league don't predict anything, and Driftline says so
about its own output.

Underneath, the draft model against its own ceiling — and the detector scored
against known change points: five of six found, median timing error one game,
false positives at one point two per cent."

**On screen:** the reliability table, then scroll to the validation panels.

---

## 2:15 – 2:50 · Fearless draft board

> *Click Draft board.*

"Last thing. Under Fearless, everything either side picks is gone for the rest
of the series. This is game three of a real series — twenty champions already
locked out.

Each option carries four numbers, not one: how often they play it, what the
model thinks the ban is worth, the Monte Carlo error on that estimate, and for
a pick, what it costs your own pool for games four and five.

Options inside the error bar are marked 'ns' and ranked by pick frequency
instead, because that's the signal that survives a backtest.

Driftline runs locally, in two commands, with a synthetic dataset if you don't
have GRID. Thank you."

**On screen:** the draft board. Click one Ban to show the board advancing.

---

## Delivery notes

- **Do not read the statistics out as statistics.** "Held in twenty of
  twenty-three forward windows" lands; "Brier skill score of positive zero
  point three" does not.
- **The reliability page is the differentiator.** If you are running long, cut
  thirty seconds from the draft board, not from there.
- **Say "synthetic" once, early,** then let the banner do the rest. Trying to
  caveat every figure makes the demo sound unsure.
- **Click one Ban at the end.** Watching the board advance proves it is a live
  application rather than a screenshot.
- Record at 1600×1000 or larger. The interface is dense and the text must be
  legible after compression.

## If a judge asks

**"Does this work on the real GRID data?"**
The ingestion is written against the documented envelope format and reads from
`STL_DATA_DIR`. `driftline probe` reports what a dataset actually contains
before anything is trusted, and metrics whose requirements are missing are
withheld with the reason recorded rather than returning a wrong number. The
numbers in the demo are synthetic and labelled as such, because the dataset is
proprietary and cannot be committed.

**"Why is the draft model's AUC only 0.57?"**
Because that is what it is, and the more useful number is next to it: the
ceiling for anything knowable at draft time on this dataset is 0.693, measured
from the generative margin. The model captures about thirty-eight per cent of
the distance from a coin flip to that bound. Most of the remaining gap is
estimation error on team strength and champion power. The draft board is
deliberately not built on that number alone, which is why pick frequency and
pool cost are columns of their own.

**"How do I know the backtest isn't leaking?"**
There is a test that asserts it. Every fold's training window ends before its
test window begins, and the league baseline is built only from games played
earlier. If it leaked, every metric would come back reliable; half of them come
back as noise.

**"Isn't this just a dashboard?"**
A dashboard shows you rates. The three things here that a dashboard does not do
are detecting *when* a team changed with a probability attached, modelling how
a Fearless series changes them, and backtesting its own claims so it can tell
you which ones not to prepare against.
