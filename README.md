<div align="center">

# Driftline

**Scout what changed, not what's average.**

Change-aware League of Legends macro scouting and Fearless draft management,
built for the Cloud9 × JetBrains: Sky's The Limit Hackathon 2026 (Category 2).

</div>

---

## The problem

A team that avoided the grub fight for nine weeks and then started taking it
every game has a season average near 50%. That number describes neither the
team you watched nor the team you are about to play.

Every League scouting tool reports averages. That leaves three gaps:

1. **Nothing says when a team changed.** Averages and rolling windows blur a
   regime shift instead of locating it. An analyst finds it by watching VODs,
   or not at all.
2. **Fearless breaks the pooled average.** Under Fearless draft every champion
   either side picks is gone for the rest of the series. By game three a team
   drafts from a thinner pool, so a report built on pooled games describes
   their game one and nothing after it.
3. **Nobody reports whether a tendency is real.** A rate from nineteen games
   arrives with the same authority as one from ninety. Preparation gets spent
   on noise.

## What Driftline does

| | |
| --- | --- |
| **Drift radar** | Exact Bayesian change-point detection over each team's match history. Reports the probability a team's behaviour changed, when, a credible window for the timing, and the games either side of the boundary to review. |
| **Fearless arc** | Models how a series thins each role's champion pool, and tests what a team actually does from game three onward with a split fixed in advance. |
| **Receipts** | A walk-forward backtest on every claim. Each tendency carries a tier: did knowing this team's own history beat knowing only the league average, out of sample? |
| **Draft board** | A live Fearless board that knows the lockout, ranks each pick and ban with its Monte Carlo error, and prices what a pick costs the team's pool for games four and five. |
| **Window test** | When you already have a hypothesis, a pre-specified two-window test on the same data, at full statistical power. |

The product thesis in one line: **other tools tell a coach what a team does;
Driftline tells them what the team changed, and whether that claim has ever
held up.**

## Screenshots

| | |
| --- | --- |
| ![Drift radar](docs/screenshots/01-radar.png) | ![Opponent dossier](docs/screenshots/02-team.png) |
| **Drift radar** — every finding carries its confidence, its backtest tier and when it happened | **Opponent dossier** — inferred regimes, the league baseline, the receipts, and a review queue |
| ![Fearless arc](docs/screenshots/04-fearless.png) | ![Reliability](docs/screenshots/07-reliability.png) |
| **Fearless arc** — how much of each role's pick value survives into each game of a series | **Reliability** — the analytics marking their own work, including the metrics that come back as noise |

## Quick start

No dataset is required to run it. Driftline ships a synthetic generator that
writes the same envelope format as the real feed, so a reviewer can see every
screen in two commands.

```bash
# 1. Backend
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# 2. Interface
cd ../frontend
npm install
npm run build

# 3. Build the warehouse and serve
cd ../backend
driftline build        # generates synthetic data, ingests, builds features, trains the model
driftline validate     # scores the analytics against ground truth
driftline serve        # http://127.0.0.1:8000
```

Open <http://127.0.0.1:8000>. The API and the built interface are served by the
same process, so there is one command and one port.

### Deploying on Vercel

The root `vercel.json` configures separate `backend` (FastAPI) and `frontend`
(Vite) services. The frontend is routed at `/`, and `/api` plus `/api/*` are
routed to the backend. The backend build command creates the synthetic
warehouse used by the API; no service binding is needed because the browser
calls the public, same-origin `/api` routes.

### Running against the real GRID dataset

```bash
export STL_DATA_DIR=/absolute/path/to/stl-hackathon-2026-grid-starter
driftline probe        # report what the dataset actually contains, before trusting anything
driftline build
driftline serve
```

`driftline probe` is worth running first. The starter repository documents the
LoL event types but does not guarantee which state fields are populated for a
given tournament, so Driftline measures rather than assumes: it reports the
event types present, the state keys, and whether player positions exist. Metrics
whose requirements are missing are withheld with the reason recorded, and the
interface explains the absence instead of rendering an empty chart.

## Commands

| Command | What it does |
| --- | --- |
| `driftline probe` | Report the event types and state fields a dataset actually contains |
| `driftline generate` | Write the synthetic dataset in GRID envelope format |
| `driftline build` | Ingest, build features, train the draft model |
| `driftline validate` | Score the detector against ground truth; measure the false-positive rate |
| `driftline serve` | Run the API and serve the built interface |
| `driftline status` | Report what is in the warehouse right now |

Every command takes `--log-level` and prints JSON, so they compose.

## Architecture

![Architecture](docs/architecture.png)

The shape of the system follows from one constraint: **the GRID dataset is
proprietary, so nothing derived from it may leave the machine.** That rules out
a hosted service and a managed database, and it is why the warehouse is local,
the API binds to loopback, and the interface is served from the same process
rather than a CDN.

```
backend/driftline/
├── config.py              Settings; GRID vs synthetic resolution
├── cli.py                 probe · generate · build · validate · serve · status
├── ingest/
│   ├── envelope.py        Streaming zstd JSONL reader, cumulative state, reversals
│   ├── lol_extract.py     Draft, objectives, kills and sides into flat rows
│   ├── synthetic.py       Labelled generator in the same envelope format
│   └── warehouse.py       Parquet writer, DuckDB views, provenance manifest
├── analytics/
│   ├── metrics.py         The metric registry and dataset capability gating
│   ├── features.py        team_games and team_game_metrics, strictly causal
│   ├── stats.py           Wilson intervals, two-proportion tests, skill scores
│   ├── changepoint.py     Exact Bayesian multiple change-point inference
│   ├── drift.py           The radar: findings, ranking, window comparison
│   ├── persistence.py     Walk-forward backtest and reliability tiers
│   ├── fearless.py        Pool depletion and the within-series arc
│   ├── draft_model.py     Calibrated model, Elo, Monte Carlo counterfactuals
│   └── validate.py        Scores the analytics against ground truth
└── api/                   FastAPI, provenance on every response
frontend/src/
├── lib/api.ts             Typed client mirroring the API payloads
├── components/charts.tsx  Hand-built SVG charts
└── pages/                 Radar · Opponent · Fearless · Draft · Reliability
```

### Data model

Five base tables (`series`, `games`, `draft_actions`, `objectives`, `kills`)
are derived from the event stream, then two analytic tables are built on top:

- **`team_games`** — one row per team per game: side, opponent, result, patch,
  tournament, and a chronological index of that game within the team's own
  history. That index is what makes "eight games ago" a well-defined phrase.
- **`team_game_metrics`** — long format: one row per team per game per metric,
  with a success count and a trial count. A metric that does not apply to a
  game has no row at all, which keeps denominators correct without special
  cases: `blue_first_pick_top` exists only for games the team played on blue
  side, so its rate is automatically over blue-side games.

## Technology, and why

| | | |
| --- | --- | --- |
| **Python 3.11+** | Analytics engine | The statistics are written out, not imported. numpy and scikit-learn only where they earn it. |
| **DuckDB + Parquet** | Local warehouse | Columnar analytics with no server. Streaming writes keep peak memory flat whatever the dataset size. |
| **zstandard** | Event ingestion | GRID ships zstd JSONL. Read as a stream, never loaded whole: a single series can approach a gigabyte uncompressed. |
| **FastAPI** | API layer | Typed request validation, automatic OpenAPI, and it serves the built interface from the same process. |
| **React 18 + TypeScript** | Interface | Types mirror the API, so a response-shape change is a compile error rather than a blank panel. |
| **Vite** | Build | 63 KB gzipped, zero runtime dependencies. Charts are hand-built SVG so the bundle works with no network. |

## Environment variables

Every value has a working default, so Driftline runs with no `.env` at all.
See `.env.example`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `STL_DATA_DIR` | *unset* | Absolute path to a GRID starter clone. Unset runs the synthetic dataset. |
| `DRIFTLINE_WAREHOUSE` | `./warehouse` | Where Parquet and DuckDB are written. Gitignored. |
| `DRIFTLINE_HOST` | `127.0.0.1` | API bind address. Loopback by default, deliberately. |
| `DRIFTLINE_PORT` | `8000` | API port. |
| `DRIFTLINE_MIN_SAMPLE` | `8` | Games before a tendency is scored rather than withheld. |
| `DRIFTLINE_CHANGEPOINT_THRESHOLD` | `0.80` | Posterior a change must reach to be reported. |
| `DRIFTLINE_PERSISTENCE_HORIZON` | `3` | Forward window, in games, for the backtest. |
| `DRIFTLINE_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`. |

## Testing

```bash
cd backend
pytest -q                 # 110 tests
ruff check driftline tests

cd ../frontend
npm run typecheck
npm run build
```

The suite generates a small dataset, ingests it through the real pipeline, and
tests against that, so it exercises the code path a reviewer actually runs
rather than hand-made fixtures that cannot catch a schema mistake. The tests
that matter most:

- `test_statistics.py` pins the detector's calibration: it must find a known
  change, recover three regimes where a greedy splitter cannot, and stay quiet
  on stationary data (measured false-positive rate under 5% in the test, ~1% in
  the full validation run).
- `test_analytics.py::test_backtest_is_causal_and_cannot_see_the_future` is the
  test the headline feature rests on. If a fold could see one game from its own
  forward window, every metric would backtest as reliable and the reliability
  tiers would be meaningless.
- `test_ingest.py` pins the GRID format behaviours: partial state must
  accumulate, reversals must subtract, a concatenated second session must not
  contaminate the first, and a malformed line must be skipped rather than
  aborting a file.

## Validation

`driftline validate` scores the analytics against ground truth the synthetic
generator writes to a file the pipeline never reads.

```
Change points: 5 of 6 scripted shifts surfaced, 5 confirmed at the reporting
  threshold, 4 with the true game inside the credible window.
Timing: median error 1 game.
Pre-specified window test recovered 5 of 6 at p < 0.05.
False positives: at most 1.2% of stationary sequences flagged.
Draft model: test AUC 0.573 against a draft-time ceiling of 0.693.
```

Full method, including what the numbers do *not* say, is in
[METHODOLOGY.md](METHODOLOGY.md).

## Data policy

The GRID dataset is proprietary. No record, extract, cache or database built
from it is in this repository; `.gitignore` blocks the warehouse and every
`*.jsonl.zst`, `*.parquet` and `*.duckdb` artifact so an accidental `git add -A`
cannot include one. Every API response carries a provenance block naming the
dataset behind it, and the interface renders it as a banner that cannot be
dismissed. See [DATA_POLICY.md](DATA_POLICY.md).

## Documents

| | |
| --- | --- |
| [METHODOLOGY.md](METHODOLOGY.md) | The statistics, what was measured, and what was tried and rejected |
| [AI_SHOWCASE.md](AI_SHOWCASE.md) | How JetBrains tooling and AI agents were actually used |
| [DATA_POLICY.md](DATA_POLICY.md) | Licensing, provenance and what never leaves the machine |
| [docs/DEMO.md](docs/DEMO.md) | Three-minute demo script with speaking notes |
| [docs/SUBMISSION.md](docs/SUBMISSION.md) | Devpost submission copy |
| [deck/Driftline.pptx](deck/Driftline.pptx) | Twelve-slide pitch deck |

## Licence

Code: MIT, see [LICENSE](LICENSE). The licence covers the source only, not the
GRID dataset.
