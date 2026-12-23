"""New scenario actions: floods, one-way, sensor faults, worker readings, generation spikes."""

import json

from config.settings import settings
from tests.v1_helpers import make_app_client, snapshot, tick

IOT_BINS = [b["bin_id"] for b in settings.load_bins_trucks_config()["bins"] if b["iot_available"]]


def _load(client, scenario_id, actions):
    definition = {"scenario": {"id": scenario_id}, "scripted_events": actions}
    response = client.post("/scenarios/load", json=definition)
    assert response.status_code == 200, response.text
    return response


def _observations(client, bin_id=None):
    params = {"bin_id": bin_id} if bin_id else {}
    return client.get("/api/v1/observations", params=params).json()


def test_new_scenario_actions_validate_and_run(tmp_path, monkeypatch):
    app, client = make_app_client(tmp_path, monkeypatch)
    _load(client, "multi-disturbance", [
        {"tick": 1, "action": "flood_road", "params": {"road_id": "R1", "reason": "HEAVY_RAIN"}},
        {"tick": 1, "action": "block_road", "params": {"road_id": "R2", "reason": "TREE_FALL"}},
        {"tick": 1, "action": "set_road_one_way", "params": {"road_id": "R3", "one_way": True}},
        {"tick": 1, "action": "sensor_condition", "params": {"bin_id": "B1", "condition": "STUCK"}},
        {"tick": 1, "action": "worker_observation", "params": {"bin_id": "B3", "reported_fill_pct": 77, "note": "manual check"}},
        {"tick": 1, "action": "bin_accessibility", "params": {"bin_id": "B4", "access_status": "INACCESSIBLE", "reason": "LOCKED"}},
        {"tick": 1, "action": "truck_status", "params": {"truck_id": "T3", "status": "MAINTENANCE", "reason": "SERVICE"}},
        {"tick": 1, "action": "depot_status", "params": {"status": "CLOSED", "reason": "CLEANING"}},
        {"tick": 1, "action": "generation_multiplier", "params": {"multiplier": 2.0, "location_type": "MARKET", "reason": "FESTIVAL"}},
    ])
    tick(client, 1)
    events = [e["event_type"] for e in client.get("/api/v1/events").json()]
    for expected in [
        "ROAD_FLOODED", "ROAD_BLOCKED", "ROAD_DIRECTION_CHANGED", "WORKER_OBSERVATION_RECORDED",
        "BIN_ACCESS_CHANGED", "TRUCK_STATUS_CHANGED", "DEPOT_STATUS_CHANGED", "GENERATION_CHANGED",
    ]:
        assert expected in events, expected
    # Sensor condition change is hidden: no public event names the condition.
    text = json.dumps(client.get("/api/v1/events").json()).lower()
    assert "stuck" not in text

    snap = snapshot(client)
    assert next(r for r in snap["city"]["roads"] if r["road_id"] == "R1")["road_status"] == "WATERLOGGED"
    assert next(r for r in snap["city"]["roads"] if r["road_id"] == "R2")["road_status"] == "BLOCKED"
    assert next(r for r in snap["city"]["roads"] if r["road_id"] == "R3")["one_way"] is True
    assert next(b for b in snap["bins"] if b["bin_id"] == "B4")["access_status"] == "INACCESSIBLE"
    assert next(t for t in snap["trucks"] if t["truck_id"] == "T3")["status"] == "MAINTENANCE"
    assert snap["depots"][0]["status"] == "CLOSED"
    worker = _observations(client, bin_id="B3")
    worker = [o for o in worker if o["source"] == "WORKER"]
    assert worker and worker[0]["sensor_reading_pct"] == 77.0
    assert app.state.ground_truth_store.get_bin_ground_truth("B1").actual_sensor_condition.value == "STUCK"


def test_invalid_new_scenario_actions_are_rejected(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    for action in [
        {"tick": 1, "action": "flood_road", "params": {"road_id": "R999"}},
        {"tick": 1, "action": "set_road_one_way", "params": {"road_id": "R1", "one_way": "yes"}},
        {"tick": 1, "action": "sensor_condition", "params": {"bin_id": "B1", "condition": "BROKEN"}},
        {"tick": 1, "action": "worker_observation", "params": {"bin_id": "B1", "reported_fill_pct": 150}},
        {"tick": 1, "action": "bin_accessibility", "params": {"bin_id": "B1", "access_status": "LOST"}},
        {"tick": 1, "action": "truck_status", "params": {"truck_id": "T1", "status": "FLYING"}},
        {"tick": 1, "action": "depot_status", "params": {"status": "MAYBE"}},
        {"tick": 1, "action": "generation_multiplier", "params": {"multiplier": 0}},
        {"tick": 1, "action": "generation_multiplier", "params": {"multiplier": 2, "location_type": "SPACE"}},
    ]:
        bad = client.post("/api/v1/scenarios/validate", json={"scenario": {"id": "bad"}, "scripted_events": [action]})
        assert bad.status_code == 422, action


def test_sensor_fault_behaviours(tmp_path, monkeypatch):
    # STUCK: same reading every tick.
    app, client = make_app_client(tmp_path, monkeypatch)
    _load(client, "stuck", [{"tick": 1, "action": "sensor_condition", "params": {"bin_id": "B1", "condition": "STUCK"}}])
    tick(client, 3)
    readings = [o["sensor_reading_pct"] for o in _observations(client, "B1")]
    assert len(readings) == 3
    assert len(set(readings)) == 1
    stuck_engine = app.state.simulation_engine._sensor_engine
    assert "B1" in stuck_engine._stuck_values

    # OFFLINE: no observation for the bin.
    app2, client2 = make_app_client(tmp_path / "off", monkeypatch)
    _load(client2, "offline", [{"tick": 1, "action": "sensor_condition", "params": {"bin_id": "B1", "condition": "OFFLINE"}}])
    tick(client2, 2)
    assert _observations(client2, "B1") == []
    assert len(_observations(client2)) == (len(IOT_BINS) - 1) * 2  # all IoT bins except B1, two ticks

    # DRIFT: reading falls farther from hidden truth over ticks.
    app3, client3 = make_app_client(tmp_path / "drift", monkeypatch)
    _load(client3, "drift", [{"tick": 1, "action": "sensor_condition", "params": {"bin_id": "B2", "condition": "DRIFT"}}])
    tick(client3, 3)
    truth = app3.state.ground_truth_store.get_bin_ground_truth("B2")
    drifted = _observations(client3, "B2")[-1]["sensor_reading_pct"]
    assert truth.actual_fill_pct - drifted >= 1.0

    # SPIKE: occasional large jump above truth.
    app4, client4 = make_app_client(tmp_path / "spike", monkeypatch)
    _load(client4, "spike", [{"tick": 1, "action": "sensor_condition", "params": {"bin_id": "B12", "condition": "SPIKE"}}])
    tick(client4, 20)
    readings = [o["sensor_reading_pct"] for o in _observations(client4, "B12")]
    assert max(readings) >= 70.0

    # DELAYED: reading repeats the previous tick value and NOISY stays within its band.
    app5, client5 = make_app_client(tmp_path / "delayed", monkeypatch)
    _load(client5, "delayed", [{"tick": 1, "action": "sensor_condition", "params": {"bin_id": "B1", "condition": "DELAYED"}}])
    app5.state.ground_truth_store.get_bin_ground_truth("B1").actual_fill_rate_pct_per_min = 0.0
    tick(client5, 3)
    delayed = [o["sensor_reading_pct"] for o in _observations(client5, "B1")]
    assert len(delayed) == 3
    assert delayed[0] == delayed[1] == delayed[2]

    app6, client6 = make_app_client(tmp_path / "noisy", monkeypatch)
    _load(client6, "noisy", [{"tick": 1, "action": "sensor_condition", "params": {"bin_id": "B1", "condition": "NOISY"}}])
    tick(client6, 2)
    truth6 = app6.state.ground_truth_store.get_bin_ground_truth("B1").actual_fill_pct
    noisy = _observations(client6, "B1")[-1]["sensor_reading_pct"]
    assert abs(noisy - truth6) <= 8.1


def test_generation_multiplier_doubles_accumulation_for_location_type(tmp_path, monkeypatch):
    app_a, client_a = make_app_client(tmp_path / "a", monkeypatch)
    app_b, client_b = make_app_client(tmp_path / "b", monkeypatch)
    _load(client_b, "festival", [{"tick": 1, "action": "generation_multiplier", "params": {"multiplier": 2.0, "location_type": "MARKET"}}])
    tick(client_a, 2)
    tick(client_b, 2)
    base_market = app_a.state.ground_truth_store.get_bin_ground_truth("B2").actual_fill_kg
    boosted_market = app_b.state.ground_truth_store.get_bin_ground_truth("B2").actual_fill_kg
    base_home = app_a.state.ground_truth_store.get_bin_ground_truth("B4").actual_fill_kg
    boosted_home = app_b.state.ground_truth_store.get_bin_ground_truth("B4").actual_fill_kg
    assert boosted_market > base_market
    assert abs(boosted_home - base_home) < 1e-6


def test_same_scenario_and_commands_are_deterministic(tmp_path, monkeypatch):
    actions = [
        {"tick": 1, "action": "flood_road", "params": {"road_id": "R14"}},
        {"tick": 1, "action": "sensor_condition", "params": {"bin_id": "B1", "condition": "STUCK"}},
    ]
    results = []
    for name in ("one", "two"):
        _app, client = make_app_client(tmp_path / name, monkeypatch)
        _load(client, "deterministic", actions)
        tick(client, 3)
        results.append((client.get("/api/v1/events").json(), snapshot(client)))
    assert results[0][0] == results[1][0]
    assert results[0][1]["observations"] == results[1][1]["observations"]
    assert results[0][1]["bins"] == results[1][1]["bins"]
