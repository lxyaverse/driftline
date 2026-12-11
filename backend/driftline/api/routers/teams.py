"""Team endpoints: the drift radar, per-metric detail, and window comparisons."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ...analytics import drift as drift_module
from ...analytics.features import available_metrics
from ...analytics.metrics import METRICS_BY_KEY
from ...analytics.persistence import attach_reliability
from ...config import get_settings

router = APIRouter()


def _require_team(con: Any, team_id: str) -> None:
    row = con.execute(
        "SELECT 1 FROM team_games WHERE team_id = ? LIMIT 1", [team_id]
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Unknown team '{team_id}'.")


def _team_label(con: Any, team_id: str) -> dict[str, Any]:
    row = con.execute(
        """
        SELECT COALESCE(t.name, tg.team_id), t.code, COUNT(*),
               SUM(CASE WHEN tg.won = 1 THEN 1 ELSE 0 END)
        FROM team_games tg
        LEFT JOIN teams t USING (team_id)
        WHERE tg.team_id = ?
        GROUP BY 1, 2
        """,
        [team_id],
    ).fetchone()
    if not row:
        return {"team_id": team_id, "name": team_id, "games": 0}
    return {
        "team_id": team_id,
        "name": row[0],
        "code": row[1],
        "games": int(row[2]),
        "wins": int(row[3] or 0),
        "win_rate": round(float(row[3] or 0) / row[2], 4) if row[2] else None,
    }


@router.get("/teams")
def list_teams() -> dict[str, Any]:
    from ..main import warehouse

    con = warehouse.connection

    def produce() -> list[dict[str, Any]]:
        return [
            {
                "team_id": row[0],
                "name": row[1],
                "code": row[2],
                "games": int(row[3]),
                "wins": int(row[4] or 0),
                "win_rate": round(float(row[4] or 0) / row[3], 4) if row[3] else None,
                "last_played": row[5].isoformat() if row[5] else None,
            }
            for row in con.execute(
                """
                SELECT tg.team_id, COALESCE(t.name, tg.team_id), t.code,
                       COUNT(*), SUM(CASE WHEN tg.won = 1 THEN 1 ELSE 0 END),
                       MAX(tg.started_at)
                FROM team_games tg
                LEFT JOIN teams t USING (team_id)
                GROUP BY 1, 2, 3
                ORDER BY 4 DESC, 2
                """
            ).fetchall()
        ]

    return {"provenance": warehouse.provenance(), "teams": warehouse.cached(("teams",), produce)}


@router.get("/radar")
def radar(
    limit: int = Query(30, ge=1, le=120),
    include_reliability: bool = Query(True),
) -> dict[str, Any]:
    """League-wide drift: what moved, ranked by how much it should change prep.

    This is the Monday-morning view. It is the most expensive query in the
    application, so it is computed once per warehouse build and cached.
    """
    from ..main import warehouse

    con = warehouse.connection
    settings = get_settings()

    def produce() -> list[dict[str, Any]]:
        findings = drift_module.league_radar(con, settings, limit=limit)
        if include_reliability:
            attach_reliability(con, findings, settings)
        labels = {}
        for finding in findings:
            if finding.team_id not in labels:
                labels[finding.team_id] = _team_label(con, finding.team_id)
        payload = []
        for finding in findings:
            row = finding.as_dict()
            row["team"] = labels[finding.team_id]
            payload.append(row)
        return payload

    findings = warehouse.cached(("radar", limit, include_reliability), produce)
    return {
        "provenance": warehouse.provenance(),
        "count": len(findings),
        "findings": findings,
        "legend": {
            "shift_confirmed": "Change reported at or above the confidence threshold.",
            "shift_possible": "Change more likely than not, below the threshold.",
            "watch": "Early signs only. Worth a look, not worth a game plan.",
            "stable": "No evidence of a change in this tendency.",
        },
    }


@router.get("/teams/{team_id}/drift")
def team_drift(
    team_id: str,
    include_reliability: bool = Query(True),
) -> dict[str, Any]:
    """Every tendency for one team, ranked, each with its backtest."""
    from ..main import warehouse

    con = warehouse.connection
    settings = get_settings()
    _require_team(con, team_id)

    def produce() -> dict[str, Any]:
        findings = drift_module.analyse_team(con, team_id, settings)
        if include_reliability:
            attach_reliability(con, findings, settings)
        return {
            "team": _team_label(con, team_id),
            "findings": [finding.as_dict() for finding in findings],
        }

    payload = warehouse.cached(("team_drift", team_id, include_reliability), produce)
    return {"provenance": warehouse.provenance(), **payload}


@router.get("/teams/{team_id}/drift/{metric}")
def team_metric_detail(team_id: str, metric: str) -> dict[str, Any]:
    """One tendency in full: the game-by-game series and the boundary curve.

    The boundary curve is what makes the flag inspectable. It shows the
    probability the regime changed at each game, so a coach can see whether the
    model is confident about *when* or only about *whether*.
    """
    from ..main import warehouse

    con = warehouse.connection
    settings = get_settings()
    _require_team(con, team_id)
    if metric not in METRICS_BY_KEY:
        raise HTTPException(status_code=404, detail=f"Unknown metric '{metric}'.")
    # A metric can be real but unsupported by this dataset, which is a
    # different answer from "no such metric" and gets a different status.
    if metric not in available_metrics(con):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Metric '{metric}' is in the registry but this dataset does not "
                "support it. See /api/meta for which metrics are available and why."
            ),
        )

    def produce() -> dict[str, Any]:
        finding = drift_module.analyse_team_metric(con, team_id, metric, settings)
        attach_reliability(con, [finding], settings)
        return {
            "team": _team_label(con, team_id),
            "finding": finding.as_dict(include_series=True),
        }

    payload = warehouse.cached(("team_metric", team_id, metric), produce)
    return {"provenance": warehouse.provenance(), **payload}


@router.get("/teams/{team_id}/compare")
def compare(
    team_id: str,
    metric: str = Query(..., description="Metric key to compare."),
    split_at: int | None = Query(None, ge=0, description="Team game number to split on."),
    recent_games: int | None = Query(
        None, ge=2, le=200, description="Compare the last N observations against earlier ones."
    ),
    patch: str | None = Query(None, description="Split at this team's first game on a patch."),
) -> dict[str, Any]:
    """Pre-specified two-window test, at a split the analyst chooses.

    The radar scans for a boundary and pays for the search. This does not: the
    hypothesis is declared in the request, so the test keeps its full power.
    Exactly one of ``split_at``, ``recent_games`` or ``patch`` should be given;
    with none, the midpoint of the team's history is used.
    """
    from ..main import warehouse

    con = warehouse.connection
    _require_team(con, team_id)
    if metric not in METRICS_BY_KEY:
        raise HTTPException(status_code=404, detail=f"Unknown metric '{metric}'.")

    provided = [value is not None for value in (split_at, recent_games, patch)]
    if sum(provided) > 1:
        raise HTTPException(
            status_code=400,
            detail="Give at most one of split_at, recent_games or patch.",
        )

    def produce() -> dict[str, Any]:
        return drift_module.compare_windows(
            con,
            team_id,
            metric,
            split_at=split_at,
            recent_games=recent_games,
            patch=patch,
        )

    payload = warehouse.cached(
        ("compare", team_id, metric, split_at, recent_games, patch), produce
    )
    return {
        "provenance": warehouse.provenance(),
        "team": _team_label(con, team_id),
        "comparison": payload,
    }
