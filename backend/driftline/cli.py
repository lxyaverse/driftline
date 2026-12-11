"""Driftline command line interface.

Typical first run, with no GRID dataset present:

.. code-block:: bash

    driftline build        # generate synthetic data, ingest, build features
    driftline validate     # score the detector against known change points
    driftline serve        # start the API on 127.0.0.1:8000

With the real dataset:

.. code-block:: bash

    export STL_DATA_DIR=/path/to/stl-hackathon-2026-grid-starter
    driftline probe        # report what the dataset actually contains
    driftline build
    driftline serve
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .config import SOURCE_GRID, SOURCE_SYNTHETIC, configure_logging, get_settings

LOGGER = logging.getLogger("driftline.cli")


def _print(payload: object) -> None:
    print(json.dumps(payload, indent=2, default=str))


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_probe(args: argparse.Namespace) -> int:
    """Report the event types and state fields a dataset actually contains."""
    from .ingest.envelope import discover_series_files, probe_schema

    settings = get_settings()
    root = Path(args.path).expanduser().resolve() if args.path else settings.stl_data_dir
    if root is None:
        root = settings.synthetic_dir
        LOGGER.info("no STL_DATA_DIR set; probing the synthetic dataset at %s", root)

    files = discover_series_files(root, title=args.title)
    if not files:
        print(f"No event files found under {root}", file=sys.stderr)
        return 2

    LOGGER.info("probing %d series file(s) under %s", len(files), root)
    report = probe_schema(files[: args.limit], max_events=args.max_events)
    report["root"] = str(root)
    report["series_files_found"] = len(files)
    _print(report)
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    """Generate the synthetic dataset in GRID envelope format."""
    from .ingest.synthetic import generate

    settings = get_settings()
    manifest = generate(
        settings.synthetic_dir, series_count=args.series, seed=args.seed, force=args.force
    )
    _print(manifest)
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    """Ingest events into the warehouse and build analytic features."""
    from .analytics.features import build_features
    from .ingest.envelope import discover_series_files
    from .ingest.lol_extract import extract_many
    from .ingest.synthetic import generate
    from .ingest.warehouse import build_warehouse

    settings = get_settings()
    settings.warehouse.mkdir(parents=True, exist_ok=True)

    if settings.has_grid_data:
        source = SOURCE_GRID
        root = settings.stl_data_dir
        assert root is not None
        meta_dir = root / "meta"
        files = discover_series_files(root, title="lol")
        LOGGER.info("using GRID dataset at %s (%d series files)", root, len(files))
    else:
        source = SOURCE_SYNTHETIC
        root = settings.synthetic_dir
        if args.no_generate:
            LOGGER.info("synthetic generation skipped by request")
        else:
            generate(root, series_count=args.series, seed=args.seed, force=args.regenerate)
        meta_dir = root / "meta"
        files = discover_series_files(root)
        LOGGER.info("using synthetic dataset at %s (%d series files)", root, len(files))

    if not files:
        print(
            f"No event files found under {root}. "
            "Set STL_DATA_DIR to a GRID starter clone, or run 'driftline generate'.",
            file=sys.stderr,
        )
        return 2

    report = build_warehouse(
        settings,
        extract_many(files, limit=args.limit),
        source=source,
        source_dir=root,
        meta_dir=meta_dir if meta_dir.is_dir() else None,
    )
    features = build_features(settings)

    if not args.skip_model:
        from .analytics.draft_model import train_and_store

        try:
            model_report = train_and_store(settings)
        except Exception as exc:  # noqa: BLE001 - the rest of the app still works
            LOGGER.warning("draft model training skipped: %s", exc)
            model_report = {"status": "unavailable", "reason": str(exc)}
    else:
        model_report = {"status": "skipped"}

    _print(
        {
            "warehouse": report.as_dict(),
            "features": features.as_dict(),
            "draft_model": model_report,
        }
    )
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    """Score the analytics against the synthetic dataset's ground truth."""
    from .analytics.validate import run_validation

    settings = get_settings()
    report = run_validation(settings, write=not args.no_write)
    _print(report)
    return 0 if report.get("status") == "ok" else 1


def cmd_serve(args: argparse.Namespace) -> int:
    """Run the API server."""
    import uvicorn

    settings = get_settings()
    if not settings.db_path.exists():
        print("No warehouse found. Run 'driftline build' first.", file=sys.stderr)
        return 2
    uvicorn.run(
        "driftline.api.main:app",
        host=args.host or settings.host,
        port=args.port or settings.port,
        reload=args.reload,
        log_level=settings.log_level.lower(),
    )
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    """Report what is in the warehouse right now."""
    from .ingest.warehouse import read_manifest, table_counts

    settings = get_settings()
    payload: dict[str, object] = {
        "warehouse": str(settings.warehouse),
        "grid_data_configured": settings.has_grid_data,
        "stl_data_dir": str(settings.stl_data_dir) if settings.stl_data_dir else None,
        "manifest": read_manifest(settings),
    }
    if settings.db_path.exists():
        payload["tables"] = table_counts(settings)
    else:
        payload["tables"] = {}
        payload["hint"] = "Run 'driftline build' to create the warehouse."
    _print(payload)
    return 0


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="driftline",
        description=(
            "Change-aware LoL macro scouting and Fearless draft management. "
            "Reads the GRID starter dataset from STL_DATA_DIR, or generates a "
            "labelled synthetic dataset when none is configured."
        ),
    )
    parser.add_argument("--log-level", default=None, help="DEBUG, INFO, WARNING, ERROR")
    sub = parser.add_subparsers(dest="command", required=True)

    probe = sub.add_parser("probe", help="report what a dataset actually contains")
    probe.add_argument("--path", default=None, help="dataset root (defaults to STL_DATA_DIR)")
    probe.add_argument("--title", default="lol", help="game title subdirectory")
    probe.add_argument("--limit", type=int, default=8, help="series files to scan")
    probe.add_argument("--max-events", type=int, default=60_000, help="event cap")
    probe.set_defaults(func=cmd_probe)

    generate = sub.add_parser("generate", help="write the synthetic dataset")
    generate.add_argument("--series", type=int, default=220)
    generate.add_argument("--seed", type=int, default=20260112)
    generate.add_argument("--force", action="store_true", help="regenerate even if present")
    generate.set_defaults(func=cmd_generate)

    build = sub.add_parser("build", help="ingest and build features")
    build.add_argument("--series", type=int, default=220, help="synthetic series to generate")
    build.add_argument("--seed", type=int, default=20260112)
    build.add_argument("--limit", type=int, default=None, help="cap series ingested")
    build.add_argument("--regenerate", action="store_true")
    build.add_argument("--no-generate", action="store_true")
    build.add_argument("--skip-model", action="store_true")
    build.set_defaults(func=cmd_build)

    validate = sub.add_parser("validate", help="score analytics against ground truth")
    validate.add_argument("--no-write", action="store_true")
    validate.set_defaults(func=cmd_validate)

    serve = sub.add_parser("serve", help="run the API")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    serve.add_argument("--reload", action="store_true")
    serve.set_defaults(func=cmd_serve)

    status = sub.add_parser("status", help="report warehouse state")
    status.set_defaults(func=cmd_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(args.log_level)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
