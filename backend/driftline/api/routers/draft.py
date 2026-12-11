"""Draft board endpoint: ranked actions for whoever is on the clock."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from ...analytics.draft_model import DRAFT_ORDER, DraftState, load_model, recommend
from ...analytics.fearless import remaining_pool
from ...config import get_settings

router = APIRouter()

MAX_PICKS = 5
MAX_BANS = 5


class DraftRequest(BaseModel):
    """A live draft, as the board sends it."""

    blue_team_id: str = Field(..., min_length=1)
    red_team_id: str = Field(..., min_length=1)
    game_number: int = Field(1, ge=1, le=7)
    blue_picks: list[str] = Field(default_factory=list)
    red_picks: list[str] = Field(default_factory=list)
    blue_bans: list[str] = Field(default_factory=list)
    red_bans: list[str] = Field(default_factory=list)
    fearless_used: list[str] = Field(
        default_factory=list,
        description="Champions used earlier in this series. Unavailable under Fearless.",
    )
    side: str | None = Field(None, description="Override whose turn it is: blue or red.")
    action: str | None = Field(None, description="Override the action: pick or ban.")
    rollouts: int = Field(120, ge=20, le=600)
    candidates: int = Field(14, ge=3, le=40)

    @field_validator("blue_picks", "red_picks")
    @classmethod
    def _limit_picks(cls, value: list[str]) -> list[str]:
        if len(value) > MAX_PICKS:
            raise ValueError(f"a team cannot have more than {MAX_PICKS} picks")
        return value

    @field_validator("blue_bans", "red_bans")
    @classmethod
    def _limit_bans(cls, value: list[str]) -> list[str]:
        if len(value) > MAX_BANS:
            raise ValueError(f"a team cannot have more than {MAX_BANS} bans")
        return value

    @field_validator("side")
    @classmethod
    def _check_side(cls, value: str | None) -> str | None:
        if value is not None and value not in {"blue", "red"}:
            raise ValueError("side must be 'blue' or 'red'")
        return value

    @field_validator("action")
    @classmethod
    def _check_action(cls, value: str | None) -> str | None:
        if value is not None and value not in {"pick", "ban"}:
            raise ValueError("action must be 'pick' or 'ban'")
        return value


@router.get("/draft/order")
def draft_order() -> dict[str, Any]:
    """The standard tournament pick and ban sequence the board follows."""
    return {
        "order": [
            {"step": index + 1, "phase": phase, "side": side, "action": action}
            for index, (phase, side, action) in enumerate(DRAFT_ORDER)
        ]
    }


@router.post("/draft/recommend")
def draft_recommend(request: DraftRequest) -> dict[str, Any]:
    """Rank the available actions, with the evidence behind each one.

    Every option carries four numbers rather than one: the change in win
    probability, how often the opponent plays that champion, how often the
    acting team does, and what the pick would cost their Fearless pool for the
    rest of the series. The win-probability model is the weakest of the four on
    this dataset and is presented as one input among several, not as a verdict.
    """
    from ..main import warehouse

    con = warehouse.connection
    settings = get_settings()

    for team_id in (request.blue_team_id, request.red_team_id):
        if not con.execute(
            "SELECT 1 FROM team_games WHERE team_id = ? LIMIT 1", [team_id]
        ).fetchone():
            raise HTTPException(status_code=404, detail=f"Unknown team '{team_id}'.")
    if request.blue_team_id == request.red_team_id:
        raise HTTPException(status_code=400, detail="A team cannot draft against itself.")

    duplicates = _duplicates(request)
    if duplicates:
        raise HTTPException(
            status_code=400,
            detail=f"Champion(s) entered more than once: {', '.join(sorted(duplicates))}.",
        )

    try:
        model = load_model(settings)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    state = DraftState(
        blue_team_id=request.blue_team_id,
        red_team_id=request.red_team_id,
        game_number=request.game_number,
        blue_picks=request.blue_picks,
        red_picks=request.red_picks,
        blue_bans=request.blue_bans,
        red_bans=request.red_bans,
        fearless_used=request.fearless_used,
    )

    payload = recommend(
        con,
        model,
        state,
        side=request.side,
        action=request.action,
        candidates=request.candidates,
        rollouts=request.rollouts,
    )

    used = state.unavailable
    payload["remaining"] = {
        "blue": remaining_pool(con, request.blue_team_id, used),
        "red": remaining_pool(con, request.red_team_id, used),
    }
    payload["state"] = {
        "blue_picks": request.blue_picks,
        "red_picks": request.red_picks,
        "blue_bans": request.blue_bans,
        "red_bans": request.red_bans,
        "fearless_used": request.fearless_used,
        "actions_taken": state.action_count,
    }
    payload["caveat"] = (
        "Win-probability deltas come from a composition-level model. Read them next to "
        "the pick rates and the Fearless cost, not instead of them."
    )
    return {"provenance": warehouse.provenance(), **payload}


def _duplicates(request: DraftRequest) -> set[str]:
    seen: set[str] = set()
    repeated: set[str] = set()
    for group in (
        request.blue_picks,
        request.red_picks,
        request.blue_bans,
        request.red_bans,
        request.fearless_used,
    ):
        for character_id in group:
            if character_id in seen:
                repeated.add(character_id)
            seen.add(character_id)
    return repeated
