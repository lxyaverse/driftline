# Data policy

Driftline is built to run against the GRID starter dataset issued to
participants of the Cloud9 x JetBrains: Sky's The Limit Hackathon 2026. That
dataset is proprietary. This repository therefore follows three rules without
exception.

## 1. No GRID data in this repository

No raw event file, no extracted table, no Parquet cache, no DuckDB database and
no derived dataset built from GRID data is committed here. `.gitignore` blocks
the warehouse directory, the data directory and every `*.jsonl.zst`,
`*.parquet` and `*.duckdb` artifact so that an accidental `git add -A` cannot
include one.

Driftline reads the dataset from a local clone that you point it at:

```bash
export STL_DATA_DIR=/path/to/stl-hackathon-2026-grid-starter
```

Nothing is uploaded, hosted, mirrored or redistributed. The application serves
its API on `127.0.0.1` and is designed to be run on the machine that holds the
data.

## 2. Two clearly separated data sources

Every table, chart and number in the user interface is stamped with the source
of the data behind it.

| Source tag | Meaning |
| --- | --- |
| `GRID` | Derived from the real GRID starter dataset found at `STL_DATA_DIR`. |
| `SYNTHETIC` | Derived from the generator in `backend/driftline/ingest/synthetic.py`. |

The tag is set by the ingestion run, stored in the warehouse manifest, returned
on every API response in a `provenance` block, and rendered as a banner in the
UI. Synthetic numbers are never presented as GRID numbers. When the dataset is
synthetic, the banner is visible on every screen and cannot be dismissed.

The synthetic generator exists for one reason: so that the project is runnable
and reviewable by someone who does not have the dataset on disk. It writes the
same envelope format the real loader consumes, so the pipeline under test is the
real pipeline.

## 3. Only aggregates leave the machine

Screenshots, charts and the aggregate figures in the deck and documentation in
this repository were produced from the synthetic dataset, and are labeled as
such. If you reproduce them against GRID data, note that the GRID license
permits publishing aggregate results and charts but not the underlying records.

## AI tooling retention

Development used JetBrains AI tooling with training and retention opt-out
enabled, as the starter repository's `AGENTS.md` requires for any tool that
offers the setting. No GRID records were pasted into an AI tool; work against
the real dataset was done with code, and the agent-assisted work in this
repository was done against the synthetic generator and the documented schema.
