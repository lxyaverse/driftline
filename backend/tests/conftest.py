"""Shared fixtures.

A small synthetic dataset is generated once per test session, ingested through
the real pipeline, and reused. That makes the suite an end-to-end test of
exactly the code path a reviewer runs, rather than a set of unit tests against
hand-made fixtures that cannot catch a schema mistake.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

# Settings are read once and cached, so the environment has to be set before
# any Driftline module is imported.
_TEMP_ROOT = Path(tempfile.mkdtemp(prefix="driftline-tests-"))
os.environ["DRIFTLINE_WAREHOUSE"] = str(_TEMP_ROOT / "warehouse")
os.environ.pop("STL_DATA_DIR", None)
os.environ["DRIFTLINE_LOG_LEVEL"] = "WARNING"
os.environ["DRIFTLINE_MIN_SAMPLE"] = "8"

SERIES_COUNT = 70
SEED = 4242


@pytest.fixture(scope="session")
def settings():
    from driftline.config import configure_logging, get_settings

    configure_logging("WARNING")
    return get_settings()


@pytest.fixture(scope="session")
def built_warehouse(settings) -> Iterator[object]:
    """Generate, ingest and feature-build a dataset once for the whole session."""
    from driftline.analytics.draft_model import train_and_store
    from driftline.analytics.features import build_features
    from driftline.ingest.envelope import discover_series_files
    from driftline.ingest.lol_extract import extract_many
    from driftline.ingest.synthetic import generate
    from driftline.ingest.warehouse import build_warehouse

    settings.warehouse.mkdir(parents=True, exist_ok=True)
    generate(settings.synthetic_dir, series_count=SERIES_COUNT, seed=SEED, force=True)
    files = discover_series_files(settings.synthetic_dir)
    assert files, "synthetic generator produced no event files"

    build_warehouse(
        settings,
        extract_many(files),
        source="SYNTHETIC",
        source_dir=settings.synthetic_dir,
        meta_dir=settings.synthetic_dir / "meta",
    )
    build_features(settings)
    # A 70-series dataset can fall just under the training minimum; the tests
    # that need a model skip themselves rather than failing here.
    with contextlib.suppress(ValueError):
        train_and_store(settings)

    yield settings
    shutil.rmtree(_TEMP_ROOT, ignore_errors=True)


@pytest.fixture()
def connection(built_warehouse):
    import duckdb

    con = duckdb.connect(str(built_warehouse.db_path), read_only=True)
    try:
        yield con
    finally:
        con.close()


@pytest.fixture()
def any_team(connection) -> str:
    row = connection.execute(
        "SELECT team_id FROM team_games GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 1"
    ).fetchone()
    assert row, "no teams in the warehouse"
    return row[0]


@pytest.fixture(scope="session")
def client(built_warehouse):
    from fastapi.testclient import TestClient

    from driftline.api.main import app

    with TestClient(app) as test_client:
        yield test_client
