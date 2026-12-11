"""Reliability endpoints: the walk-forward backtest behind every claim."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ...analytics.persistence import metric_reliability, team_reliability
from ...config import get_settings

router = APIRouter()


@router.get("/reliability/metrics")
def league_metric_reliability() -> dict[str, Any]:
    """Which tendencies actually persist in this league, averaged over teams.

    An analyst's week is finite. A metric with negative mean skill is one the
    whole league is noisy on, and no amount of VOD review will make last
    month's rate predict next week's game.
    """
    from ..main import warehouse

    con = warehouse.connection
    settings = get_settings()

    def produce() -> list[dict[str, Any]]:
        return metric_reliability(con, settings)

    rows = warehouse.cached(("metric_reliability",), produce)
    return {
        "provenance": warehouse.provenance(),
        "metrics": rows,
        "method": {
            "design": "walk-forward, non-overlapping forward windows",
            "train_window_games": 18,
            "horizon_games": settings.persistence_horizon,
            "baseline": "league-wide rate from games played before each test window",
            "headline": "skill score against that baseline (one minus the error ratio)",
            "reading": (
                "Positive skill means a team's own history beats the league average out of "
                "sample. Zero means the tendency carries no information a coach did not "
                "already have. Negative means acting on it was worse than ignoring it."
            ),
        },
    }


@router.get("/teams/{team_id}/reliability")
def team_metric_reliability(
    team_id: str,
    include_folds: bool = Query(False, description="Return every backtest fold."),
) -> dict[str, Any]:
    from ..main import warehouse

    con = warehouse.connection
    settings = get_settings()
    if not con.execute(
        "SELECT 1 FROM team_games WHERE team_id = ? LIMIT 1", [team_id]
    ).fetchone():
        raise HTTPException(status_code=404, detail=f"Unknown team '{team_id}'.")

    def produce() -> list[dict[str, Any]]:
        return [
            result.as_dict(include_folds=include_folds)
            for result in team_reliability(con, team_id, settings)
        ]

    rows = warehouse.cached(("team_reliability", team_id, include_folds), produce)
    return {"provenance": warehouse.provenance(), "team_id": team_id, "metrics": rows}
