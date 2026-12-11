"""Series endpoints: a match's games, drafts, and Fearless lockout."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ...analytics.fearless import series_summary

router = APIRouter()


@router.get("/series")
def list_series(
    limit: int = Query(40, ge=1, le=300),
    team_id: str | None = Query(None),
) -> dict[str, Any]:
    from ..main import warehouse

    con = warehouse.connection
    if team_id:
        rows = con.execute(
            """
            SELECT s.series_id, s.tournament_name, s.started_at, s.game_count,
                   s.team_a_id, s.team_b_id
            FROM series s
            WHERE s.series_id IN (
                SELECT DISTINCT series_id FROM team_games WHERE team_id = ?
            )
            ORDER BY s.started_at DESC NULLS LAST
            LIMIT ?
            """,
            [team_id, limit],
        ).fetchall()
    else:
        rows = con.execute(
            """
            SELECT series_id, tournament_name, started_at, game_count, team_a_id, team_b_id
            FROM series
            ORDER BY started_at DESC NULLS LAST
            LIMIT ?
            """,
            [limit],
        ).fetchall()

    names = {
        row[0]: row[1]
        for row in con.execute("SELECT team_id, name FROM teams").fetchall()
    }
    return {
        "provenance": warehouse.provenance(),
        "series": [
            {
                "series_id": row[0],
                "tournament_name": row[1],
                "started_at": row[2].isoformat() if row[2] else None,
                "game_count": int(row[3]) if row[3] is not None else None,
                "team_a": {"team_id": row[4], "name": names.get(row[4], row[4])},
                "team_b": {"team_id": row[5], "name": names.get(row[5], row[5])},
            }
            for row in rows
        ],
    }


@router.get("/series/{series_id}")
def get_series(series_id: str) -> dict[str, Any]:
    from ..main import warehouse

    con = warehouse.connection

    def produce() -> dict[str, Any]:
        return series_summary(con, series_id)

    payload = warehouse.cached(("series", series_id), produce)
    if payload.get("status") == "not_found":
        raise HTTPException(status_code=404, detail=f"Unknown series '{series_id}'.")

    names = {
        row[0]: row[1]
        for row in con.execute("SELECT team_id, name FROM teams").fetchall()
    }
    return {"provenance": warehouse.provenance(), "team_names": names, **payload}
