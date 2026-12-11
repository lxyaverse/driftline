"""Streaming reader for GRID event files.

The GRID starter repository ships one zstandard-compressed JSON Lines file per
series, named ``events_{seriesId}_grid.jsonl.zst``. Each line is an *envelope*:

.. code-block:: json

    {
      "id": "...",
      "correlationId": "...",
      "occurredAt": "2026-03-14T18:22:41.511Z",
      "seriesId": "2771133",
      "sequenceNumber": 4211,
      "events": [ { ... }, { ... } ]
    }

Each event inside carries a ``type`` of the form ``actor-action-target``
(``team-picked-character``, ``player-killed-player``), an ``actor`` and
``target`` block, and either a full ``seriesState`` or a partial
``seriesStateDelta``. ``includesFullState`` says which. An action prefixed with
``!`` reverses an earlier event of the same shape, which happens when the
provider corrects itself mid-stream.

Three details drive the design of this module.

1. **The files are large.** Uncompressed, a single series can approach a
   gigabyte, so nothing is ever read into memory whole. Every entry point here
   is a generator that decompresses and parses one line at a time.
2. **State is cumulative and mostly partial.** A reader that looks only at
   ``seriesStateDelta`` sees fragments. :class:`SeriesStateTracker` keeps a
   running full state, replacing it on ``includesFullState`` and deep-merging
   deltas otherwise.
3. **Reversals must be honoured.** Consumers that count events have to be able
   to subtract. Reversal events are surfaced with ``reversal=True`` rather than
   silently dropped, so each extractor decides what undoing means for it.
"""

from __future__ import annotations

import io
import json
import logging
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger("driftline.ingest.envelope")

SERIES_FILE_RE = re.compile(r"^events_(?P<series_id>[^_]+)_grid\.jsonl(?:\.zst)?$")


# ---------------------------------------------------------------------------
# Decompression
# ---------------------------------------------------------------------------


def open_event_stream(path: Path) -> io.TextIOWrapper:
    """Open a ``.jsonl`` or ``.jsonl.zst`` event file as a line-oriented stream.

    Python 3.14 ships :mod:`compression.zstd` in the standard library; earlier
    versions need the ``zstandard`` package. Both are supported so the project
    runs on whichever interpreter the reviewer has.
    """
    if path.suffix != ".zst":
        return path.open("r", encoding="utf-8")

    try:  # Python >= 3.14
        from compression import zstd  # type: ignore[import-not-found]

        return io.TextIOWrapper(zstd.open(path, "rb"), encoding="utf-8")  # type: ignore[arg-type]
    except ImportError:
        pass

    try:
        import zstandard
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError(
            f"Cannot read {path.name}: install 'zstandard' or run on Python 3.14+."
        ) from exc

    handle = path.open("rb")
    reader = zstandard.ZstdDecompressor().stream_reader(handle)
    return io.TextIOWrapper(reader, encoding="utf-8")


# ---------------------------------------------------------------------------
# Event model
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class GridEvent:
    """One event, with its envelope context and the series state as of that moment."""

    series_id: str
    sequence_number: int
    occurred_at: datetime | None
    type: str
    actor: dict[str, Any]
    target: dict[str, Any]
    state: dict[str, Any]
    delta: dict[str, Any]
    includes_full_state: bool
    reversal: bool
    envelope_id: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    # -- type decomposition -------------------------------------------------

    @property
    def parts(self) -> tuple[str, str, str]:
        """Split ``actor-action-target`` into its three roles.

        The action is the second hyphen-delimited token; everything after it is
        the target, because target names such as ``fortifier-tower`` contain
        hyphens themselves. A leading ``!`` is stripped from the action and
        reported through :attr:`reversal` instead.
        """
        tokens = self.type.split("-")
        if len(tokens) == 0:
            return ("", "", "")
        if len(tokens) == 1:
            return (tokens[0], "", "")
        if len(tokens) == 2:
            return (tokens[0], tokens[1].lstrip("!"), "")
        return (tokens[0], tokens[1].lstrip("!"), "-".join(tokens[2:]))

    @property
    def actor_kind(self) -> str:
        return self.parts[0]

    @property
    def action(self) -> str:
        return self.parts[1]

    @property
    def target_kind(self) -> str:
        return self.parts[2]

    # -- convenience accessors ---------------------------------------------

    @property
    def actor_id(self) -> str | None:
        return _as_id(self.actor.get("id"))

    @property
    def target_id(self) -> str | None:
        return _as_id(self.target.get("id"))

    @property
    def actor_state(self) -> dict[str, Any]:
        value = self.actor.get("state")
        return value if isinstance(value, dict) else {}

    @property
    def target_state(self) -> dict[str, Any]:
        value = self.target.get("state")
        return value if isinstance(value, dict) else {}

    def game_index(self) -> int | None:
        """1-based position of the current game inside the series, if knowable.

        Tried in order: an explicit ``sequenceNumber`` on the live game in the
        merged state, then the count of games present. Returns ``None`` when
        neither is available rather than guessing 1, so that callers can tell
        "game one" apart from "unknown".
        """
        games = self.state.get("games")
        if not isinstance(games, list) or not games:
            return None
        for position, game in enumerate(games, start=1):
            if not isinstance(game, dict):
                continue
            if game.get("started") and not game.get("finished"):
                explicit = game.get("sequenceNumber")
                if isinstance(explicit, int) and explicit > 0:
                    return explicit
                return position
        explicit = games[-1].get("sequenceNumber") if isinstance(games[-1], dict) else None
        if isinstance(explicit, int) and explicit > 0:
            return explicit
        return len(games)


def _as_id(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


# ---------------------------------------------------------------------------
# State tracking
# ---------------------------------------------------------------------------


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Merge ``patch`` into a copy of ``base``.

    Nested objects merge key by key. Lists are the interesting case: GRID
    represents games, teams and players as arrays of objects carrying an
    ``id``, and a delta may describe only one of them. Elements are therefore
    matched on ``id`` when both sides have one, and fall back to positional
    merging when they do not. Scalars in the patch win.
    """
    out: dict[str, Any] = dict(base)
    for key, patch_value in patch.items():
        current = out.get(key)
        if isinstance(current, dict) and isinstance(patch_value, dict):
            out[key] = deep_merge(current, patch_value)
        elif isinstance(current, list) and isinstance(patch_value, list):
            out[key] = _merge_lists(current, patch_value)
        else:
            out[key] = patch_value
    return out


def _merge_lists(base: list[Any], patch: list[Any]) -> list[Any]:
    base_has_ids = all(isinstance(item, dict) and "id" in item for item in base) and bool(base)
    patch_has_ids = all(isinstance(item, dict) and "id" in item for item in patch) and bool(patch)

    if base_has_ids and patch_has_ids:
        merged: list[Any] = [dict(item) for item in base]
        index = {str(item["id"]): position for position, item in enumerate(merged)}
        for item in patch:
            key = str(item["id"])
            if key in index:
                merged[index[key]] = deep_merge(merged[index[key]], item)
            else:
                index[key] = len(merged)
                merged.append(dict(item))
        return merged

    if not patch:
        return list(base)

    # Positional merge, keeping any base entries the patch does not reach.
    merged = [dict(item) if isinstance(item, dict) else item for item in base]
    for position, item in enumerate(patch):
        if position < len(merged) and isinstance(merged[position], dict) and isinstance(item, dict):
            merged[position] = deep_merge(merged[position], item)
        elif position < len(merged):
            merged[position] = item
        else:
            merged.append(item)
    return merged


class SeriesStateTracker:
    """Maintains the running full series state across a stream of events."""

    __slots__ = ("_full_state_seen", "state")

    def __init__(self) -> None:
        self.state: dict[str, Any] = {}
        self._full_state_seen = False

    @property
    def saw_full_state(self) -> bool:
        return self._full_state_seen

    def apply(self, event_body: dict[str, Any]) -> dict[str, Any]:
        """Fold one event's state information in and return the merged state."""
        includes_full = bool(event_body.get("includesFullState"))
        series_state = event_body.get("seriesState")
        delta = event_body.get("seriesStateDelta")

        if includes_full and isinstance(series_state, dict):
            self.state = series_state
            self._full_state_seen = True
        elif isinstance(series_state, dict) and series_state:
            # Some feeds carry a populated seriesState without the flag. Treat
            # it as a patch rather than trusting it as a replacement.
            self.state = deep_merge(self.state, series_state)
        elif isinstance(delta, dict) and delta:
            self.state = deep_merge(self.state, delta)

        return self.state


# ---------------------------------------------------------------------------
# Iteration
# ---------------------------------------------------------------------------


def iter_envelopes(path: Path) -> Iterator[dict[str, Any]]:
    """Yield parsed envelopes from one event file, skipping unparseable lines.

    A malformed line is logged and skipped rather than aborting the file. The
    starter repository documents three files that contain two concatenated
    sessions, so a stream that restarts mid-file is expected, not exceptional.
    """
    malformed = 0
    with open_event_stream(path) as stream:
        for line_number, line in enumerate(stream, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                envelope = json.loads(line)
            except json.JSONDecodeError:
                malformed += 1
                if malformed <= 3:
                    LOGGER.warning("%s:%d is not valid JSON; skipping", path.name, line_number)
                continue
            if isinstance(envelope, dict):
                yield envelope
    if malformed:
        LOGGER.warning("%s: skipped %d malformed line(s)", path.name, malformed)


def iter_events(path: Path, series_id: str | None = None) -> Iterator[GridEvent]:
    """Yield every event in one series file, with cumulative state attached."""
    tracker = SeriesStateTracker()
    resolved_series = series_id or series_id_from_path(path)
    previous_sequence = -1

    for envelope in iter_envelopes(path):
        sequence = envelope.get("sequenceNumber")
        sequence = sequence if isinstance(sequence, int) else previous_sequence + 1

        # A sequence number that jumps backwards means a second session was
        # concatenated into this file. Restart state so the sessions do not
        # contaminate each other.
        if sequence < previous_sequence:
            LOGGER.info(
                "%s: sequence restarted (%d then %d); resetting series state",
                path.name,
                previous_sequence,
                sequence,
            )
            tracker = SeriesStateTracker()
        previous_sequence = sequence

        occurred_at = _parse_timestamp(envelope.get("occurredAt"))
        envelope_series = _as_id(envelope.get("seriesId")) or resolved_series
        envelope_id = _as_id(envelope.get("id"))
        events = envelope.get("events")
        if not isinstance(events, list):
            continue

        for body in events:
            if not isinstance(body, dict):
                continue
            state = tracker.apply(body)
            event_type = str(body.get("type") or "")
            actor = body.get("actor") if isinstance(body.get("actor"), dict) else {}
            target = body.get("target") if isinstance(body.get("target"), dict) else {}
            delta = body.get("seriesStateDelta")
            yield GridEvent(
                series_id=envelope_series or "unknown",
                sequence_number=sequence,
                occurred_at=occurred_at,
                type=event_type,
                actor=actor or {},
                target=target or {},
                state=state,
                delta=delta if isinstance(delta, dict) else {},
                includes_full_state=bool(body.get("includesFullState")),
                reversal="!" in event_type,
                envelope_id=envelope_id,
                raw=body,
            )


# ---------------------------------------------------------------------------
# File discovery
# ---------------------------------------------------------------------------


def series_id_from_path(path: Path) -> str | None:
    match = SERIES_FILE_RE.match(path.name)
    return match.group("series_id") if match else None


def discover_series_files(root: Path, title: str = "lol") -> list[tuple[str, Path]]:
    """Find ``(series_id, path)`` pairs under a GRID starter clone.

    ``root`` may be the clone itself (in which case ``root/<title>`` is
    searched) or a directory of event files directly, which is what the
    synthetic generator produces.
    """
    candidates = [root / title, root]
    seen: dict[str, Path] = {}
    for directory in candidates:
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if not path.is_file():
                continue
            series_id = series_id_from_path(path)
            if series_id and series_id not in seen:
                seen[series_id] = path
        if seen:
            break
    return sorted(seen.items())


def probe_schema(paths: Iterable[tuple[str, Path]], max_events: int = 60_000) -> dict[str, Any]:
    """Report what is actually in a set of event files.

    This exists because the starter documentation lists the LoL event types but
    does not guarantee which state fields are populated for a given tournament.
    Rather than assume, Driftline measures: the CLI exposes this as
    ``driftline probe`` so the first thing you do with a new dataset is find
    out what it supports. Extractors consult the result and degrade features
    they cannot support instead of inventing values.
    """
    type_counts: dict[str, int] = {}
    state_keys: set[str] = set()
    game_keys: set[str] = set()
    team_keys: set[str] = set()
    player_keys: set[str] = set()
    reversals = 0
    scanned = 0
    files_read = 0

    for series_id, path in paths:
        files_read += 1
        for event in iter_events(path, series_id):
            scanned += 1
            type_counts[event.type] = type_counts.get(event.type, 0) + 1
            if event.reversal:
                reversals += 1
            state_keys.update(k for k in event.state if isinstance(k, str))
            games = event.state.get("games")
            if isinstance(games, list):
                for game in games[:2]:
                    if isinstance(game, dict):
                        game_keys.update(k for k in game if isinstance(k, str))
                        teams = game.get("teams")
                        if isinstance(teams, list):
                            for team in teams[:2]:
                                if isinstance(team, dict):
                                    team_keys.update(k for k in team if isinstance(k, str))
                                    players = team.get("players")
                                    if (
                                        isinstance(players, list)
                                        and players
                                        and isinstance(players[0], dict)
                                    ):
                                        player_keys.update(
                                            k for k in players[0] if isinstance(k, str)
                                        )
            if scanned >= max_events:
                break
        if scanned >= max_events:
            break

    return {
        "files_read": files_read,
        "events_scanned": scanned,
        "reversal_events": reversals,
        "event_types": dict(sorted(type_counts.items(), key=lambda kv: -kv[1])),
        "series_state_keys": sorted(state_keys),
        "game_keys": sorted(game_keys),
        "team_keys": sorted(team_keys),
        "player_keys": sorted(player_keys),
        "has_player_positions": "position" in player_keys,
    }
