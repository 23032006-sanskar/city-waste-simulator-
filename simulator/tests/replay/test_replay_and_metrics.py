"""Deterministic replay and separated benchmark metrics."""

from tests.v1_helpers import (
    PATH_T1_TO_B1,
    make_app_client,
    make_command,
    send_decision,
    snapshot,
    start_v1_run,
    tick,
)


def _run_script(client):
    run = start_v1_run(client, "Scripted")
    snap = snapshot(client)
    first = send_decision(client, snap, [
        make_command(snap, "S-DISPATCH", "DISPATCH_TRUCK", target_node_id="N2"),
        make_command(snap, "S-ROUTE", "SET_ROUTE", route={"stop_ids": ["B1"], "road_node_path": PATH_T1_TO_B1}),
    ], decision_id="S-1")
    assert first.json()["summary"]["accepted"] == 2
    tick(client, 2)
    return run


def test_same_scenario_and_commands_give_identical_snapshots_and_events(tmp_path, monkeypatch):
    outputs = []
    for name in ("a", "b"):
        _app, client = make_app_client(tmp_path / name, monkeypatch)
        run = start_v1_run(client, "Det", scenario_name="hero")
        snap = snapshot(client)
        send_decision(client, snap, [
            make_command(snap, "D-DISPATCH", "DISPATCH_TRUCK", target_node_id="N2"),
            make_command(snap, "D-ROUTE", "SET_ROUTE", route={"stop_ids": ["B1"], "road_node_path": PATH_T1_TO_B1}),
        ], decision_id="D-1")
        tick(client, 2)
        outputs.append((client.get("/api/v1/events").json(), snapshot(client)))
    assert outputs[0][0] == outputs[1][0]
    assert outputs[0][1]["bins"] == outputs[1][1]["bins"]
    assert outputs[0][1]["trucks"] == outputs[1][1]["trucks"]
    assert outputs[0][1]["city"] == outputs[1][1]["city"]
    assert outputs[0][1]["observations"] == outputs[1][1]["observations"]


def test_finished_run_contains_three_separate_metric_groups(tmp_path, monkeypatch):
    app, client = make_app_client(tmp_path, monkeypatch)
    run = start_v1_run(client, "Metric team", scenario_name="hero", algorithm_version="v3")
    snap = snapshot(client)
    send_decision(client, snap, [
        make_command(snap, "M-DISPATCH", "DISPATCH_TRUCK", target_node_id="N2"),
        make_command(snap, "M-ROUTE", "SET_ROUTE", route={"stop_ids": ["B1"], "road_node_path": PATH_T1_TO_B1}),
    ], decision_id="M-1")
    tick(client, 2)
    finished = client.post(f"/api/v1/runs/{run['run_id']}/finish").json()
    assert finished["status"] == "finished"
    assert finished["contract_version"] == "1.0"
    assert finished["simulator_version"]
    assert finished["city_profile"]["profile_id"] == "bhubaneswar-demo"
    assert finished["random_seed"] == "deterministic-sha256"
    assert finished["adapter"]["name"] == "manual"

    facts = finished["simulator_facts"]
    for key in [
        "start_tick", "end_tick", "sim_ticks_advanced", "sim_minutes_elapsed",
        "commands_received", "commands_accepted", "commands_rejected", "commands_executed",
        "command_invalidations", "successful_collections", "bins_collected", "total_bins",
        "unserved_bin_ids", "collected_weight_kg", "route_commits", "decision_latency_ms",
    ]:
        assert key in facts, key
    assert facts["end_tick"] == 2
    assert facts["commands_accepted"] == 2
    assert facts["route_commits"] == 1
    assert facts["observations"] == len(snapshot(client)["observations"])

    evaluator = finished["evaluator_metrics"]
    assert evaluator["source"] == "hidden_ground_truth_evaluator_only"
    assert evaluator["total_uncollected_waste_kg"] > 0
    assert isinstance(evaluator["unserved_hospital_bins"], int)

    reported = finished["system_reported"]
    assert reported["trust"] == "untrusted_self_reported"
    assert reported["system_declared_version"] == "v3"

    # Hidden truth stays in the evaluator group, never in the simulator facts.
    assert "actual_fill_pct" not in facts
    assert "actual_fill_kg" not in facts
    assert "actual_fill_pct" not in reported
    timeline = finished["timeline"]
    assert timeline
    assert all(event["sequence"] > 0 for event in timeline)


def test_snapshot_never_contains_metrics_from_finished_runs(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    run = start_v1_run(client, "Leak check")
    tick(client, 1)
    client.post(f"/api/v1/runs/{run['run_id']}/finish")
    text = client.get("/api/v1/world/snapshot").text.lower()
    for term in ["evaluator_metrics", "total_uncollected_waste_kg", "simulator_facts", "timeline", "wall_seconds"]:
        assert term not in text


def test_legacy_runs_and_v1_runs_share_the_store(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    legacy = client.post("/runs/start", json={"system_name": "Legacy team"}).json()
    assert client.post(f"/runs/{legacy['run_id']}/finish").status_code == 200
    v1 = start_v1_run(client, "V1 team")
    assert v1["run_id"] != legacy["run_id"]
    assert client.post(f"/api/v1/runs/{v1['run_id']}/finish").status_code == 200
    listing = client.get("/api/v1/runs").json()
    assert legacy["run_id"] in [item["run_id"] for item in listing["runs"]]
    assert v1["run_id"] in [item["run_id"] for item in listing["runs"]]
