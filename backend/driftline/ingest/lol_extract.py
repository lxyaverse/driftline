"""Turn a GRID League of Legends event stream into flat analytic tables.

The extractor makes one pass per series file and emits five row types:
``series``, ``games``, ``draft_actions``, ``objectives`` and ``kills``. Those
five are enough to answer every question Driftline asks, and all of them come
from event types the starter repository documents for LoL:
``team-picked-character``, ``team-banned-character``, the objective kills
(drake, baron, herald, grub, tower, fortifier, base) and ``player-killed-player``.

Two things are deliberately explicit rather than assumed.

**Clock.** The in-game clock is read from the merged series state when it is
there, and otherwise reconstructed from wall-clock event timestamps relative to
the first event of that game. Every objective and kill row records which of the
two produced its timestamp in ``clock_source``, so a downstream consumer can
tell a measured objective time from an inferred one, and the API reports the
mix.

**Sides.** Blue and red are read from team state when the feed provides a side,
and otherwise fall back to array order, which is the convention in the state
payload. The fallback is recorded per game in ``side_source``.

Nothing here invents a field. When a value is absent it stays null and the
features that need it are withheld further up the stack.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .envelope import GridEvent, iter_events

LOGGER = logging.getLogger("driftline.ingest.lol")

#: Objective targets Driftline recognises, mapped to a canonical name.
OBJECTIVE_TARGETS: dict[str, str] = {
    "drake": "drake",
    "dragon": "drake",
    "baron": "baron",
    "herald": "herald",
    "riftherald": "herald",
    "grub": "grub",
    "voidgrub": "grub",
    "tower": "tower",
    "turret": "tower",
    "fortifier": "tower",
    "fortifier-tower": "tower",
    "inhibitor": "inhibitor",
    "base": "base",
    "nexus": "base",
    "atakhan": "atakhan",
}

DESTRUCTION_ACTIONS = {"killed", "destroyed", "captured", "took", "secured"}


# ---------------------------------------------------------------------------
# Row containers
# ---------------------------------------------------------------------------


@dataclass
class ExtractedSeries:
    """Everything one series file yields."""

    series_id: str
    tournament_id: str | None = None
    tournament_name: str | None = None
    started_at: datetime | None = None
    games: list[dict[str, Any]] = field(default_factory=list)
    draft_actions: list[dict[str, Any]] = field(default_factory=list)
    objectives: list[dict[str, Any]] = field(default_factory=list)
    kills: list[dict[str, Any]] = field(default_factory=list)
    event_count: int = 0
    reversal_count: int = 0
    dropped_reversals: int = 0
    valid: bool = True
    note: str | None = None

    @property
    def game_count(self) -> int:
        return len(self.games)

    def as_series_row(self) -> dict[str, Any]:
        teams: list[str] = []
        for game in self.games:
            for key in ("blue_team_id", "red_team_id"):
                value = game.get(key)
                if value and value not in teams:
                    teams.append(value)
        return {
            "series_id": self.series_id,
            "tournament_id": self.tournament_id,
            "tournament_name": self.tournament_name,
            "started_at": self.started_at,
            "game_count": self.game_count,
            "team_a_id": teams[0] if teams else None,
            "team_b_id": teams[1] if len(teams) > 1 else None,
            "event_count": self.event_count,
            "reversal_count": self.reversal_count,
            "valid": self.valid,
            "note": self.note,
        }


# ---------------------------------------------------------------------------
# Per-game working state
# ---------------------------------------------------------------------------


class _GameBuilder:
    """Accumulates one game's rows and resolves its identity lazily."""

    __slots__ = (
        "clock_inferred",
        "clock_measured",
        "draft_order",
        "duration_s",
        "first_event_at",
        "game_number",
        "last_event_at",
        "patch",
        "series_id",
        "side_source",
        "sides",
        "team_ids",
        "winner_team_id",
    )

    def __init__(self, series_id: str, game_number: int) -> None:
        self.series_id = series_id
        self.game_number = game_number
        self.first_event_at: datetime | None = None
        self.last_event_at: datetime | None = None
        self.team_ids: list[str] = []
        self.sides: dict[str, str] = {}
        self.side_source = "unknown"
        self.winner_team_id: str | None = None
        self.duration_s: float | None = None
        self.draft_order = 0
        self.clock_measured = 0
        self.clock_inferred = 0
        self.patch: str | None = None

    def note_team(self, team_id: str | None) -> None:
        if team_id and team_id not in self.team_ids:
            self.team_ids.append(team_id)

    def side_of(self, team_id: str | None) -> str | None:
        if not team_id:
            return None
        if team_id in self.sides:
            return self.sides[team_id]
        if team_id in self.team_ids:
            # Array order fallback: first team seen in state is blue side.
            return "blue" if self.team_ids.index(team_id) == 0 else "red"
        return None

    def as_row(self) -> dict[str, Any]:
        blue = next((t for t in self.team_ids if self.side_of(t) == "blue"), None)
        red = next((t for t in self.team_ids if self.side_of(t) == "red"), None)
        if blue is None and self.team_ids:
            blue = self.team_ids[0]
        if red is None and len(self.team_ids) > 1:
            red = next((t for t in self.team_ids if t != blue), None)
        duration = self.duration_s
        if duration is None and self.first_event_at and self.last_event_at:
            duration = max(0.0, (self.last_event_at - self.first_event_at).total_seconds())
        return {
            "series_id": self.series_id,
            "game_number": self.game_number,
            "game_key": f"{self.series_id}:{self.game_number}",
            "started_at": self.first_event_at,
            "ended_at": self.last_event_at,
            "duration_s": duration,
            "blue_team_id": blue,
            "red_team_id": red,
            "winner_team_id": self.winner_team_id,
            "side_source": self.side_source,
            "patch": self.patch,
            "clock_measured_events": self.clock_measured,
            "clock_inferred_events": self.clock_inferred,
        }


# ---------------------------------------------------------------------------
# State readers
# ---------------------------------------------------------------------------


def _live_game(state: dict[str, Any]) -> dict[str, Any] | None:
    games = state.get("games")
    if not isinstance(games, list) or not games:
        return None
    for game in games:
        if isinstance(game, dict) and game.get("started") and not game.get("finished"):
            return game
    last = games[-1]
    return last if isinstance(last, dict) else None


def _clock_from_state(state: dict[str, Any]) -> float | None:
    game = _live_game(state)
    if not isinstance(game, dict):
        return None
    clock = game.get("clock")
    if isinstance(clock, dict):
        for key, scale in (("currentSeconds", 1.0), ("seconds", 1.0), ("milliseconds", 0.001)):
            value = clock.get(key)
            if isinstance(value, (int, float)) and value >= 0:
                return float(value) * scale
    for key, scale in (("clockSeconds", 1.0), ("elapsedSeconds", 1.0), ("durationMs", 0.001)):
        value = game.get(key)
        if isinstance(value, (int, float)) and value >= 0:
            return float(value) * scale
    return None


def _read_sides(state: dict[str, Any], builder: _GameBuilder) -> None:
    game = _live_game(state)
    if not isinstance(game, dict):
        return
    teams = game.get("teams")
    if not isinstance(teams, list):
        return
    for position, team in enumerate(teams):
        if not isinstance(team, dict):
            continue
        team_id = team.get("id")
        if team_id is None:
            continue
        team_id = str(team_id)
        builder.note_team(team_id)

        side = team.get("side") or team.get("gameSide")
        if isinstance(side, str) and side.lower() in {"blue", "red"}:
            builder.sides[team_id] = side.lower()
            builder.side_source = "state"
        elif builder.side_source != "state":
            builder.sides[team_id] = "blue" if position == 0 else "red"
            builder.side_source = "array_order"

        if team.get("won") is True:
            builder.winner_team_id = team_id

    winner = game.get("winner")
    if isinstance(winner, dict) and winner.get("id") is not None:
        builder.winner_team_id = str(winner["id"])
    elif isinstance(winner, (str, int)):
        builder.winner_team_id = str(winner)

    for key in ("patch", "gameVersion", "version"):
        value = game.get(key)
        if isinstance(value, str) and value:
            builder.patch = value
            break

    duration = game.get("duration") or game.get("durationSeconds")
    if isinstance(duration, (int, float)) and duration > 0:
        builder.duration_s = float(duration)


def _tournament_of(state: dict[str, Any]) -> tuple[str | None, str | None]:
    for key in ("tournament", "event", "competition"):
        node = state.get(key)
        if isinstance(node, dict):
            ident = node.get("id")
            name = node.get("name") or node.get("nameShortened")
            return (str(ident) if ident is not None else None, str(name) if name else None)
    ident = state.get("tournamentId")
    return (str(ident) if ident is not None else None, None)


def _character_of(event: GridEvent) -> tuple[str | None, str | None]:
    """Resolve the drafted champion from the target block."""
    target = event.target
    ident = target.get("id")
    name = target.get("name")
    if name is None:
        state = event.target_state
        name = state.get("name") or state.get("character")
    if ident is None:
        state = event.target_state
        ident = state.get("id") or state.get("characterId")
    return (
        str(ident) if ident is not None else None,
        str(name) if isinstance(name, str) and name else None,
    )


def _draft_phase(order_index: int, action: str) -> str:
    """Name the tournament draft phase for a zero-based action index."""
    if action == "ban":
        return "ban_phase_1" if order_index < 6 else "ban_phase_2"
    return "pick_phase_1" if order_index < 6 else "pick_phase_2"


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


def extract_series(path: Path, series_id: str | None = None) -> ExtractedSeries:
    """Extract one series file into flat rows."""
    result = ExtractedSeries(series_id=series_id or path.stem)
    builders: dict[int, _GameBuilder] = {}
    ban_counts: dict[int, int] = {}
    pick_counts: dict[int, int] = {}
    # Reversals are applied by removing the most recent matching row.
    draft_index: dict[tuple[int, str, str | None], list[int]] = {}

    for event in iter_events(path, result.series_id):
        result.event_count += 1
        if event.reversal:
            result.reversal_count += 1

        if result.started_at is None and event.occurred_at is not None:
            result.started_at = event.occurred_at
        if result.tournament_id is None:
            result.tournament_id, result.tournament_name = _tournament_of(event.state)

        game_number = event.game_index() or 1
        builder = builders.get(game_number)
        if builder is None:
            builder = _GameBuilder(result.series_id, game_number)
            builders[game_number] = builder
            ban_counts[game_number] = 0
            pick_counts[game_number] = 0

        if event.occurred_at is not None:
            if builder.first_event_at is None:
                builder.first_event_at = event.occurred_at
            builder.last_event_at = event.occurred_at

        _read_sides(event.state, builder)

        actor_kind, action, target_kind = event.parts
        target_kind_lower = target_kind.lower()

        # -- draft ---------------------------------------------------------
        if actor_kind == "team" and action in {"picked", "banned"} and target_kind_lower == "character":
            kind = "pick" if action == "picked" else "ban"
            team_id = event.actor_id
            builder.note_team(team_id)
            character_id, character_name = _character_of(event)
            key = (game_number, kind, character_id)

            if event.reversal:
                positions = draft_index.get(key)
                if positions:
                    position = positions.pop()
                    result.draft_actions[position]["reversed"] = True
                else:
                    result.dropped_reversals += 1
                continue

            counter = ban_counts if kind == "ban" else pick_counts
            order_index = counter[game_number]
            counter[game_number] = order_index + 1

            draft_index.setdefault(key, []).append(len(result.draft_actions))
            result.draft_actions.append(
                {
                    "series_id": result.series_id,
                    "game_number": game_number,
                    "game_key": f"{result.series_id}:{game_number}",
                    "team_id": team_id,
                    "side": builder.side_of(team_id),
                    "action": kind,
                    "order_index": order_index,
                    "phase": _draft_phase(order_index, kind),
                    "character_id": character_id,
                    "character_name": character_name,
                    "occurred_at": event.occurred_at,
                    "reversed": False,
                }
            )
            continue

        if action not in DESTRUCTION_ACTIONS:
            continue

        clock = _clock_from_state(event.state)
        if clock is None:
            if builder.first_event_at and event.occurred_at:
                clock = max(0.0, (event.occurred_at - builder.first_event_at).total_seconds())
                clock_source = "inferred_wallclock"
                builder.clock_inferred += 1
            else:
                clock_source = "unavailable"
        else:
            clock_source = "state_clock"
            builder.clock_measured += 1

        # -- objectives ----------------------------------------------------
        objective = OBJECTIVE_TARGETS.get(target_kind_lower)
        if objective is not None:
            team_id = event.actor_id if actor_kind == "team" else _team_of_actor(event)
            builder.note_team(team_id)
            if event.reversal:
                _undo_last(result.objectives, game_number, objective, team_id)
                continue
            result.objectives.append(
                {
                    "series_id": result.series_id,
                    "game_number": game_number,
                    "game_key": f"{result.series_id}:{game_number}",
                    "team_id": team_id,
                    "objective": objective,
                    "subtype": _objective_subtype(event),
                    "clock_s": clock,
                    "clock_source": clock_source,
                    "occurred_at": event.occurred_at,
                    "reversed": False,
                }
            )
            continue

        # -- kills ---------------------------------------------------------
        if target_kind_lower == "player" and action == "killed":
            killer_team = event.actor_id if actor_kind == "team" else _team_of_actor(event)
            victim_team = _team_of_target(event)
            builder.note_team(killer_team)
            builder.note_team(victim_team)
            if event.reversal:
                _undo_last(result.kills, game_number, "kill", killer_team)
                continue
            result.kills.append(
                {
                    "series_id": result.series_id,
                    "game_number": game_number,
                    "game_key": f"{result.series_id}:{game_number}",
                    "team_id": killer_team,
                    "victim_team_id": victim_team,
                    "clock_s": clock,
                    "clock_source": clock_source,
                    "occurred_at": event.occurred_at,
                    "reversed": False,
                }
            )

    result.games = [builders[number].as_row() for number in sorted(builders)]
    result.draft_actions = [row for row in result.draft_actions if not row["reversed"]]
    result.objectives = [row for row in result.objectives if not row["reversed"]]
    result.kills = [row for row in result.kills if not row["reversed"]]

    if not result.games:
        result.valid = False
        result.note = "no games reconstructed from event stream"
    elif all(game["winner_team_id"] is None for game in result.games):
        result.note = "no game winner present in series state"

    return result


def _objective_subtype(event: GridEvent) -> str | None:
    state = event.target_state
    for key in ("type", "subType", "kind", "name", "lane", "position"):
        value = state.get(key) or event.target.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _team_of_actor(event: GridEvent) -> str | None:
    for key in ("teamId", "team"):
        value = event.actor.get(key) or event.actor_state.get(key)
        if isinstance(value, dict) and value.get("id") is not None:
            return str(value["id"])
        if isinstance(value, (str, int)):
            return str(value)
    return None


def _team_of_target(event: GridEvent) -> str | None:
    for key in ("teamId", "team"):
        value = event.target.get(key) or event.target_state.get(key)
        if isinstance(value, dict) and value.get("id") is not None:
            return str(value["id"])
        if isinstance(value, (str, int)):
            return str(value)
    return None


def _undo_last(
    rows: list[dict[str, Any]], game_number: int, marker: str, team_id: str | None
) -> None:
    for row in reversed(rows):
        if row["game_number"] != game_number or row["reversed"]:
            continue
        if marker != "kill" and row.get("objective") != marker:
            continue
        if team_id is not None and row.get("team_id") != team_id:
            continue
        row["reversed"] = True
        return


def extract_many(
    series_files: list[tuple[str, Path]], limit: int | None = None
) -> Iterator[ExtractedSeries]:
    """Extract a list of ``(series_id, path)`` pairs, logging progress."""
    selected = series_files[:limit] if limit else series_files
    total = len(selected)
    for position, (series_id, path) in enumerate(selected, start=1):
        try:
            result = extract_series(path, series_id)
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop a run
            LOGGER.error("series %s failed to extract: %s", series_id, exc)
            continue
        if position % 25 == 0 or position == total:
            LOGGER.info("extracted %d/%d series", position, total)
        yield result
