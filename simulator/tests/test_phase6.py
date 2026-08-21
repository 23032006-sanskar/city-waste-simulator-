"""Phase 6 tests for deterministic, declarative scenario execution."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from main import create_app  # noqa: E402
from scenarios.scenario_loader import ScenarioLoader, ScenarioValidationError  # noqa: E402


def _new_stack():
    app = create_app()
    return app, TestClient(app), app.state.scenario_engine


def _scenario(actions):
    return {"scenario": {"id": "phase6-test"}, "scripted_events": actions}


def test_valid_yaml_scenario_loads(tmp_path):
    app, _, _ = _new_stack()
    scenario_file = tmp_path / "scenario.yaml"
    scenario_file.write_text(
        "scenario:\n  id: yaml-scenario\nscripted_events:\n  - tick: 1\n"
        "    action: weather_change\n    params:\n      weather: RAIN\n",
        encoding="utf-8",
    )

    loader = ScenarioLoader(app.state.city_graph, app.state.trucks)
    scenario = loader.load_file(scenario_file)

    assert scenario.scenario_id == "yaml-scenario"
    assert len(scenario.scripted_actions) == 1


def test_malformed_scenario_is_rejected():
    _, _, engine = _new_stack()
    with pytest.raises(ScenarioValidationError, match="scripted_events must be a list"):
        engine.load({"scenario": {"id": "bad"}, "scripted_events": {}})


def test_invalid_action_is_rejected():
    _, _, engine = _new_stack()
    with pytest.raises(ScenarioValidationError, match="unsupported"):
        engine.load(_scenario([{"tick": 1, "action": "reroute_truck", "params": {}}]))


def test_invalid_entity_reference_is_rejected():
    _, _, engine = _new_stack()
    with pytest.raises(ScenarioValidationError, match="unknown road_id"):
        engine.load(
            _scenario(
                [
                    {
                        "tick": 1,
                        "action": "block_road",
                        "params": {"road_id": "R999"},
                    }
                ]
            )
        )


def test_action_executes_at_its_tick_and_only_once():
    _, client, engine = _new_stack()
    engine.load(
        _scenario(
            [
                {
                    "tick": 2,
                    "action": "block_road",
                    "params": {"road_id": "R1", "reason": "FLOODING"},
                }
            ]
        )
    )

    client.post("/simulation/tick")
    assert client.get("/events").json() == []

    client.post("/simulation/tick")
    client.post("/simulation/tick")
    events = client.get("/events").json()

    assert len(events) == 1
    assert events[0]["event_type"] == "ROAD_BLOCKED"
    assert events[0]["raw_data"]["reason"] == "FLOODING"


def test_same_tick_actions_remain_independent_and_in_configured_order():
    app, client, engine = _new_stack()
    engine.load(
        _scenario(
            [
                {
                    "tick": 1,
                    "action": "block_road",
                    "params": {"road_id": "R1"},
                },
                {
                    "tick": 1,
                    "action": "accident",
                    "params": {"road_id": "R2", "description": "collision"},
                },
                {
                    "tick": 1,
                    "action": "truck_breakdown",
                    "params": {"truck_id": "T1", "reason": "engine failure"},
                },
                {
                    "tick": 1,
                    "action": "traffic_change",
                    "params": {
                        "road_id": "R3",
                        "traffic_state": "JAM",
                        "current_travel_time_min": 15.0,
                    },
                },
                {
                    "tick": 1,
                    "action": "weather_change",
                    "params": {"weather": "HEAVY_RAIN"},
                },
            ]
        )
    )

    client.post("/simulation/tick")
    events = client.get("/events").json()

    assert [event["event_type"] for event in events] == [
        "ROAD_BLOCKED",
        "ACCIDENT",
        "TRUCK_BREAKDOWN",
        "TRAFFIC_CHANGED",
        "WEATHER_CHANGED",
    ]
    assert all(event["event_type"] != "MULTIPLE_CRITICAL_EVENTS" for event in events)
    assert app.state.city_graph.get_road("R1").road_status.value == "BLOCKED"
    assert app.state.city_graph.get_road("R3").traffic_state.value == "JAM"
    assert app.state.world_event_engine.weather == "HEAVY_RAIN"


def test_same_scenario_produces_identical_events_across_independent_runs():
    definition = _scenario(
        [
            {
                "tick": 1,
                "action": "weather_change",
                "params": {"weather": "RAIN"},
            },
            {
                "tick": 2,
                "action": "traffic_change",
                "params": {
                    "road_id": "R2",
                    "traffic_state": "HIGH",
                    "current_travel_time_min": 8.0,
                },
            },
        ]
    )
    _, client_a, engine_a = _new_stack()
    _, client_b, engine_b = _new_stack()
    engine_a.load(definition)
    engine_b.load(definition)

    for _ in range(2):
        client_a.post("/simulation/tick")
        client_b.post("/simulation/tick")

    assert client_a.get("/events").json() == client_b.get("/events").json()


def test_public_api_schemas_have_no_forbidden_decision_fields():
    app, _, _ = _new_stack()
    forbidden = {
        "confidence",
        "estimated_fill",
        "predicted_fill",
        "risk",
        "priority",
        "candidate_bins",
        "assigned_truck",
        "optimized_route",
        "reroute_recommended",
    }

    property_names = set()
    for schema in app.openapi()["components"]["schemas"].values():
        property_names.update(schema.get("properties", {}).keys())

    assert property_names.isdisjoint(forbidden)
