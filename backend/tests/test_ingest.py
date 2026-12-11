"""Tests for the GRID envelope reader and the LoL extractor.

The extractor is the part of the system that would fail silently against a real
dataset, so these tests pin the behaviours that the documented GRID format
requires: partial state has to accumulate, reversals have to subtract, a
concatenated second session must not contaminate the first, and malformed lines
must be skipped rather than aborting a file.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from driftline.ingest.envelope import (
    GridEvent,
    SeriesStateTracker,
    deep_merge,
    discover_series_files,
    iter_events,
    probe_schema,
    series_id_from_path,
)
from driftline.ingest.lol_extract import extract_series

# ---------------------------------------------------------------------------
# Event type decomposition
# ---------------------------------------------------------------------------


def _event(event_type: str) -> GridEvent:
    return GridEvent(
        series_id="s",
        sequence_number=1,
        occurred_at=None,
        type=event_type,
        actor={},
        target={},
        state={},
        delta={},
        includes_full_state=False,
        reversal="!" in event_type,
    )


def test_three_part_type_splits_into_actor_action_target():
    assert _event("team-picked-character").parts == ("team", "picked", "character")


def test_hyphenated_target_is_kept_whole():
    """``fortifier-tower`` must not be truncated to ``fortifier``."""
    assert _event("team-destroyed-fortifier-tower").parts == (
        "team",
        "destroyed",
        "fortifier-tower",
    )


def test_reversal_marker_is_stripped_from_the_action():
    event = _event("team-!picked-character")
    assert event.reversal is True
    assert event.action == "picked"


def test_short_and_empty_types_do_not_raise():
    assert _event("").parts == ("", "", "")
    assert _event("team").parts == ("team", "", "")
    assert _event("team-picked").parts == ("team", "picked", "")


# ---------------------------------------------------------------------------
# State merging
# ---------------------------------------------------------------------------


def test_deep_merge_overlays_nested_objects():
    base = {"a": 1, "nested": {"x": 1, "y": 2}}
    patch = {"nested": {"y": 3, "z": 4}}
    assert deep_merge(base, patch) == {"a": 1, "nested": {"x": 1, "y": 3, "z": 4}}


def test_deep_merge_matches_list_entries_by_id():
    """GRID sends games, teams and players as id-bearing arrays."""
    base = {"games": [{"id": "g1", "started": True}, {"id": "g2", "started": False}]}
    patch = {"games": [{"id": "g2", "started": True, "won": "red"}]}
    merged = deep_merge(base, patch)
    games = {game["id"]: game for game in merged["games"]}
    assert games["g1"]["started"] is True
    assert games["g2"] == {"id": "g2", "started": True, "won": "red"}


def test_deep_merge_appends_unseen_ids():
    base = {"games": [{"id": "g1"}]}
    merged = deep_merge(base, {"games": [{"id": "g2"}]})
    assert [game["id"] for game in merged["games"]] == ["g1", "g2"]


def test_deep_merge_falls_back_to_position_without_ids():
    base = {"scores": [{"value": 1}, {"value": 2}]}
    merged = deep_merge(base, {"scores": [{"value": 9}]})
    assert merged["scores"] == [{"value": 9}, {"value": 2}]


def test_state_tracker_accumulates_partial_deltas():
    tracker = SeriesStateTracker()
    tracker.apply({"includesFullState": True, "seriesState": {"id": "s", "games": []}})
    tracker.apply({"seriesStateDelta": {"games": [{"id": "g1", "started": True}]}})
    tracker.apply({"seriesStateDelta": {"games": [{"id": "g1", "finished": True}]}})
    assert tracker.state["games"][0] == {"id": "g1", "started": True, "finished": True}


def test_full_state_replaces_rather_than_merges():
    tracker = SeriesStateTracker()
    tracker.apply({"includesFullState": True, "seriesState": {"a": 1, "b": 2}})
    tracker.apply({"includesFullState": True, "seriesState": {"a": 9}})
    assert tracker.state == {"a": 9}


# ---------------------------------------------------------------------------
# File reading
# ---------------------------------------------------------------------------


def _write_jsonl(path: Path, envelopes: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(envelope) for envelope in envelopes) + "\n")


def test_series_id_is_parsed_from_the_documented_filename():
    assert series_id_from_path(Path("events_2771133_grid.jsonl.zst")) == "2771133"
    assert series_id_from_path(Path("events_2771133_grid.jsonl")) == "2771133"
    assert series_id_from_path(Path("something_else.json")) is None


def test_malformed_lines_are_skipped_not_fatal(tmp_path: Path):
    path = tmp_path / "events_1_grid.jsonl"
    path.write_text(
        json.dumps(
            {
                "seriesId": "1",
                "sequenceNumber": 1,
                "events": [{"type": "team-picked-character", "seriesStateDelta": {}}],
            }
        )
        + "\n{ this is not json\n"
        + json.dumps(
            {
                "seriesId": "1",
                "sequenceNumber": 2,
                "events": [{"type": "team-banned-character", "seriesStateDelta": {}}],
            }
        )
        + "\n"
    )
    events = list(iter_events(path, "1"))
    assert [event.type for event in events] == [
        "team-picked-character",
        "team-banned-character",
    ]


def test_sequence_restart_resets_state(tmp_path: Path):
    """Three starter files hold two concatenated sessions."""
    path = tmp_path / "events_2_grid.jsonl"
    _write_jsonl(
        path,
        [
            {
                "seriesId": "2",
                "sequenceNumber": 10,
                "events": [
                    {
                        "type": "series-started-series",
                        "includesFullState": True,
                        "seriesState": {"games": [{"id": "g1", "started": True}]},
                    }
                ],
            },
            {
                "seriesId": "2",
                "sequenceNumber": 1,
                "events": [{"type": "team-picked-character", "seriesStateDelta": {}}],
            },
        ],
    )
    events = list(iter_events(path, "2"))
    assert events[-1].state == {}, "state should reset when the sequence restarts"


def test_discover_series_files_finds_a_flat_directory(tmp_path: Path):
    _write_jsonl(tmp_path / "events_7_grid.jsonl", [{"seriesId": "7", "events": []}])
    found = discover_series_files(tmp_path)
    assert [series_id for series_id, _ in found] == ["7"]


def test_probe_reports_event_types_and_reversals(tmp_path: Path):
    path = tmp_path / "events_8_grid.jsonl"
    _write_jsonl(
        path,
        [
            {
                "seriesId": "8",
                "sequenceNumber": 1,
                "events": [
                    {"type": "team-picked-character", "seriesStateDelta": {}},
                    {"type": "team-!picked-character", "seriesStateDelta": {}},
                ],
            }
        ],
    )
    report = probe_schema([("8", path)])
    assert report["event_types"]["team-picked-character"] == 1
    assert report["reversal_events"] == 1


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


def _draft_envelope(sequence: int, event_type: str, team: str, character: str) -> dict:
    return {
        "seriesId": "99",
        "sequenceNumber": sequence,
        "occurredAt": f"2026-03-01T12:{sequence:02d}:00Z",
        "events": [
            {
                "type": event_type,
                "actor": {"type": "team", "id": team},
                "target": {"type": "character", "id": character, "name": character},
                "seriesStateDelta": {},
            }
        ],
    }


def test_reversed_pick_is_removed_from_the_output(tmp_path: Path):
    path = tmp_path / "events_99_grid.jsonl"
    _write_jsonl(
        path,
        [
            {
                "seriesId": "99",
                "sequenceNumber": 1,
                "occurredAt": "2026-03-01T12:00:00Z",
                "events": [
                    {
                        "type": "series-started-series",
                        "includesFullState": True,
                        "seriesState": {
                            "games": [
                                {
                                    "id": "g1",
                                    "sequenceNumber": 1,
                                    "started": True,
                                    "finished": False,
                                    "teams": [{"id": "A", "side": "blue"}, {"id": "B", "side": "red"}],
                                }
                            ]
                        },
                    }
                ],
            },
            _draft_envelope(2, "team-picked-character", "A", "c1"),
            _draft_envelope(3, "team-picked-character", "A", "c2"),
            _draft_envelope(4, "team-!picked-character", "A", "c2"),
        ],
    )
    result = extract_series(path, "99")
    picked = [row["character_id"] for row in result.draft_actions]
    assert picked == ["c1"], "the reversed pick must not survive extraction"
    assert result.reversal_count == 1


def test_sides_are_read_from_state(tmp_path: Path):
    path = tmp_path / "events_100_grid.jsonl"
    _write_jsonl(
        path,
        [
            {
                "seriesId": "100",
                "sequenceNumber": 1,
                "occurredAt": "2026-03-01T12:00:00Z",
                "events": [
                    {
                        "type": "series-started-series",
                        "includesFullState": True,
                        "seriesState": {
                            "games": [
                                {
                                    "id": "g1",
                                    "sequenceNumber": 1,
                                    "started": True,
                                    "finished": False,
                                    "clock": {"currentSeconds": 0},
                                    "teams": [
                                        {"id": "A", "side": "red"},
                                        {"id": "B", "side": "blue"},
                                    ],
                                }
                            ]
                        },
                    }
                ],
            }
        ],
    )
    result = extract_series(path, "100")
    game = result.games[0]
    assert game["blue_team_id"] == "B"
    assert game["red_team_id"] == "A"
    assert game["side_source"] == "state"


def test_series_with_no_games_is_marked_invalid(tmp_path: Path):
    path = tmp_path / "events_101_grid.jsonl"
    path.write_text("")
    result = extract_series(path, "101")
    assert result.valid is False
    assert result.note


def test_clock_source_is_recorded(built_warehouse):
    """Measured and inferred objective timings must be distinguishable."""
    import duckdb

    con = duckdb.connect(str(built_warehouse.db_path), read_only=True)
    try:
        sources = {
            row[0]
            for row in con.execute("SELECT DISTINCT clock_source FROM objectives").fetchall()
        }
        assert sources, "no objective rows extracted"
        assert sources <= {"state_clock", "inferred_wallclock", "unavailable"}
    finally:
        con.close()


def test_synthetic_dataset_is_internally_consistent(built_warehouse):
    """Exclusive first events must sum to exactly one per game."""
    import duckdb

    con = duckdb.connect(str(built_warehouse.db_path), read_only=True)
    try:
        for metric in ("first_drake", "first_tower", "first_blood"):
            rows = con.execute(
                """
                SELECT game_key, SUM(value) AS total
                FROM team_game_metrics
                WHERE metric = ?
                GROUP BY 1
                """,
                [metric],
            ).fetchall()
            assert rows, f"no rows for {metric}"
            assert all(
                row[1] == pytest.approx(1.0) for row in rows
            ), f"{metric} is not attributed to exactly one team per game"
    finally:
        con.close()


def test_no_duplicate_metric_rows(built_warehouse):
    import duckdb

    con = duckdb.connect(str(built_warehouse.db_path), read_only=True)
    try:
        duplicates = con.execute(
            """
            SELECT COUNT(*) FROM (
                SELECT game_key, team_id, metric, COUNT(*) AS n
                FROM team_game_metrics GROUP BY 1, 2, 3 HAVING n > 1
            )
            """
        ).fetchone()[0]
        assert duplicates == 0
    finally:
        con.close()
