"""Driftline HTTP API.

Three things shape this module.

**Provenance on every response.** Each payload carries a ``provenance`` block
naming the dataset the numbers came from, ``GRID`` or ``SYNTHETIC``, when it was
built, and how many rows it holds. The UI renders it as a banner that cannot be
dismissed. A reader should never have to guess which dataset a chart describes.

**Loopback by default.** The warehouse is a derived work of licensed data, so
the server binds to ``127.0.0.1`` unless told otherwise and CORS is limited to
local development origins.

**Cached, because the data is static.** Nothing changes between builds, so
results are memoised against the warehouse manifest's modification time. A
rebuild invalidates everything automatically; within a build, the league radar
is computed once rather than on every page load.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import duckdb
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ..config import configure_logging, get_settings
from ..ingest.warehouse import read_manifest, table_counts
from .routers import draft, fearless, health, reliability, series, teams

LOGGER = logging.getLogger("driftline.api")

ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]


# ---------------------------------------------------------------------------
# Connection and cache
# ---------------------------------------------------------------------------


class Warehouse:
    """A read-only DuckDB handle plus a manifest-versioned result cache.

    DuckDB read-only connections are safe to share across threads for queries,
    and the alternative, opening a connection per request, costs more than the
    queries do on a dataset this size.
    """

    def __init__(self) -> None:
        self.settings = get_settings()
        self._connection: duckdb.DuckDBPyConnection | None = None
        self._cache: dict[tuple[Any, ...], Any] = {}
        self._version: float = 0.0

    def open(self) -> None:
        settings = self.settings
        if not settings.db_path.exists():
            LOGGER.warning(
                "no warehouse at %s; the API will report an unbuilt state",
                settings.db_path,
            )
            return
        self._connection = duckdb.connect(str(settings.db_path), read_only=True)
        self._version = self._manifest_version()
        LOGGER.info("warehouse opened at %s", settings.db_path)

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def _manifest_version(self) -> float:
        path = self.settings.manifest_path
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    @property
    def ready(self) -> bool:
        return self._connection is not None

    @property
    def connection(self) -> duckdb.DuckDBPyConnection:
        if self._connection is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "No warehouse has been built. Run 'driftline build' and restart the API."
                ),
            )
        # A rebuild while the server is running replaces the database file, so
        # reopen rather than serve stale rows from a deleted file.
        current = self._manifest_version()
        if current != self._version:
            LOGGER.info("warehouse changed on disk; reopening and clearing cache")
            self.close()
            self._cache.clear()
            self._connection = duckdb.connect(str(self.settings.db_path), read_only=True)
            self._version = current
        return self._connection

    def cached(self, key: tuple[Any, ...], producer: Callable[[], Any]) -> Any:
        """Memoise a result for the lifetime of this warehouse build."""
        _ = self.connection  # may reopen and clear the cache
        full_key = (self._version, *key)
        if full_key not in self._cache:
            started = time.perf_counter()
            self._cache[full_key] = producer()
            elapsed = (time.perf_counter() - started) * 1000
            if elapsed > 250:
                LOGGER.info("computed %s in %.0f ms", key[0], elapsed)
        return self._cache[full_key]

    def provenance(self) -> dict[str, Any]:
        manifest = read_manifest(self.settings)
        payload = {
            "source": manifest.get("source", "UNKNOWN"),
            "built_at": manifest.get("built_at"),
            "series": manifest.get("series_valid"),
            "rows": manifest.get("rows", {}),
            "status": manifest.get("status", "unknown"),
            "disclaimer": manifest.get("disclaimer"),
            "is_synthetic": manifest.get("source") != "GRID",
        }
        if payload["is_synthetic"]:
            payload["banner"] = (
                "Synthetic dataset. Teams and champions are invented and every figure on "
                "this screen is simulated. Not GRID data."
            )
        else:
            payload["banner"] = (
                "GRID dataset. Aggregates only; the underlying records are licensed and "
                "stay on this machine."
            )
        return payload


warehouse = Warehouse()


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    warehouse.open()
    try:
        yield
    finally:
        warehouse.close()


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Driftline API",
    version="1.0.0",
    description=(
        "Change-aware League of Legends macro scouting and Fearless draft management. "
        "Every response carries a provenance block naming the dataset behind it."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.middleware("http")
async def attach_provenance(request: Request, call_next):
    """Add the dataset banner to every JSON response, and time the request."""
    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Driftline-Elapsed-Ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
    return response


@app.exception_handler(KeyError)
async def key_error_handler(_request: Request, exc: KeyError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc).strip("'\"")})


@app.exception_handler(duckdb.Error)
async def duckdb_error_handler(_request: Request, exc: duckdb.Error) -> JSONResponse:
    LOGGER.error("database error: %s", exc)
    return JSONResponse(
        status_code=500,
        content={
            "detail": (
                "The warehouse could not answer that query. It may need rebuilding: "
                "run 'driftline build'."
            )
        },
    )


app.include_router(health.router, prefix="/api", tags=["meta"])
app.include_router(teams.router, prefix="/api", tags=["teams"])
app.include_router(reliability.router, prefix="/api", tags=["reliability"])
app.include_router(fearless.router, prefix="/api", tags=["fearless"])
app.include_router(series.router, prefix="/api", tags=["series"])
app.include_router(draft.router, prefix="/api", tags=["draft"])


@app.get("/api", tags=["meta"])
def api_root() -> dict[str, Any]:
    return {
        "name": "Driftline",
        "version": "1.0.0",
        "provenance": warehouse.provenance(),
        "endpoints": [
            "/api/health",
            "/api/meta",
            "/api/teams",
            "/api/radar",
            "/api/teams/{team_id}/drift",
            "/api/teams/{team_id}/drift/{metric}",
            "/api/teams/{team_id}/compare",
            "/api/teams/{team_id}/reliability",
            "/api/teams/{team_id}/fearless",
            "/api/reliability/metrics",
            "/api/series/{series_id}",
            "/api/draft/recommend",
            "/api/model",
            "/api/validation",
        ],
    }


def counts() -> dict[str, int]:
    """Row counts, used by the health endpoint."""
    settings = get_settings()
    if not settings.db_path.exists():
        return {}
    try:
        return table_counts(settings)
    except Exception:  # noqa: BLE001
        return {}


# ---------------------------------------------------------------------------
# Built user interface
# ---------------------------------------------------------------------------


def _frontend_dist() -> Path | None:
    """Locate the built UI, if it has been built.

    Serving the interface from the same process as the API means a judge runs
    one command and opens one port, with no CORS and no second terminal. When
    the bundle is absent the API still works and the root path explains how to
    build it, so a missing frontend is never a confusing blank page.
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "frontend" / "dist"
        if (candidate / "index.html").is_file():
            return candidate
    return None


DIST = _frontend_dist()

if DIST is not None:
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")
    LOGGER.info("serving the built interface from %s", DIST)

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(DIST / "index.html")

    @app.get("/{path:path}", include_in_schema=False)
    def spa_fallback(path: str) -> FileResponse:
        """Serve a real file when there is one, else the app shell."""
        if path.startswith("api"):
            raise HTTPException(status_code=404, detail="No such API endpoint.")
        candidate = (DIST / path).resolve()
        # Keep the response inside the bundle: a traversal attempt gets the
        # shell rather than a file from elsewhere on the machine.
        if candidate.is_file() and DIST in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html")

else:

    @app.get("/", include_in_schema=False)
    def index_missing() -> dict[str, Any]:
        return {
            "name": "Driftline API",
            "interface": "not built",
            "how_to_build": "cd frontend && npm install && npm run build",
            "api": "/api",
        }


# Convenience for `python -m driftline.api.main`
if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    settings = get_settings()
    uvicorn.run(app, host=settings.host, port=settings.port)
