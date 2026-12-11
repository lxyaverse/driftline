"""Runtime configuration for Driftline.

Every setting has a working default so that the application starts with no
environment file at all. The one setting that materially changes behaviour is
``stl_data_dir``: when it points at a local clone of the GRID starter
repository, Driftline ingests the real dataset; when it is unset, Driftline
falls back to the synthetic generator and labels everything it produces.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

LOGGER = logging.getLogger("driftline")

#: Provenance tag written into the warehouse manifest and returned by the API.
SOURCE_GRID = "GRID"
SOURCE_SYNTHETIC = "SYNTHETIC"


def _env_path(name: str) -> Path | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    return Path(raw).expanduser().resolve()


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        LOGGER.warning("%s=%r is not an integer; using %d", name, raw, default)
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        LOGGER.warning("%s=%r is not a number; using %s", name, raw, default)
        return default


@dataclass(frozen=True)
class Settings:
    """Resolved configuration."""

    stl_data_dir: Path | None
    warehouse: Path
    host: str
    port: int
    min_sample: int
    changepoint_threshold: float
    persistence_horizon: int
    log_level: str

    @property
    def has_grid_data(self) -> bool:
        """True when a usable GRID starter clone is configured.

        The check looks for the ``lol`` directory the starter repository
        documents, so a path that merely exists but holds something else is
        rejected rather than silently producing an empty warehouse.
        """
        if self.stl_data_dir is None:
            return False
        return (self.stl_data_dir / "lol").is_dir()

    @property
    def source_tag(self) -> str:
        return SOURCE_GRID if self.has_grid_data else SOURCE_SYNTHETIC

    @property
    def db_path(self) -> Path:
        return self.warehouse / "driftline.duckdb"

    @property
    def manifest_path(self) -> Path:
        return self.warehouse / "manifest.json"

    @property
    def synthetic_dir(self) -> Path:
        """Where the synthetic generator writes its GRID-format event files."""
        return self.warehouse / "synthetic"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    warehouse = _env_path("DRIFTLINE_WAREHOUSE") or (Path.cwd() / "warehouse").resolve()
    settings = Settings(
        stl_data_dir=_env_path("STL_DATA_DIR"),
        warehouse=warehouse,
        host=os.environ.get("DRIFTLINE_HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=_env_int("DRIFTLINE_PORT", 8000),
        min_sample=max(3, _env_int("DRIFTLINE_MIN_SAMPLE", 8)),
        changepoint_threshold=min(
            0.999, max(0.5, _env_float("DRIFTLINE_CHANGEPOINT_THRESHOLD", 0.80))
        ),
        persistence_horizon=max(1, _env_int("DRIFTLINE_PERSISTENCE_HORIZON", 3)),
        log_level=os.environ.get("DRIFTLINE_LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )
    return settings


def configure_logging(level: str | None = None) -> None:
    """Install a single stream handler. Safe to call more than once."""
    resolved = (level or get_settings().log_level).upper()
    root = logging.getLogger("driftline")
    root.setLevel(getattr(logging, resolved, logging.INFO))
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
        )
        root.addHandler(handler)
    root.propagate = False
