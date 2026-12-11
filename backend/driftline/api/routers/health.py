"""Meta endpoints: health, provenance, the metric registry and dataset shape."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException

from ...analytics.features import detect_capabilities
from ...analytics.metrics import DEFAULT_DRIFT_METRICS, METRICS, resolve_availability
from ...config import get_settings

router = APIRouter()


@router.get("/health")
def health() -> dict[str, Any]:
    from ..main import counts, warehouse

    settings = get_settings()
    return {
        "status": "ok" if warehouse.ready else "no_warehouse",
        "warehouse_path": str(settings.warehouse),
        "grid_data_configured": settings.has_grid_data,
        "tables": counts(),
        "provenance": warehouse.provenance(),
    }


@router.get("/meta")
def meta() -> dict[str, Any]:
    """Everything the UI needs to render itself.

    The metric registry, which metrics this dataset supports and why the rest
    are withheld, the teams, and the configured thresholds. The UI reads this
    once on load rather than hardcoding any of it, so a dataset that cannot
    support a panel gets an explanation instead of an empty chart.
    """
    from ..main import warehouse

    con = warehouse.connection
    settings = get_settings()

    def produce() -> dict[str, Any]:
        capabilities = detect_capabilities(con)
        availability = resolve_availability(capabilities)
        teams = [
            {
                "team_id": row[0],
                "name": row[1],
                "code": row[2],
                "games": int(row[3]),
                "wins": int(row[4] or 0),
                "win_rate": round(float(row[4] or 0) / row[3], 4) if row[3] else None,
            }
            for row in con.execute(
                """
                SELECT tg.team_id,
                       COALESCE(t.name, tg.team_id) AS name,
                       t.code,
                       COUNT(*) AS games,
                       SUM(CASE WHEN tg.won = 1 THEN 1 ELSE 0 END) AS wins
                FROM team_games tg
                LEFT JOIN teams t USING (team_id)
                GROUP BY 1, 2, 3
                HAVING COUNT(*) >= 1
                ORDER BY games DESC, name
                """
            ).fetchall()
        ]

        tournaments = [
            {"tournament_id": row[0], "name": row[1], "series": int(row[2])}
            for row in con.execute(
                """
                SELECT tournament_id, COALESCE(tournament_name, tournament_id), COUNT(*)
                FROM series
                WHERE tournament_id IS NOT NULL
                GROUP BY 1, 2
                ORDER BY 3 DESC
                """
            ).fetchall()
        ]

        patches = [
            row[0]
            for row in con.execute(
                "SELECT patch FROM games WHERE patch IS NOT NULL GROUP BY 1 ORDER BY 1"
            ).fetchall()
        ]

        home_team_id = _home_team(con, settings)

        return {
            "provenance": warehouse.provenance(),
            "metrics": [metric.as_dict() for metric in METRICS],
            "default_drift_metrics": [
                key for key in DEFAULT_DRIFT_METRICS if key in availability.available
            ],
            "availability": availability.as_dict(),
            "teams": teams,
            "tournaments": tournaments,
            "patches": patches,
            "home_team_id": home_team_id,
            "settings": {
                "min_sample": settings.min_sample,
                "changepoint_threshold": settings.changepoint_threshold,
                "persistence_horizon": settings.persistence_horizon,
            },
        }

    return warehouse.cached(("meta",), produce)


def _home_team(con: Any, settings: Any) -> str | None:
    """Which team the self-scout view defaults to.

    On synthetic data the generator names one. On GRID data, any team whose
    name contains "Cloud9" is preferred, since that is whose coaching staff
    this is built for; otherwise the team with the most games, so the view is
    never empty.
    """
    manifest = settings.synthetic_dir / "synthetic_manifest.json"
    if manifest.exists():
        try:
            declared = json.loads(manifest.read_text()).get("home_team_id")
        except json.JSONDecodeError:
            declared = None
        if declared:
            row = con.execute(
                "SELECT team_id FROM team_games WHERE team_id = ? LIMIT 1", [declared]
            ).fetchone()
            if row:
                return row[0]

    row = con.execute(
        """
        SELECT tg.team_id
        FROM team_games tg
        LEFT JOIN teams t USING (team_id)
        WHERE lower(COALESCE(t.name, '')) LIKE '%cloud9%'
        GROUP BY 1
        ORDER BY COUNT(*) DESC
        LIMIT 1
        """
    ).fetchone()
    if row:
        return row[0]

    row = con.execute(
        "SELECT team_id FROM team_games GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 1"
    ).fetchone()
    return row[0] if row else None


@router.get("/model")
def model_report() -> dict[str, Any]:
    """The draft model's held-out performance, exactly as measured."""
    from ...analytics.draft_model import model_summary
    from ..main import warehouse

    settings = get_settings()
    report = model_summary(settings)
    return {"provenance": warehouse.provenance(), "model": report}


@router.get("/validation")
def validation_report() -> dict[str, Any]:
    """The last validation run, or an instruction to produce one."""
    from ..main import warehouse

    settings = get_settings()
    path = settings.warehouse / "validation.json"
    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="No validation report yet. Run 'driftline validate'.",
        )
    try:
        payload = json.loads(path.read_text())
    except json.JSONDecodeError as exc:  # pragma: no cover
        raise HTTPException(status_code=500, detail="validation.json is unreadable") from exc
    return {"provenance": warehouse.provenance(), "validation": payload}
