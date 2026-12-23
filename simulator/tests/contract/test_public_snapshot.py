"""Canonical public snapshot: facts only, no hidden truth, no evaluator data, no future actions."""

import json

from config.settings import settings
from tests.v1_helpers import forbidden_text_terms, make_app_client, snapshot, start_v1_run, tick

_AREA = settings.load_area_config()
_BT = settings.load_bins_trucks_config()
EXPECTED_OBS_PER_TICK = sum(1 for b in _BT["bins"] if b["iot_available"])

SNAPSHOT_KEYS = {
    "contract_version", "run_id", "scenario_id", "tick", "sim_time", "world_version",
    "simulator_version", "city", "bins", "trucks", "depots", "observations", "events",
    "constraints",
}


def test_snapshot_shape_and_metadata(tmp_path, monkeypatch):
    _, client = make_app_client(tmp_path, monkeypatch)
    body = snapshot(client)
    assert set(body) == SNAPSHOT_KEYS
    assert body["contract_version"] == "1.0"
    assert body["run_id"] == "AD-HOC"
    assert body["scenario_id"] is None
    assert body["tick"] == 0
    assert body["world_version"] == 0
    assert body["sim_time"] == "2026-08-17T08:00:00+05:30"
    assert body["constraints"]["tick_length_minutes"] == 5
    assert "SET_ROUTE" in body["constraints"]["allowed_command_types"]
    assert len(body["city"]["nodes"]) == len(_AREA["nodes"])
    assert len(body["city"]["roads"]) == len(_AREA["roads"])
    assert len(body["bins"]) == len(_BT["bins"])
    assert len(body["trucks"]) == len(_BT["trucks"])
    assert [depot["node_id"] for depot in body["depots"]] == ["N10"]
    assert body["depots"][0]["status"] == "OPEN"
    for truck in body["trucks"]:
        assert set(truck) == {
            "truck_id", "capacity_kg", "current_load_kg", "current_location",
            "vehicle_type", "status", "speed_kmph", "route_version", "remaining_route",
        }
    for bin_ in body["bins"]:
        assert "actual_fill" not in json.dumps(bin_)


def test_snapshot_contains_no_hidden_or_evaluator_terms(tmp_path, monkeypatch):
    _, client = make_app_client(tmp_path, monkeypatch)
    tick(client, 2)
    client.post("/controls/event", json={"action": "weather_change", "params": {"weather": "RAIN"}})
    text = client.get("/api/v1/world/snapshot").text.lower()
    for term in forbidden_text_terms():
        assert term.lower() not in text, f"forbidden term leaked into snapshot: {term}"


def test_snapshot_has_sequence_numbers_on_observations_and_events(tmp_path, monkeypatch):
    _, client = make_app_client(tmp_path, monkeypatch)
    tick(client, 1)
    client.post("/controls/event", json={"action": "weather_change", "params": {"weather": "RAIN"}})
    body = snapshot(client)
    obs_sequences = [item["sequence"] for item in body["observations"]]
    assert obs_sequences == sorted(obs_sequences)
    assert len(set(obs_sequences)) == len(obs_sequences)
    assert all(item["source"] == "SENSOR" for item in body["observations"])
    event_sequences = [item["sequence"] for item in body["events"]]
    assert event_sequences == [1]
    assert body["events"][0]["event_type"] == "WEATHER_CHANGED"
    assert body["observations"][0]["timestamp"].endswith("+05:30")


def test_world_version_grows_on_tick_control_and_command(tmp_path, monkeypatch):
    _, client = make_app_client(tmp_path, monkeypatch)
    start_v1_run(client)
    assert snapshot(client)["world_version"] == 0
    tick(client, 1)
    after_tick = snapshot(client)["world_version"]
    assert after_tick > 0
    client.post("/controls/event", json={"action": "weather_change", "params": {"weather": "RAIN"}})
    after_control = snapshot(client)["world_version"]
    assert after_control > after_tick
    snap = snapshot(client)
    response = client.post("/api/v1/commands", json={
        "contract_version": "1.0", "run_id": snap["run_id"], "scenario_id": None,
        "based_on_tick": snap["tick"], "based_on_world_version": snap["world_version"],
        "decision_id": "D1", "done": False,
        "commands": [{
            "command_id": "CMD-WV", "type": "DISPATCH_TRUCK", "run_id": snap["run_id"],
            "decision_id": "D1", "truck_id": "T1", "target_node_id": "N4",
            "expected_route_version": 0, "issued_at_sim_time": snap["sim_time"],
            "idempotency_key": "KEY-WV",
        }],
    })
    assert response.status_code == 200
    assert snapshot(client)["world_version"] > after_control


def test_incremental_sequence_reads(tmp_path, monkeypatch):
    _, client = make_app_client(tmp_path, monkeypatch)
    tick(client, 2)
    client.post("/controls/event", json={"action": "weather_change", "params": {"weather": "RAIN"}})
    full_events = client.get("/api/v1/events").json()
    full_obs = client.get("/api/v1/observations").json()
    assert len(full_events) == 1
    assert len(full_obs) == EXPECTED_OBS_PER_TICK * 2
    split = len(full_obs) // 2
    cursor = full_obs[split]["sequence"]
    newer = client.get("/api/v1/observations", params={"since_sequence": cursor}).json()
    assert all(item["sequence"] > cursor for item in newer)
    assert len(newer) == len(full_obs) - split - 1

    changes = client.get("/api/v1/world/changes", params={"since_sequence": 0}).json()
    assert changes["since_sequence"] == 0
    assert len(changes["events"]) == 1
    assert len(changes["observations"]) == EXPECTED_OBS_PER_TICK * 2
    assert len(changes["bins"]) == len(_BT["bins"])
    later = client.get("/api/v1/world/changes", params={"since_sequence": 1}).json()
    assert later["events"] == []


def test_future_scenario_actions_are_not_exposed(tmp_path, monkeypatch):
    _, client = make_app_client(tmp_path, monkeypatch)
    definition = {
        "scenario": {"id": "planned-close"},
        "scripted_events": [
            {"tick": 3, "action": "block_road", "params": {"road_id": "R1", "reason": "PLANNED"}},
            {"tick": 3, "action": "sensor_condition", "params": {"bin_id": "B2", "condition": "OFFLINE"}},
        ],
    }
    assert client.post("/scenarios/load", json=definition).status_code == 200
    body = snapshot(client)
    text = json.dumps(body).lower()
    assert body["scenario_id"] == "planned-close"
    assert "planned" not in text.replace("planned-close", "")
    assert "block_road" not in text
    assert "sensor_condition" not in text
    road = next(r for r in body["city"]["roads"] if r["road_id"] == "R1")
    assert road["road_status"] == "OPEN"
    assert body["events"] == []


def test_snapshot_reports_run_and_scenario_identity(tmp_path, monkeypatch):
    _, client = make_app_client(tmp_path, monkeypatch)
    run = start_v1_run(client, "Team Alpha", scenario_name="hero")
    body = snapshot(client)
    assert body["run_id"] == run["run_id"]
    assert body["scenario_id"] == "hero-combined-disturbance"
    assert body["city"]["weather"] == "CLEAR"


def test_public_road_and_truck_state_is_in_snapshot(tmp_path, monkeypatch):
    _, client = make_app_client(tmp_path, monkeypatch)
    client.post("/controls/event", json={"action": "block_road", "params": {"road_id": "R1", "reason": "FLOOD"}})
    client.post("/controls/event", json={"action": "truck_breakdown", "params": {"truck_id": "T2", "reason": "X"}})
    body = snapshot(client)
    road = next(r for r in body["city"]["roads"] if r["road_id"] == "R1")
    assert road["road_status"] == "BLOCKED"
    assert road["one_way"] is False
    truck = next(t for t in body["trucks"] if t["truck_id"] == "T2")
    assert truck["status"] == "BROKEN"
