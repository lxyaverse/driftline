"""Lightweight warehouse readers.

Kept apart from ``warehouse.py`` so the API can start without importing
pyarrow, which is only needed when the warehouse is built.
"""

from __future__ import annotations

import json
from typing import Any

import duckdb

from ..config import SOURCE_SYNTHETIC, Settings

TABLES = ("series", "games", "draft_actions", "objectives", "kills")


def connect(settings: Settings, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    """Open the warehouse. Raises a clear error when it has not been built."""
    if not settings.db_path.exists():
        raise FileNotFoundError(
            f"No warehouse at {settings.db_path}. Run 'driftline build' first."
        )
    return duckdb.connect(str(settings.db_path), read_only=read_only)


def read_manifest(settings: Settings) -> dict[str, Any]:
    if not settings.manifest_path.exists():
        return {"source": SOURCE_SYNTHETIC, "built_at": None, "rows": {}, "status": "not_built"}
    try:
        data = json.loads(settings.manifest_path.read_text())
    except json.JSONDecodeError:
        return {"source": "UNKNOWN", "status": "manifest_unreadable"}
    data["status"] = "ready"
    return data


def table_counts(settings: Settings) -> dict[str, int]:
    counts: dict[str, int] = {}
    with connect(settings) as con:
        for name in (*TABLES, "team_games", "team_game_metrics"):
            try:
                counts[name] = int(con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
            except duckdb.Error:
                counts[name] = 0
    return counts
