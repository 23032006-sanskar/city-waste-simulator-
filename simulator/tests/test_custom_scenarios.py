"""Tests for batch raw-event injection and saving custom scenarios to the library."""
import pytest
import yaml
from fastapi.testclient import TestClient

import api.routers.scenarios_router as scenarios_router
from main import create_app


@pytest.fixture
def stack(tmp_path, monkeypatch):
    monkeypatch.setattr(scenarios_router, "_LIBRARY", tmp_path)
    return TestClient(create_app()), tmp_path


def _definition(actions, scenario_id="custom-test"):
    return {"scenario": {"id": scenario_id}, "scripted_events": actions}


def _event(action, **params):
    return {"action": action, "params": params}


def test_batch_controls_inject_multiple_raw_events_in_order(stack):
    client, _ = stack
    events = [
        _event("block_road", road_id="R1", reason="FLOODING"),
        _event("traffic_change", road_id="R2", traffic_state="JAM", current_travel_time_min=14.0),
        _event("accident", road_id="R3", description="COLLISION"),
        _event("truck_breakdown", truck_id="T2", reason="ENGINE_FAILURE"),
        _event("weather_change", weather="HEAVY_RAIN"),
    ]

    response = client.post("/controls/events", json={"events": events})

    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] == 5
    assert body["rejected"] == 0
    assert [r["event_type"] for r in body["results"]] == [
        "ROAD_BLOCKED", "TRAFFIC_CHANGED", "ACCIDENT", "TRUCK_BREAKDOWN", "WEATHER_CHANGED",
    ]
    stored = client.get("/events").json()
    assert [e["event_type"] for e in stored] == [r["event_type"] for r in body["results"]]
    assert [e["event_id"] for e in stored] == [r["event_id"] for r in body["results"]]
    city = client.get("/city/state").json()
    roads = {r["road_id"]: r for r in city["roads"]}
    assert roads["R1"]["road_status"] == "BLOCKED"
    assert roads["R2"]["traffic_state"] == "JAM"
    assert city["weather"] == "HEAVY_RAIN"
    trucks = {t["truck_id"]: t for t in client.get("/trucks").json()}
    assert trucks["T2"]["status"] == "BROKEN"


def test_batch_controls_keep_good_items_and_report_bad_items(stack):
    client, _ = stack
    events = [
        _event("block_road", road_id="R4"),
        _event("block_road", road_id="R999"),
        _event("traffic_change", road_id="R5", traffic_state="FAST", current_travel_time_min=3.0),
        _event("truck_breakdown", truck_id="T999"),
        _event("weather_change", weather="CLEAR"),
    ]

    response = client.post("/controls/events", json={"events": events})

    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] == 2
    assert body["rejected"] == 3
    assert [r["index"] for r in body["results"] if not r["accepted"]] == [1, 2, 3]
    assert all("Invalid control parameters" in r["error"] for r in body["results"] if not r["accepted"])
    stored = client.get("/events").json()
    assert [e["event_type"] for e in stored] == ["ROAD_BLOCKED", "WEATHER_CHANGED"]
    roads = {r["road_id"]: r for r in client.get("/city/state").json()["roads"]}
    assert roads["R4"]["road_status"] == "BLOCKED"
    assert roads["R5"]["traffic_state"] == "LOW"


def test_batch_controls_reject_unknown_action_type(stack):
    client, _ = stack
    response = client.post(
        "/controls/events",
        json={"events": [_event("reroute_truck", road_id="R1")]},
    )
    assert response.status_code == 422
    assert client.get("/events").json() == []


def test_save_custom_scenario_and_load_it(stack):
    client, library = stack
    definition = _definition(
        [
            {"tick": 1, "action": "weather_change", "params": {"weather": "HEAVY_RAIN"}},
            {"tick": 2, "action": "block_road", "params": {"road_id": "R5", "reason": "FLOODING"}},
            {"tick": 2, "action": "traffic_change", "params": {"road_id": "R6", "traffic_state": "HIGH", "current_travel_time_min": 9.5}},
        ],
        scenario_id="my-custom-scenario",
    )

    saved = client.post("/scenarios/library", json={"name": "my_test", "definition": definition})

    assert saved.status_code == 200
    assert saved.json() == {"name": "my_test", "scenario_id": "my-custom-scenario", "scheduled_actions": 3}
    assert "my_test" in client.get("/scenarios/library").json()["scenarios"]
    stored = yaml.safe_load((library / "my_test.yaml").read_text(encoding="utf-8"))
    assert stored["scenario"]["id"] == "my-custom-scenario"
    assert stored["scripted_events"][2]["params"]["traffic_state"] == "HIGH"

    loaded = client.post("/scenarios/library/my_test")
    assert loaded.status_code == 200
    assert loaded.json()["scenario_id"] == "my-custom-scenario"
    client.post("/simulation/tick")
    client.post("/simulation/tick")
    assert [e["event_type"] for e in client.get("/events").json()] == [
        "WEATHER_CHANGED", "ROAD_BLOCKED", "TRAFFIC_CHANGED",
    ]


def test_saved_scenario_is_reusable_by_a_new_app_instance(stack):
    client, _ = stack
    definition = _definition(
        [{"tick": 1, "action": "weather_change", "params": {"weather": "CLEAR"}}],
        scenario_id="persisted-demo",
    )
    assert client.post("/scenarios/library", json={"name": "persisted", "definition": definition}).status_code == 200

    fresh = TestClient(create_app())
    assert "persisted" in fresh.get("/scenarios/library").json()["scenarios"]
    assert fresh.post("/scenarios/library/persisted").status_code == 200
    fresh.post("/simulation/tick")
    assert [e["event_type"] for e in fresh.get("/events").json()] == ["WEATHER_CHANGED"]


@pytest.mark.parametrize(
    ("definition", "message"),
    [
        (_definition([{"tick": 1, "action": "reroute_truck", "params": {}}]), "unsupported"),
        (_definition([{"tick": 1, "action": "block_road", "params": {"road_id": "R999"}}]), "unknown road_id"),
        (_definition([{"tick": 0, "action": "weather_change", "params": {"weather": "RAIN"}}]), "tick must be an integer >= 1"),
        ({"scenario": {"id": "x"}, "scripted_events": {}}, "scripted_events must be a list"),
    ],
)
def test_save_rejects_invalid_scenario_and_writes_nothing(stack, definition, message):
    client, library = stack
    response = client.post("/scenarios/library", json={"name": "bad_one", "definition": definition})
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert list(library.glob("*.yaml")) == []


@pytest.mark.parametrize("name", ["../evil", "MyScenario", "has space", "", ".hidden", "a" * 41])
def test_save_rejects_invalid_names(stack, name):
    client, library = stack
    definition = _definition([{"tick": 1, "action": "weather_change", "params": {"weather": "RAIN"}}])
    response = client.post("/scenarios/library", json={"name": name, "definition": definition})
    assert response.status_code == 422
    assert list(library.glob("*.yaml")) == []


def test_duplicate_name_needs_overwrite_flag(stack):
    client, library = stack
    first = _definition([{"tick": 1, "action": "weather_change", "params": {"weather": "RAIN"}}])
    second = _definition([
        {"tick": 1, "action": "weather_change", "params": {"weather": "CLEAR"}},
        {"tick": 2, "action": "weather_change", "params": {"weather": "HEAVY_RAIN"}},
    ])

    assert client.post("/scenarios/library", json={"name": "dup", "definition": first}).status_code == 200
    conflict = client.post("/scenarios/library", json={"name": "dup", "definition": second})
    assert conflict.status_code == 409
    assert "already exists" in conflict.json()["detail"]
    assert len(yaml.safe_load((library / "dup.yaml").read_text(encoding="utf-8"))["scripted_events"]) == 1

    replaced = client.post("/scenarios/library", json={"name": "dup", "definition": second, "overwrite": True})
    assert replaced.status_code == 200
    assert replaced.json()["scheduled_actions"] == 2
    assert len(yaml.safe_load((library / "dup.yaml").read_text(encoding="utf-8"))["scripted_events"]) == 2
