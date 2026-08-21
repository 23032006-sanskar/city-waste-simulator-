"""Phase 5 tests for raw dynamic world state and append-only events."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from domain.enums import TrafficState  # noqa: E402
from main import create_app  # noqa: E402


def _new_client_and_engine():
    app = create_app()
    return TestClient(app), app.state.world_event_engine


def test_events_feed_starts_empty():
    client, _ = _new_client_and_engine()
    assert client.get("/events").json() == []


def test_road_block_updates_public_world_state_and_emits_raw_event():
    client, world = _new_client_and_engine()
    world.block_road("R1", reason="ACCIDENT")

    events = client.get("/events").json()
    assert len(events) == 1
    assert set(events[0]) == {
        "event_id",
        "timestamp",
        "event_type",
        "entity_id",
        "raw_data",
    }
    assert events[0]["event_type"] == "ROAD_BLOCKED"
    assert events[0]["entity_id"] == "R1"
    assert events[0]["raw_data"] == {"road_id": "R1", "reason": "ACCIDENT"}

    road = next(road for road in client.get("/city/state").json()["roads"] if road["road_id"] == "R1")
    assert road["road_status"] == "BLOCKED"


def test_events_are_append_only_and_preserve_independent_emission_order():
    client, world = _new_client_and_engine()
    world.block_road("R1", reason="FLOODING")
    world.record_accident("R2", description="minor collision")
    world.break_truck("T1", reason="engine failure")
    world.change_weather("RAIN")

    events = client.get("/events").json()
    assert [event["event_id"] for event in events] == [
        "EVT-000001",
        "EVT-000002",
        "EVT-000003",
        "EVT-000004",
    ]
    assert [event["event_type"] for event in events] == [
        "ROAD_BLOCKED",
        "ACCIDENT",
        "TRUCK_BREAKDOWN",
        "WEATHER_CHANGED",
    ]
    assert len({event["timestamp"] for event in events}) == 1
    assert all(event["event_type"] != "MULTIPLE_CRITICAL_EVENTS" for event in events)


def test_events_filter_by_type_and_since_timestamp():
    client, world = _new_client_and_engine()
    world.block_road("R1", reason="FLOODING")
    client.post("/simulation/tick")
    timestamp = client.get("/city/state").json()["clock"]["sim_datetime"]
    world.change_traffic("R2", TrafficState.HIGH, current_travel_time_min=8.0)
    world.change_weather("RAIN")

    by_type = client.get("/events", params={"type": "TRAFFIC_CHANGED"}).json()
    assert len(by_type) == 1
    assert by_type[0]["raw_data"]["traffic_state"] == "HIGH"

    since = client.get("/events", params={"since": timestamp}).json()
    assert [event["event_type"] for event in since] == [
        "TRAFFIC_CHANGED",
        "WEATHER_CHANGED",
    ]


def test_weather_traffic_and_truck_state_are_explicit_public_world_state():
    client, world = _new_client_and_engine()
    world.change_weather("RAIN")
    world.change_traffic("R3", TrafficState.JAM, current_travel_time_min=15.0)
    world.break_truck("T2", reason="flat tire")

    city = client.get("/city/state").json()
    road = next(road for road in city["roads"] if road["road_id"] == "R3")
    trucks = client.get("/trucks").json()
    truck = next(truck for truck in trucks if truck["truck_id"] == "T2")
    assert city["weather"] == "RAIN"
    assert road["traffic_state"] == "JAM"
    assert road["current_travel_time_min"] == 15.0
    assert truck["status"] == "BROKEN"


def test_event_api_has_no_decision_or_hidden_ground_truth_fields():
    client, world = _new_client_and_engine()
    world.record_accident("R1", description="minor collision")
    text = client.get("/events").text.lower()
    forbidden_terms = [
        "confidence",
        "estimated_fill",
        "predicted_fill",
        "risk",
        "priority",
        "candidate_bins",
        "assigned_truck",
        "optimized_route",
        "reroute_recommended",
        "actual_fill",
        "actual_sensor_condition",
    ]
    for term in forbidden_terms:
        assert term not in text
