"""Phase 7 tests for mechanical command execution without decision logic."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from main import create_app  # noqa: E402


PATH_TO_N7 = ["N10", "N4", "N3", "N1", "N7"]


def _new_stack():
    app = create_app()
    return app, TestClient(app)


def _move_all(client, truck_id, count):
    for _ in range(count):
        response = client.post("/move", json={"truck_id": truck_id})
        assert response.status_code == 200


def test_valid_dispatch_is_accepted_without_path_selection():
    _, client = _new_stack()
    response = client.post("/dispatch", json={"truck_id": "T1", "target_node_id": "N4"})

    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] is True
    assert body["command_type"] == "DISPATCH"
    assert client.get("/events").json()[-1]["raw_data"]["target_node_id"] == "N4"


def test_exact_route_and_moves_follow_only_the_supplied_path():
    _, client = _new_stack()
    route = client.post("/route", json={"truck_id": "T1", "path": PATH_TO_N7})
    assert route.status_code == 200
    assert route.json()["path"] == PATH_TO_N7

    reached_nodes = []
    for _ in range(len(PATH_TO_N7) - 1):
        move = client.post("/move", json={"truck_id": "T1"})
        assert move.status_code == 200
        reached_nodes.append(move.json()["detail"])

    truck = next(item for item in client.get("/trucks").json() if item["truck_id"] == "T1")
    assert truck["current_location"]["node_id"] == "N7"
    assert len(reached_nodes) == 4


def test_invalid_paths_and_wrong_start_location_fail_with_raw_failure_events():
    _, client = _new_stack()

    invalid_edge = client.post("/route", json={"truck_id": "T1", "path": ["N10", "N7"]})
    wrong_start = client.post("/route", json={"truck_id": "T1", "path": ["N4", "N3"]})

    assert invalid_edge.status_code == 409
    assert invalid_edge.json()["reason_code"] == "INVALID_PATH"
    assert wrong_start.status_code == 409
    assert wrong_start.json()["reason_code"] == "TRUCK_NOT_AT_LOCATION"
    events = client.get("/events").json()
    assert [event["event_type"] for event in events] == ["COMMAND_FAILED", "COMMAND_FAILED"]
    assert [event["raw_data"]["reason_code"] for event in events] == [
        "INVALID_PATH",
        "TRUCK_NOT_AT_LOCATION",
    ]


def test_unavailable_broken_and_blocked_road_commands_fail_explicitly():
    app, client = _new_stack()
    assert client.post("/route", json={"truck_id": "T1", "path": ["N10", "N4"]}).status_code == 200
    unavailable = client.post("/dispatch", json={"truck_id": "T1", "target_node_id": "N3"})
    assert unavailable.status_code == 409
    assert unavailable.json()["reason_code"] == "TRUCK_UNAVAILABLE"

    app.state.world_event_engine.break_truck("T2", "engine failure")
    broken = client.post("/dispatch", json={"truck_id": "T2", "target_node_id": "N4"})
    assert broken.status_code == 409
    assert broken.json()["reason_code"] == "TRUCK_BROKEN"

    app.state.world_event_engine.block_road("R9", "flooding")
    blocked = client.post("/route", json={"truck_id": "T3", "path": ["N10", "N4"]})
    assert blocked.status_code == 409
    assert blocked.json()["reason_code"] == "ROAD_BLOCKED"
    assert client.get("/events").json()[-1]["event_type"] == "COMMAND_FAILED"


def test_valid_collection_uses_existing_physical_reset_and_exposes_only_outcome():
    app, client = _new_stack()
    path_to_b1 = ["N10", "N4", "N3", "N1", "N2"]
    assert client.post("/route", json={"truck_id": "T1", "path": path_to_b1}).status_code == 200
    _move_all(client, "T1", len(path_to_b1) - 1)

    response = client.post("/collect", json={"truck_id": "T1", "bin_id": "B1"})
    body = response.json()

    assert response.status_code == 200
    assert body["accepted"] is True
    assert body["collected_weight_kg"] == 66
    assert app.state.ground_truth_store.get_bin_ground_truth("B1").actual_fill_kg == 0
    assert client.get("/events").json()[-1]["event_type"] == "COLLECT_COMPLETED"


def test_invalid_collection_location_and_capacity_fail_with_failure_events():
    app, client = _new_stack()
    wrong_location = client.post("/collect", json={"truck_id": "T1", "bin_id": "B1"})
    assert wrong_location.status_code == 409
    assert wrong_location.json()["reason_code"] == "TRUCK_NOT_AT_LOCATION"

    path_to_b1 = ["N10", "N4", "N3", "N1", "N2"]
    assert client.post("/route", json={"truck_id": "T1", "path": path_to_b1}).status_code == 200
    _move_all(client, "T1", len(path_to_b1) - 1)
    app.state.trucks[0].current_load_kg = 4_999
    capacity = client.post("/collect", json={"truck_id": "T1", "bin_id": "B1"})
    assert capacity.status_code == 409
    assert capacity.json()["reason_code"] == "CAPACITY_EXCEEDED"
    assert client.get("/events").json()[-1]["event_type"] == "COMMAND_FAILED"


def test_return_to_depot_uses_only_the_reverse_of_travelled_path_when_omitted():
    _, client = _new_stack()
    outbound = ["N10", "N4", "N3"]
    assert client.post("/route", json={"truck_id": "T1", "path": outbound}).status_code == 200
    _move_all(client, "T1", 2)

    returned = client.post("/return-to-depot", json={"truck_id": "T1"})
    assert returned.status_code == 200
    assert returned.json()["path"] == ["N3", "N4", "N10"]
    _move_all(client, "T1", 2)
    truck = next(item for item in client.get("/trucks").json() if item["truck_id"] == "T1")
    assert truck["current_location"]["node_id"] == "N10"


def test_mid_route_blockage_invalidates_without_automatic_rerouting():
    app, client = _new_stack()
    path = ["N10", "N4", "N3", "N1"]
    assert client.post("/route", json={"truck_id": "T1", "path": path}).status_code == 200
    assert client.post("/move", json={"truck_id": "T1"}).status_code == 200
    app.state.world_event_engine.block_road("R3", "accident")

    event = client.get("/events").json()[-1]
    assert event["event_type"] == "COMMAND_INVALIDATED"
    assert event["raw_data"]["blocked_edge"] == ["N4", "N3"]
    assert event["raw_data"]["remaining_path"] == ["N3", "N1"]

    waiting = client.post("/move", json={"truck_id": "T1"})
    assert waiting.status_code == 409
    assert waiting.json()["reason_code"] == "TRUCK_UNAVAILABLE"
    truck = next(item for item in client.get("/trucks").json() if item["truck_id"] == "T1")
    assert truck["status"] == "BLOCKED_ON_ROUTE"
    assert truck["current_location"]["node_id"] == "N4"


def test_identical_command_sequences_are_deterministic():
    _, client_a = _new_stack()
    _, client_b = _new_stack()
    path = ["N10", "N4", "N3"]

    for client in (client_a, client_b):
        assert client.post("/route", json={"truck_id": "T1", "path": path}).status_code == 200
        _move_all(client, "T1", 2)
        assert client.post("/return-to-depot", json={"truck_id": "T1"}).status_code == 200
        _move_all(client, "T1", 2)

    assert client_a.get("/events").json() == client_b.get("/events").json()
    assert client_a.get("/trucks").json() == client_b.get("/trucks").json()


def test_command_responses_and_events_expose_no_decision_or_ground_truth_fields():
    _, client = _new_stack()
    response = client.post("/route", json={"truck_id": "T1", "path": ["N10", "N4"]})
    text = response.text.lower() + client.get("/events").text.lower()
    forbidden = [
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
    for term in forbidden:
        assert term not in text
