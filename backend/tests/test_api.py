"""Tests for the HTTP API.

Two properties get the most attention here. Every response must carry a
provenance block, because a chart whose dataset is ambiguous is worse than no
chart. And bad input must produce a clear status code rather than a traceback
or, worse, a plausible-looking answer computed from nonsense.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.usefixtures("built_warehouse")


def _provenance(payload: dict) -> dict:
    assert "provenance" in payload, "every response must name its dataset"
    provenance = payload["provenance"]
    assert provenance["source"] in {"GRID", "SYNTHETIC"}
    assert provenance["banner"]
    return provenance


# ---------------------------------------------------------------------------
# Meta
# ---------------------------------------------------------------------------


def test_health_reports_a_ready_warehouse(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["tables"]["games"] > 0
    _provenance(payload)


def test_synthetic_data_is_labelled_as_synthetic(client):
    """The banner is the one guard against a simulated number being quoted."""
    provenance = _provenance(client.get("/api/health").json())
    assert provenance["source"] == "SYNTHETIC"
    assert provenance["is_synthetic"] is True
    assert "Not GRID data" in provenance["banner"]


def test_meta_describes_the_registry_and_the_dataset(client):
    payload = client.get("/api/meta").json()
    _provenance(payload)
    assert payload["metrics"]
    assert payload["default_drift_metrics"]
    assert payload["teams"]
    assert payload["home_team_id"]
    assert payload["availability"]["available"]
    assert payload["settings"]["changepoint_threshold"] > 0


def test_api_root_lists_its_endpoints(client):
    payload = client.get("/api").json()
    assert "/api/radar" in payload["endpoints"]
    _provenance(payload)


def test_model_endpoint_reports_held_out_numbers(client):
    payload = client.get("/api/model").json()
    _provenance(payload)
    model = payload["model"]
    if model.get("status") == "not_trained":
        pytest.skip("model not trained for this dataset size")
    assert model["split_type"] == "chronological"
    assert 0.0 <= model["test"]["auc"] <= 1.0
    assert "honest_note" in model


# ---------------------------------------------------------------------------
# Teams and drift
# ---------------------------------------------------------------------------


def test_teams_list_has_records(client):
    payload = client.get("/api/teams").json()
    _provenance(payload)
    assert payload["teams"]
    for team in payload["teams"]:
        assert team["games"] > 0
        if team["win_rate"] is not None:
            assert 0.0 <= team["win_rate"] <= 1.0


def test_radar_returns_ranked_findings(client):
    payload = client.get("/api/radar", params={"limit": 10}).json()
    _provenance(payload)
    assert payload["count"] <= 10
    priorities = [finding["priority"] for finding in payload["findings"]]
    assert priorities == sorted(priorities, reverse=True)
    assert payload["legend"]


def test_radar_findings_carry_reliability(client):
    payload = client.get("/api/radar", params={"limit": 5}).json()
    for finding in payload["findings"]:
        assert finding["reliability"] is not None
        assert finding["reliability"]["tier"] in {
            "high",
            "medium",
            "low",
            "noise",
            "untested",
        }


def test_team_drift_includes_every_supported_metric(client):
    meta = client.get("/api/meta").json()
    team_id = meta["home_team_id"]
    payload = client.get(f"/api/teams/{team_id}/drift").json()
    _provenance(payload)
    keys = {finding["metric"] for finding in payload["findings"]}
    assert set(meta["default_drift_metrics"]) <= keys


def test_metric_detail_includes_the_series_and_boundary_curve(client):
    meta = client.get("/api/meta").json()
    team_id = meta["home_team_id"]
    metric = meta["default_drift_metrics"][0]
    payload = client.get(f"/api/teams/{team_id}/drift/{metric}").json()
    finding = payload["finding"]
    assert finding["series"], "the per-game series is what makes a flag inspectable"
    assert len(finding["boundary_posterior"]) == len(finding["series"])
    assert all(0.0 <= value <= 1.0 for value in finding["boundary_posterior"])


def test_unknown_team_is_a_404(client):
    assert client.get("/api/teams/does-not-exist/drift").status_code == 404


def test_unknown_metric_is_a_404(client):
    meta = client.get("/api/meta").json()
    team_id = meta["home_team_id"]
    assert client.get(f"/api/teams/{team_id}/drift/not_a_metric").status_code == 404


def test_compare_requires_a_metric(client):
    meta = client.get("/api/meta").json()
    team_id = meta["home_team_id"]
    assert client.get(f"/api/teams/{team_id}/compare").status_code == 422


def test_compare_rejects_two_split_definitions(client):
    meta = client.get("/api/meta").json()
    team_id = meta["home_team_id"]
    response = client.get(
        f"/api/teams/{team_id}/compare",
        params={"metric": meta["default_drift_metrics"][0], "split_at": 10, "recent_games": 5},
    )
    assert response.status_code == 400


def test_compare_returns_a_test_result(client):
    meta = client.get("/api/meta").json()
    team_id = meta["home_team_id"]
    payload = client.get(
        f"/api/teams/{team_id}/compare",
        params={"metric": meta["default_drift_metrics"][0], "recent_games": 12},
    ).json()
    comparison = payload["comparison"]
    assert comparison["status"] in {"ok", "window_too_small", "no_split", "no_data"}
    if comparison["status"] == "ok":
        assert comparison["verdict"]
        assert 0.0 <= comparison["p_value"] <= 1.0


# ---------------------------------------------------------------------------
# Reliability and Fearless
# ---------------------------------------------------------------------------


def test_metric_reliability_explains_its_method(client):
    payload = client.get("/api/reliability/metrics").json()
    _provenance(payload)
    assert payload["metrics"]
    method = payload["method"]
    assert method["design"].startswith("walk-forward")
    assert method["reading"]


def test_team_reliability_can_return_folds(client):
    meta = client.get("/api/meta").json()
    team_id = meta["home_team_id"]
    payload = client.get(
        f"/api/teams/{team_id}/reliability", params={"include_folds": True}
    ).json()
    assert payload["metrics"]
    tested = [row for row in payload["metrics"] if row["folds"] > 0]
    if tested:
        assert "folds_detail" in tested[0]


def test_fearless_reports_depletion_and_arc(client):
    meta = client.get("/api/meta").json()
    team_id = meta["home_team_id"]
    payload = client.get(f"/api/teams/{team_id}/fearless").json()
    _provenance(payload)
    assert payload["depletion"]
    assert payload["arc"]
    assert payload["summary"]
    for role in payload["depletion"]:
        assert role["remaining_by_game"][0] == pytest.approx(1.0)


def test_remaining_pool_respects_used_champions(client):
    meta = client.get("/api/meta").json()
    team_id = meta["home_team_id"]
    baseline = client.get(f"/api/teams/{team_id}/remaining").json()
    first_role = baseline["roles"][0]
    if not first_role["available_top_picks"]:
        pytest.skip("no picks available to remove")
    used = first_role["available_top_picks"][0]["character_id"]
    after = client.get(
        f"/api/teams/{team_id}/remaining", params={"used": used}
    ).json()
    changed = next(role for role in after["roles"] if role["role"] == first_role["role"])
    assert changed["share_remaining"] < 1.0


# ---------------------------------------------------------------------------
# Series and draft
# ---------------------------------------------------------------------------


def test_series_list_and_detail(client):
    listing = client.get("/api/series", params={"limit": 3}).json()
    _provenance(listing)
    assert listing["series"]
    series_id = listing["series"][0]["series_id"]
    detail = client.get(f"/api/series/{series_id}").json()
    assert detail["status"] == "ok"
    assert detail["games"]
    assert detail["fearless_locked_out"] >= 0
    for game in detail["games"]:
        assert game["draft"]


def test_unknown_series_is_a_404(client):
    assert client.get("/api/series/nope").status_code == 404


def test_draft_order_endpoint(client):
    payload = client.get("/api/draft/order").json()
    assert len(payload["order"]) == 20
    assert payload["order"][0]["action"] == "ban"


def _two_teams(client) -> tuple[str, str]:
    teams = client.get("/api/teams").json()["teams"]
    return teams[0]["team_id"], teams[1]["team_id"]


def test_draft_recommend_returns_ranked_options(client):
    blue, red = _two_teams(client)
    response = client.post(
        "/api/draft/recommend",
        json={"blue_team_id": blue, "red_team_id": red, "game_number": 1, "rollouts": 60},
    )
    if response.status_code == 503:
        pytest.skip("draft model not trained for this dataset size")
    assert response.status_code == 200
    payload = response.json()
    _provenance(payload)
    assert payload["status"] == "ok"
    assert payload["options"]
    assert payload["caveat"]
    assert payload["remaining"]["blue"]["roles"]
    for option in payload["options"]:
        assert option["reasons"]
        assert option["delta_stderr"] >= 0


def test_draft_rejects_a_team_drafting_itself(client):
    blue, _red = _two_teams(client)
    response = client.post(
        "/api/draft/recommend",
        json={"blue_team_id": blue, "red_team_id": blue},
    )
    assert response.status_code == 400


def test_draft_rejects_duplicate_champions(client):
    blue, red = _two_teams(client)
    response = client.post(
        "/api/draft/recommend",
        json={
            "blue_team_id": blue,
            "red_team_id": red,
            "blue_picks": ["2001"],
            "red_picks": ["2001"],
        },
    )
    assert response.status_code == 400
    assert "more than once" in response.json()["detail"]


def test_draft_rejects_an_unknown_team(client):
    blue, _red = _two_teams(client)
    response = client.post(
        "/api/draft/recommend",
        json={"blue_team_id": blue, "red_team_id": "no-such-team"},
    )
    assert response.status_code == 404


def test_draft_rejects_too_many_picks(client):
    blue, red = _two_teams(client)
    response = client.post(
        "/api/draft/recommend",
        json={
            "blue_team_id": blue,
            "red_team_id": red,
            "blue_picks": [f"c{i}" for i in range(6)],
        },
    )
    assert response.status_code == 422


def test_draft_rejects_an_invalid_side(client):
    blue, red = _two_teams(client)
    response = client.post(
        "/api/draft/recommend",
        json={"blue_team_id": blue, "red_team_id": red, "side": "green"},
    )
    assert response.status_code == 422


def test_fearless_lockout_changes_the_recommendations(client):
    """The whole point of the board is that game three differs from game one."""
    blue, red = _two_teams(client)
    base = client.post(
        "/api/draft/recommend",
        json={"blue_team_id": blue, "red_team_id": red, "game_number": 1, "rollouts": 60},
    )
    if base.status_code == 503:
        pytest.skip("draft model not trained for this dataset size")
    first = base.json()
    blocked = [option["character_id"] for option in first["options"][:6]]
    later = client.post(
        "/api/draft/recommend",
        json={
            "blue_team_id": blue,
            "red_team_id": red,
            "game_number": 3,
            "fearless_used": blocked,
            "rollouts": 60,
        },
    ).json()
    returned = {option["character_id"] for option in later["options"]}
    assert not returned & set(blocked), "locked-out champions must not be offered"
    assert later["fearless_locked_out"] == len(blocked)
