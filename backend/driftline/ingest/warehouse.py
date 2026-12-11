"""Local analytic warehouse: Parquet files plus a DuckDB database over them.

Design notes
------------
*Parquet for storage, DuckDB for querying.* The extractor streams event files
once and appends row batches to Parquet; DuckDB then reads those files directly.
That keeps peak memory flat regardless of dataset size and means a re-run of the
analytics never re-reads the compressed event stream.

*Local only.* The warehouse is a derived work of licensed data, so it is written
under a path the user controls, excluded by ``.gitignore``, and served only over
loopback. See ``DATA_POLICY.md``.

*Provenance is a first-class column.* Every build writes a manifest recording
whether the rows came from ``GRID`` or ``SYNTHETIC``, when, from which
directory, and how many rows of each kind. The API returns it on every response
and the UI renders it, so a reader can never mistake one source for the other.
"""

from __future__ import annotations

import json
import logging
import shutil
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from ..config import SOURCE_GRID, SOURCE_SYNTHETIC, Settings
from .lol_extract import ExtractedSeries

LOGGER = logging.getLogger("driftline.ingest.warehouse")

TABLES = ("series", "games", "draft_actions", "objectives", "kills")

SCHEMAS: dict[str, pa.Schema] = {
    "series": pa.schema(
        [
            ("series_id", pa.string()),
            ("tournament_id", pa.string()),
            ("tournament_name", pa.string()),
            ("started_at", pa.timestamp("us", tz="UTC")),
            ("game_count", pa.int32()),
            ("team_a_id", pa.string()),
            ("team_b_id", pa.string()),
            ("event_count", pa.int64()),
            ("reversal_count", pa.int32()),
            ("valid", pa.bool_()),
            ("note", pa.string()),
        ]
    ),
    "games": pa.schema(
        [
            ("series_id", pa.string()),
            ("game_number", pa.int32()),
            ("game_key", pa.string()),
            ("started_at", pa.timestamp("us", tz="UTC")),
            ("ended_at", pa.timestamp("us", tz="UTC")),
            ("duration_s", pa.float64()),
            ("blue_team_id", pa.string()),
            ("red_team_id", pa.string()),
            ("winner_team_id", pa.string()),
            ("side_source", pa.string()),
            ("patch", pa.string()),
            ("clock_measured_events", pa.int32()),
            ("clock_inferred_events", pa.int32()),
        ]
    ),
    "draft_actions": pa.schema(
        [
            ("series_id", pa.string()),
            ("game_number", pa.int32()),
            ("game_key", pa.string()),
            ("team_id", pa.string()),
            ("side", pa.string()),
            ("action", pa.string()),
            ("order_index", pa.int32()),
            ("phase", pa.string()),
            ("character_id", pa.string()),
            ("character_name", pa.string()),
            ("occurred_at", pa.timestamp("us", tz="UTC")),
        ]
    ),
    "objectives": pa.schema(
        [
            ("series_id", pa.string()),
            ("game_number", pa.int32()),
            ("game_key", pa.string()),
            ("team_id", pa.string()),
            ("objective", pa.string()),
            ("subtype", pa.string()),
            ("clock_s", pa.float64()),
            ("clock_source", pa.string()),
            ("occurred_at", pa.timestamp("us", tz="UTC")),
        ]
    ),
    "kills": pa.schema(
        [
            ("series_id", pa.string()),
            ("game_number", pa.int32()),
            ("game_key", pa.string()),
            ("team_id", pa.string()),
            ("victim_team_id", pa.string()),
            ("clock_s", pa.float64()),
            ("clock_source", pa.string()),
            ("occurred_at", pa.timestamp("us", tz="UTC")),
        ]
    ),
}

BATCH_ROWS = 25_000


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


class _TableWriter:
    """Buffers rows and flushes them to a Parquet file in row groups."""

    def __init__(self, path: Path, schema: pa.Schema) -> None:
        self.path = path
        self.schema = schema
        self._rows: list[dict[str, Any]] = []
        self._writer: pq.ParquetWriter | None = None
        self.row_count = 0

    def add(self, row: dict[str, Any]) -> None:
        self._rows.append(row)
        if len(self._rows) >= BATCH_ROWS:
            self.flush()

    def flush(self) -> None:
        if not self._rows:
            return
        columns = {
            field.name: [row.get(field.name) for row in self._rows] for field in self.schema
        }
        table = pa.Table.from_pydict(columns, schema=self.schema)
        if self._writer is None:
            self._writer = pq.ParquetWriter(self.path, self.schema, compression="zstd")
        self._writer.write_table(table)
        self.row_count += len(self._rows)
        self._rows.clear()

    def close(self) -> None:
        self.flush()
        if self._writer is not None:
            self._writer.close()
            self._writer = None
        elif not self.path.exists():
            # Always leave a readable file, even when a table came back empty,
            # so downstream SQL does not have to special-case missing inputs.
            pq.write_table(pa.Table.from_pydict({f.name: [] for f in self.schema}, schema=self.schema), self.path)


@dataclass
class BuildReport:
    source: str
    series_seen: int
    series_valid: int
    rows: dict[str, int]
    notes: list[str]
    duration_s: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "series_seen": self.series_seen,
            "series_valid": self.series_valid,
            "rows": self.rows,
            "notes": self.notes[:40],
            "duration_s": round(self.duration_s, 2),
        }


def build_warehouse(
    settings: Settings,
    extracted: Iterable[ExtractedSeries],
    source: str,
    source_dir: Path | None,
    meta_dir: Path | None = None,
) -> BuildReport:
    """Write Parquet tables from an extraction stream and register them in DuckDB."""
    started = datetime.now(UTC)
    parquet_dir = settings.warehouse / "tables"
    if parquet_dir.exists():
        shutil.rmtree(parquet_dir)
    parquet_dir.mkdir(parents=True, exist_ok=True)

    writers = {name: _TableWriter(parquet_dir / f"{name}.parquet", SCHEMAS[name]) for name in TABLES}
    series_seen = 0
    series_valid = 0
    notes: list[str] = []

    for result in extracted:
        series_seen += 1
        row = result.as_series_row()
        writers["series"].add(row)
        if not result.valid:
            notes.append(f"series {result.series_id}: {result.note}")
            continue
        series_valid += 1
        if result.note:
            notes.append(f"series {result.series_id}: {result.note}")
        for game in result.games:
            writers["games"].add(game)
        for action in result.draft_actions:
            writers["draft_actions"].add(action)
        for objective in result.objectives:
            writers["objectives"].add(objective)
        for kill in result.kills:
            writers["kills"].add(kill)

    rows = {}
    for name, writer in writers.items():
        writer.close()
        rows[name] = writer.row_count

    _register(settings, parquet_dir, meta_dir)

    report = BuildReport(
        source=source,
        series_seen=series_seen,
        series_valid=series_valid,
        rows=rows,
        notes=notes,
        duration_s=(datetime.now(UTC) - started).total_seconds(),
    )
    _write_manifest(settings, report, source_dir)
    LOGGER.info(
        "warehouse built from %s: %d/%d series valid, %d games, %d draft actions",
        source,
        series_valid,
        series_seen,
        rows.get("games", 0),
        rows.get("draft_actions", 0),
    )
    return report


def _register(settings: Settings, parquet_dir: Path, meta_dir: Path | None) -> None:
    """Create DuckDB views over the Parquet files, plus metadata tables."""
    settings.warehouse.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(settings.db_path)) as con:
        for name in TABLES:
            path = (parquet_dir / f"{name}.parquet").as_posix()
            con.execute(f"CREATE OR REPLACE VIEW {name} AS SELECT * FROM read_parquet('{path}')")

        _register_meta(con, meta_dir)
        con.execute("CHECKPOINT")


def _register_meta(con: duckdb.DuckDBPyConnection, meta_dir: Path | None) -> None:
    """Load ``meta/`` CSVs when present, else derive minimal stand-ins.

    The starter repository ships ``meta/teams.csv`` and ``meta/characters.csv``.
    Team names in GRID are documented as non-unique, so ids remain the join key
    everywhere and names are presentation only.
    """
    teams_csv = (meta_dir / "teams.csv") if meta_dir else None
    characters_csv = (meta_dir / "characters.csv") if meta_dir else None

    if teams_csv and teams_csv.exists():
        con.execute(
            "CREATE OR REPLACE TABLE teams_meta AS "
            f"SELECT * FROM read_csv_auto('{teams_csv.as_posix()}', header=true)"
        )
        columns = {row[1] for row in con.execute("PRAGMA table_info('teams_meta')").fetchall()}
        id_col = next((c for c in ("team_id", "id", "teamId") if c in columns), None)
        name_col = next((c for c in ("name", "team_name") if c in columns), None)
        code_col = next(
            (c for c in ("name_shortened", "nameShortened", "code", "abbreviation") if c in columns),
            None,
        )
        if id_col and name_col:
            con.execute(
                f"""
                CREATE OR REPLACE VIEW teams AS
                SELECT CAST({id_col} AS VARCHAR) AS team_id,
                       CAST({name_col} AS VARCHAR) AS name,
                       {f'CAST({code_col} AS VARCHAR)' if code_col else 'NULL'} AS code
                FROM teams_meta
                """
            )
        else:
            _derive_teams(con)
    else:
        _derive_teams(con)

    if characters_csv and characters_csv.exists():
        con.execute(
            "CREATE OR REPLACE TABLE characters_meta AS "
            f"SELECT * FROM read_csv_auto('{characters_csv.as_posix()}', header=true)"
        )
        columns = {row[1] for row in con.execute("PRAGMA table_info('characters_meta')").fetchall()}
        id_col = next((c for c in ("character_id", "id", "characterId") if c in columns), None)
        name_col = next((c for c in ("name", "character_name") if c in columns), None)
        role_col = next((c for c in ("role", "position", "lane") if c in columns), None)
        class_col = next((c for c in ("class", "champion_class", "archetype") if c in columns), None)
        if id_col and name_col:
            con.execute(
                f"""
                CREATE OR REPLACE VIEW characters AS
                SELECT CAST({id_col} AS VARCHAR) AS character_id,
                       CAST({name_col} AS VARCHAR) AS name,
                       {f'CAST({role_col} AS VARCHAR)' if role_col else 'NULL'} AS role,
                       {f'CAST({class_col} AS VARCHAR)' if class_col else 'NULL'} AS class
                FROM characters_meta
                """
            )
        else:
            _derive_characters(con)
    else:
        _derive_characters(con)


def _derive_teams(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        """
        CREATE OR REPLACE VIEW teams AS
        SELECT team_id, MAX(name) AS name, NULL AS code
        FROM (
            SELECT blue_team_id AS team_id, blue_team_id AS name FROM games WHERE blue_team_id IS NOT NULL
            UNION ALL
            SELECT red_team_id AS team_id, red_team_id AS name FROM games WHERE red_team_id IS NOT NULL
        )
        GROUP BY team_id
        """
    )


def _derive_characters(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        """
        CREATE OR REPLACE VIEW characters AS
        SELECT character_id,
               COALESCE(MAX(character_name), character_id) AS name,
               NULL AS role,
               NULL AS class
        FROM draft_actions
        WHERE character_id IS NOT NULL
        GROUP BY character_id
        """
    )


def _write_manifest(settings: Settings, report: BuildReport, source_dir: Path | None) -> None:
    manifest = {
        "source": report.source,
        "source_directory": str(source_dir) if source_dir else None,
        "built_at": datetime.now(UTC).isoformat(),
        "series_seen": report.series_seen,
        "series_valid": report.series_valid,
        "rows": report.rows,
        "build_seconds": round(report.duration_s, 2),
        "notes": report.notes[:40],
        "disclaimer": (
            "Rows derive from the GRID starter dataset; aggregates only, never redistribute records."
            if report.source == SOURCE_GRID
            else "Rows derive from Driftline's synthetic generator. Not GRID data."
        ),
    }
    settings.manifest_path.write_text(json.dumps(manifest, indent=2))


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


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


def iter_parquet_paths(settings: Settings) -> Iterator[Path]:
    yield from sorted((settings.warehouse / "tables").glob("*.parquet"))
