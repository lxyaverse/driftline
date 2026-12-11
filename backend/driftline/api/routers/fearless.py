"""Fearless endpoints: pool depletion and the within-series arc."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ...analytics.fearless import pool_depletion, remaining_pool, series_arc
from ...config import get_settings

router = APIRouter()


@router.get("/teams/{team_id}/fearless")
def team_fearless(team_id: str) -> dict[str, Any]:
    """How a team's pool thins across a series, and what it does about it."""
    from ..main import warehouse

    con = warehouse.connection
    settings = get_settings()
    if not con.execute(
        "SELECT 1 FROM team_games WHERE team_id = ? LIMIT 1", [team_id]
    ).fetchone():
        raise HTTPException(status_code=404, detail=f"Unknown team '{team_id}'.")

    def produce() -> dict[str, Any]:
        depletion = pool_depletion(con, team_id)
        arc = series_arc(con, team_id, settings)
        thin = [role.role for role in depletion if (role.thin_from_game or 9) <= 3]
        return {
            "team_id": team_id,
            "depletion": [role.as_dict() for role in depletion],
            "arc": [entry.as_dict() for entry in arc],
            "thin_roles_by_game_three": thin,
            "summary": _summary(depletion, arc, thin),
        }

    payload = warehouse.cached(("fearless", team_id), produce)
    return {"provenance": warehouse.provenance(), **payload}


def _summary(depletion: list[Any], arc: list[Any], thin: list[str]) -> str:
    if not depletion:
        return "No champion role metadata in this dataset, so pool depletion cannot be modelled."
    weakest = min(depletion, key=lambda role: role.remaining_by_game[2] if len(role.remaining_by_game) > 2 else 1.0)
    remaining = weakest.remaining_by_game[2] if len(weakest.remaining_by_game) > 2 else 1.0
    pieces = [
        (
            f"By game three their {weakest.role} pool is down to "
            f"{remaining * 100:.0f}% of its usual pick value."
        )
    ]
    if thin:
        pieces.append(f"Thin roles by game three: {', '.join(thin)}.")
    significant = [
        entry
        for entry in arc
        if entry.p_value is not None and entry.p_value < 0.05 and entry.delta is not None
    ]
    if significant:
        pieces.append(significant[0].note)
    else:
        pieces.append("No tendency changes significantly from game three onward.")
    return " ".join(pieces)


@router.get("/teams/{team_id}/remaining")
def team_remaining(
    team_id: str,
    used: str = Query("", description="Comma-separated champion ids already used in the series."),
) -> dict[str, Any]:
    """Live Fearless view: what this team has left per role."""
    from ..main import warehouse

    con = warehouse.connection
    if not con.execute(
        "SELECT 1 FROM team_games WHERE team_id = ? LIMIT 1", [team_id]
    ).fetchone():
        raise HTTPException(status_code=404, detail=f"Unknown team '{team_id}'.")
    tokens = {token.strip() for token in used.split(",") if token.strip()}
    payload = remaining_pool(con, team_id, tokens)
    return {"provenance": warehouse.provenance(), **payload}
