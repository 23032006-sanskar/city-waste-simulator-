"""End-to-end contract relay, external example app, export/compare/recovery."""

import csv
import importlib.util
import io
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

from benchmark import run_store
from config.settings import settings
from main import create_app
from fastapi.testclient import TestClient
from tests.v1_helpers import (
    DecisionServer,
    make_app_client,
    make_command,
    make_decision,
    send_decision,
    snapshot,
    start_v1_run,
    tick,
    walk_t1_to_b1,
)

ROOT = Path(__file__).resolve().parents[2]


def _load_example_decide():
    spec = importlib.util.spec_from_file_location("contract_example_app", ROOT / "examples" / "contract_decision_app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.decide


def test_v1_auto_relay_collects_bin_and_never_sends_report(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    decide = _load_example_decide()
    server = DecisionServer(decide)
    try:
        response = client.post("/api/v1/benchmark/auto", json={
            "system_name": "Example system",
            "decision_url": server.url,
            "max_rounds": 20,
            "algorithm_version": "example-1.0",
        })
    finally:
        server.close()
    assert response.status_code == 200, response.text
    run = response.json()
    assert run["status"] == "finished"
    assert run["stop_reason"] in {"decision_app_done", "all_bins_collected"}
    assert run["contract_version"] == "1.0"
    assert run["adapter"]["name"] == "generic-rest"
    assert run["algorithm_version"] == "example-1.0"
    assert run["random_seed"] == "deterministic-sha256"
    facts = run["simulator_facts"]
    assert facts["bins_collected"] == 1
    assert facts["successful_collections"] == 1
    assert facts["collected_weight_kg"] > 0
    assert facts["commands_accepted"] >= 3
    assert facts["commands_rejected"] == 0
    assert facts["decision_rounds"] == len(server.state["payloads"])
    assert facts["decision_latency_ms"]["count"] == facts["decision_rounds"]
    assert run["evaluator_metrics"]["source"] == "hidden_ground_truth_evaluator_only"
    assert "total_uncollected_waste_kg" in run["evaluator_metrics"]
    assert run["system_reported"]["trust"] == "untrusted_self_reported"
    assert run["system_reported"]["optimization_calls"] >= 1
    assert run["relay_errors"] == []
    assert run["timeline"]

    payloads = server.state["payloads"]
    assert len(payloads) >= 3
    for payload in payloads:
        assert set(payload) == {
            "contract_version", "run_id", "scenario_id", "tick", "sim_time", "world_version",
            "simulator_version", "city", "bins", "trucks", "depots", "observations", "events",
            "constraints",
        }
        assert payload["run_id"] == run["run_id"]
        text = json.dumps(payload).lower()
        for term in ["actual_fill", "actual_sensor_condition", "ground_truth", "report", "evaluator", "predicted_fill", "confidence", "priority"]:
            assert term not in text, term
    on_disk = json.loads((tmp_path / "runs.json").read_text(encoding="utf-8"))
    saved = on_disk[run["run_id"]]
    assert saved["status"] == "finished"
    assert "timeline" in saved


def test_example_decision_app_runs_on_imported_city_without_changes(tmp_path, monkeypatch):
    from tests.integration.test_city_profiles import small_city_bundle

    import shutil

    _app, client = make_app_client(tmp_path, monkeypatch)
    profile_dir = settings.city_profiles_dir / "example_town"
    try:
        imported = client.post("/api/v1/city-profiles/import", json={
            "name": "example_town", "bundle": small_city_bundle(), "overwrite": True,
        })
        assert imported.status_code == 200, imported.text
        assert client.post("/api/v1/city-profiles/example_town/activate").status_code == 200
        decide = _load_example_decide()
        server = DecisionServer(decide)
        try:
            response = client.post("/api/v1/benchmark/auto", json={
                "system_name": "Example on imported city",
                "decision_url": server.url,
                "max_rounds": 20,
            })
        finally:
            server.close()
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)
    assert response.status_code == 200, response.text
    run = response.json()
    assert run["status"] == "finished"
    facts = run["simulator_facts"]
    assert facts["bins_collected"] == 1
    assert facts["successful_collections"] == 1
    assert facts["commands_rejected"] == 0
    assert run["relay_errors"] == []


def test_v1_auto_relay_reports_bad_responses_and_unreachable_app(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    bad = DecisionServer(lambda payload: {"commands": "not-a-list"})
    try:
        response = client.post("/api/v1/benchmark/auto", json={
            "system_name": "Bad app", "decision_url": bad.url, "max_rounds": 3,
        })
    finally:
        bad.close()
    assert response.status_code == 200
    run = response.json()
    assert run["status"] == "finished"
    assert run["stop_reason"] == "relay_error"
    assert any("invalid decision response" in error for error in run["relay_errors"])

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
    unreachable = client.post("/api/v1/benchmark/auto", json={
        "system_name": "Offline app",
        "decision_url": f"http://127.0.0.1:{closed_port}/decide",
        "max_rounds": 2,
    })
    assert unreachable.status_code == 200
    offline_run = unreachable.json()
    assert offline_run["status"] == "finished"
    assert "decision app call failed" in offline_run["relay_errors"][0]


def test_stale_decision_from_app_is_rejected(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)

    def stale_decide(payload):
        return {
            "contract_version": "1.0",
            "run_id": payload["run_id"],
            "scenario_id": payload["scenario_id"],
            "based_on_tick": 0,
            "based_on_world_version": 0,
            "decision_id": f"STALE-{payload['tick']}",
            "done": False,
            "commands": [{
                "command_id": f"STALE-CMD-{payload['tick']}", "type": "DISPATCH_TRUCK",
                "run_id": payload["run_id"], "decision_id": f"STALE-{payload['tick']}",
                "truck_id": "T1", "target_node_id": "N4", "expected_route_version": 0,
                "issued_at_sim_time": payload["sim_time"], "idempotency_key": f"K-{payload['tick']}",
            }],
        }

    server = DecisionServer(stale_decide)
    try:
        response = client.post("/api/v1/benchmark/auto", json={
            "system_name": "Stale app", "decision_url": server.url, "max_rounds": 5,
        })
    finally:
        server.close()
    run = response.json()
    assert run["status"] == "finished"
    assert run["stop_reason"] == "relay_error"
    assert any("STALE_DECISION" in error for error in run["relay_errors"])
    assert run["simulator_facts"]["commands_accepted"] == 1


def test_auto_relay_url_rules(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    ftp = client.post("/api/v1/benchmark/auto", json={
        "system_name": "Bad URL", "decision_url": "ftp://example.com/decide",
    })
    assert ftp.status_code == 422
    monkeypatch.setattr(settings, "deployment_mode", "shared")
    loopback = client.post("/api/v1/benchmark/auto", json={
        "system_name": "Shared mode", "decision_url": "http://127.0.0.1:9100/decide",
    })
    assert loopback.status_code == 422
    assert "LOOPBACK_BLOCKED" in loopback.json()["detail"]


def test_background_auto_start_and_finish(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    decide = _load_example_decide()
    server = DecisionServer(decide)
    try:
        started = client.post("/api/v1/benchmark/auto-start", json={
            "system_name": "Background app", "decision_url": server.url, "max_rounds": 30,
        })
        assert started.status_code == 200
        run_id = started.json()["run_id"]
        deadline = time.time() + 15
        run = None
        while time.time() < deadline:
            run = client.get(f"/api/v1/runs/{run_id}").json()
            if run["status"] != "running":
                break
            time.sleep(0.05)
        assert run is not None and run["status"] == "finished"
        assert run["simulator_facts"]["bins_collected"] == 1
        assert client.get("/api/v1/runs").json()["active_run"] is None
    finally:
        server.close()


def test_separately_running_example_decision_app(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    process = subprocess.Popen(
        [sys.executable, str(ROOT / "examples" / "contract_decision_app.py")],
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ready = False
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", 9100), timeout=0.2):
                    ready = True
                    break
            except OSError:
                time.sleep(0.1)
        assert ready, "example contract decision app did not start on port 9100"
        response = client.post("/api/v1/benchmark/auto", json={
            "system_name": "Separate example app",
            "decision_url": "http://127.0.0.1:9100/decide",
            "max_rounds": 20,
        })
        assert response.status_code == 200, response.text
        run = response.json()
        assert run["status"] == "finished"
        assert run["simulator_facts"]["bins_collected"] == 1
        assert run["stop_reason"] in {"decision_app_done", "all_bins_collected"}
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


def test_export_compare_replay_and_recovery(tmp_path, monkeypatch):
    monkeypatch.setattr(run_store, "RUNS_FILE", tmp_path / "runs.json")
    app = create_app()
    client = TestClient(app)

    first = start_v1_run(client, "Team A", scenario_name="hero")
    tick(client, 2)
    walk_t1_to_b1(client)
    snap = snapshot(client)
    send_decision(client, snap, [make_command(snap, "COLLECT-A", "COLLECT_BIN", bin_id="B1")], decision_id="DEC-A", done=True)
    finished_a = client.post(f"/api/v1/runs/{first['run_id']}/finish").json()
    assert finished_a["status"] == "finished"
    assert finished_a["simulator_facts"]["bins_collected"] == 1

    second = start_v1_run(client, "Team B", scenario_name="hero")
    tick(client, 2)
    finished_b = client.post(f"/api/v1/runs/{second['run_id']}/finish").json()
    assert finished_b["simulator_facts"]["bins_collected"] == 0

    compare = client.post("/api/v1/runs/compare", json={"run_ids": [first["run_id"], second["run_id"]]})
    assert compare.status_code == 200
    body = compare.json()
    assert "score" not in json.dumps(body).lower()
    assert "ranking" not in json.dumps(body).lower()
    metrics = {row["metric"]: row["values"] for row in body["metrics"]}
    assert metrics["bins_collected"][first["run_id"]] == 1
    assert metrics["bins_collected"][second["run_id"]] == 0
    missing = client.post("/api/v1/runs/compare", json={"run_ids": ["RUN-999999"]})
    assert missing.status_code == 404

    export_json = client.get(f"/api/v1/runs/{first['run_id']}/export", params={"format": "json"})
    assert export_json.status_code == 200
    assert export_json.json()["run_id"] == first["run_id"]
    export_csv = client.get(f"/api/v1/runs/{first['run_id']}/export", params={"format": "csv"})
    assert export_csv.status_code == 200
    assert export_csv.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(export_csv.text)))
    assert rows[0] == ["sequence", "event_id", "timestamp", "event_type", "entity_id", "raw_data"]
    assert len(rows) > 1
    assert client.get("/api/v1/runs/RUN-999999/export").status_code == 404

    replay = client.post(f"/api/v1/runs/{first['run_id']}/replay")
    assert replay.status_code == 200
    assert replay.json()["scenario_id"]
    assert replay.json()["scheduled_actions"] >= 5
    tick(client, 2)
    replayed_events = client.get("/api/v1/events").json()
    original_events = [
        event for event in finished_a["timeline"]
        if event["event_type"] in {"WEATHER_CHANGED", "TRAFFIC_CHANGED", "ROAD_BLOCKED", "ACCIDENT", "TRUCK_BREAKDOWN", "COMMAND_INVALIDATED", "BIN_WASTE_DUMPED"}
    ]
    assert [(e["event_type"], e["entity_id"], e["raw_data"]) for e in replayed_events] == [
        (e["event_type"], e["entity_id"], e["raw_data"]) for e in original_events
    ]

    # Recovery: a run left "running" by an old process is marked interrupted on restart.
    third = start_v1_run(client, "Team C")
    fresh_app = create_app()
    fresh_client = TestClient(fresh_app)
    listing = fresh_client.get("/api/v1/runs").json()
    assert listing["active_run"] is None
    recovered = fresh_client.get(f"/api/v1/runs/{third['run_id']}").json()
    assert recovered["status"] == "interrupted"
    assert recovered["stop_reason"] == "interrupted_by_restart"
