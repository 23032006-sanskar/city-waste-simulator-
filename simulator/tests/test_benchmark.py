"""Tests for benchmark runs, world reset, and the mechanical auto-test relay. Facts only."""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from benchmark import run_store
from main import create_app

FORBIDDEN_KEYS = {"score", "rank", "ranking", "winner", "best", "priority", "confidence", "quality", "optimal"}


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(run_store, "RUNS_FILE", tmp_path / "runs.json")

    def _make():
        return TestClient(create_app())

    return _make


@pytest.fixture
def client(make_client):
    return make_client()


@pytest.fixture
def decision_server():
    state = {"payloads": [], "answers": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            state["payloads"].append(json.loads(self.rfile.read(length) or b"null"))
            answer = state["answers"].pop(0) if state["answers"] else {"commands": [], "done": True}
            data = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state["url"] = f"http://127.0.0.1:{server.server_address[1]}/decide"
    yield state
    server.shutdown()
    server.server_close()


ROUTE_T1_TO_B1 = ["N10", "N11", "N9", "N7", "N1", "N2"]


def _walk_t1_to_b1(client):
    assert client.post("/dispatch", json={"truck_id": "T1", "target_node_id": "N2"}).status_code == 200
    assert client.post("/route", json={"truck_id": "T1", "path": ROUTE_T1_TO_B1}).status_code == 200
    for _ in ROUTE_T1_TO_B1[1:]:
        assert client.post("/move", json={"truck_id": "T1"}).status_code == 200
    collect = client.post("/collect", json={"truck_id": "T1", "bin_id": "B1"})
    assert collect.status_code == 200
    assert collect.json()["collected_weight_kg"] > 0


def test_reset_returns_world_to_clean_start(client):
    client.post("/simulation/tick")
    client.post("/controls/event", json={"action": "block_road", "params": {"road_id": "R1", "reason": "FLOODING"}})
    assert client.get("/city/state").json()["clock"]["tick_number"] == 1
    assert client.get("/events").json()

    response = client.post("/simulation/reset")
    assert response.status_code == 200
    assert response.json() == {"status": "reset"}

    city = client.get("/city/state").json()
    assert city["clock"]["tick_number"] == 0
    assert city["weather"] == "CLEAR"
    assert all(road["road_status"] == "OPEN" for road in city["roads"])
    assert client.get("/events").json() == []
    assert client.get("/observations").json() == []
    assert all(truck["status"] == "AVAILABLE" for truck in client.get("/trucks").json())
    assert all(bin_["last_observation_time"] is None for bin_ in client.get("/bins").json())
    assert client.get("/scenarios/current").json() == {"scenario": None}


def test_start_finish_run_records_factual_metrics(client):
    start = client.post("/runs/start", json={"system_name": "  Team Alpha  ", "scenario_name": "hero"})
    assert start.status_code == 200
    run = start.json()
    assert run["run_id"] == "RUN-000001"
    assert run["system_name"] == "Team Alpha"
    assert run["status"] == "running"
    assert run["scenario"] == "hero"
    assert run["scenario_id"] == client.get("/scenarios/current").json()["scenario"]["id"]

    # A second run cannot start while this one is active.
    assert client.post("/runs/start", json={"system_name": "Other"}).status_code == 409

    # One rejected command, then two ticks (runs the hero scenario's 5 actions),
    # then a full dispatch-route-move-collect cycle.
    assert client.post("/collect", json={"truck_id": "T1", "bin_id": "B1"}).status_code == 409
    client.post("/simulation/tick")
    client.post("/simulation/tick")
    _walk_t1_to_b1(client)

    finish = client.post(f"/runs/{run['run_id']}/finish")
    assert finish.status_code == 200
    done = finish.json()
    assert done["status"] == "finished"
    assert done["wall_seconds"] >= 0
    assert done["start_tick"] == 0 and done["end_tick"] == 2
    assert done["sim_ticks_advanced"] == 2
    assert done["sim_minutes_elapsed"] == 10
    assert done["sim_start_time"] == "2026-08-17T08:00:00"
    assert done["sim_end_time"] == "2026-08-17T08:10:00"
    assert done["scenario_actions_executed"] == 5
    assert done["observations"] > 0
    assert done["commands_received"] == 9
    assert done["commands_accepted"] == 8
    assert done["commands_rejected"] == 1
    assert done["successful_collections"] == 1
    assert done["collected_weight_kg"] > 0
    assert "COLLECT_COMPLETED" in done["events_by_type"]
    assert set(done).isdisjoint(FORBIDDEN_KEYS)

    listing = client.get("/runs").json()
    assert listing["active_run"] is None
    assert [item["run_id"] for item in listing["runs"]] == ["RUN-000001"]
    assert client.get(f"/runs/{run['run_id']}").json()["system_name"] == "Team Alpha"

    # Cannot finish twice, delete unknown, finish unknown.
    assert client.post(f"/runs/{run['run_id']}/finish").status_code == 409
    assert client.post("/runs/RUN-999999/finish").status_code == 404
    assert client.get("/runs/RUN-999999").status_code == 404


def test_start_run_validation_leaves_world_untouched(client):
    client.post("/simulation/tick")
    missing = client.post("/runs/start", json={"system_name": "Team", "scenario_name": "no_such_scenario"})
    assert missing.status_code == 404
    assert client.get("/city/state").json()["clock"]["tick_number"] == 1
    assert client.get("/runs").json() == {"active_run": None, "runs": []}

    bad_name = client.post("/runs/start", json={"system_name": "   "})
    assert bad_name.status_code == 422


def test_runs_persist_across_app_instances(make_client):
    first = make_client()
    run = first.post("/runs/start", json={"system_name": "Team One"}).json()
    first.post("/runs/start", json={"system_name": "ignored"})  # 409, ignored
    first.post(f"/runs/{run['run_id']}/finish")

    second = make_client()
    listing = second.get("/runs").json()
    assert listing["active_run"] is None
    assert [item["run_id"] for item in listing["runs"]] == ["RUN-000001"]
    next_run = second.post("/runs/start", json={"system_name": "Team Two"}).json()
    assert next_run["run_id"] == "RUN-000002"


def test_delete_run_rules(client):
    run = client.post("/runs/start", json={"system_name": "Team"}).json()
    assert client.delete(f"/runs/{run['run_id']}").status_code == 409

    client.post(f"/runs/{run['run_id']}/finish")
    assert client.delete(f"/runs/{run['run_id']}").json() == {"deleted": run["run_id"]}
    assert client.get(f"/runs/{run['run_id']}").status_code == 404
    assert client.delete(f"/runs/{run['run_id']}").status_code == 404


def test_auto_run_relays_commands_and_times_run(client, decision_server):
    decision_server["answers"] = [
        {"commands": [
            {"path": "/dispatch", "body": {"truck_id": "T1", "target_node_id": "N2"}},
            {"path": "/route", "body": {"truck_id": "T1", "path": ROUTE_T1_TO_B1}},
        ]},
        {"commands": [], "done": True},
    ]

    response = client.post("/benchmark/auto-run", json={
        "system_name": "Team Auto",
        "decision_url": decision_server["url"],
        "max_rounds": 5,
    })

    assert response.status_code == 200
    run = response.json()
    assert run["status"] == "finished"
    assert run["scenario"] is None and run["scenario_id"] is None
    assert run["start_tick"] == 0 and run["end_tick"] == 1
    assert run["sim_ticks_advanced"] == 1
    assert run["commands_accepted"] == 2
    assert run["wall_seconds"] >= 0
    assert "relay_errors" not in run
    assert set(run).isdisjoint(FORBIDDEN_KEYS)
    assert client.get("/runs").json()["active_run"] is None

    payloads = decision_server["payloads"]
    assert len(payloads) == 2
    assert set(payloads[0]) == {
        "tick", "sim_datetime", "city", "bins", "trucks", "observations", "events", "report",
    }
    assert payloads[0]["tick"] == 0
    assert payloads[1]["tick"] == 1
    # The decision app gets public facts only -- never hidden ground truth.
    serialized = json.dumps(payloads[0])
    assert "actual_fill" not in serialized
    assert "ground_truth" not in serialized
    assert payloads[0]["trucks"][0]["status"] == "AVAILABLE"
    assert payloads[1]["trucks"][0]["status"] == "MOVING"


def test_auto_run_records_bad_decision_app_errors(client, decision_server):
    decision_server["answers"] = [
        {"commands": [{"path": "/not-a-command", "body": {}}]},
        {"commands": "not-a-list"},
    ]

    run = client.post("/benchmark/auto-run", json={
        "system_name": "Broken App",
        "decision_url": decision_server["url"],
        "max_rounds": 5,
    }).json()

    assert run["status"] == "finished"
    assert run["end_tick"] == 1
    assert any("unsupported command path" in error for error in run["relay_errors"])
    assert any("'commands' must be a list" in error for error in run["relay_errors"])


def test_auto_run_unreachable_app_finishes_with_error(client):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]

    response = client.post("/benchmark/auto-run", json={
        "system_name": "Offline App",
        "decision_url": f"http://127.0.0.1:{closed_port}/decide",
        "max_rounds": 3,
    })

    assert response.status_code == 200
    run = response.json()
    assert run["status"] == "finished"
    assert run["end_tick"] == 0
    assert "decision app call failed" in run["relay_errors"][0]
    assert client.get("/runs").json()["active_run"] is None


def test_auto_run_validates_url_and_active_run(client):
    bad_url = client.post("/benchmark/auto-run", json={
        "system_name": "Team", "decision_url": "ftp://example.com/decide",
    })
    assert bad_url.status_code == 422

    run = client.post("/runs/start", json={"system_name": "Manual Team"}).json()
    conflict = client.post("/benchmark/auto-run", json={
        "system_name": "Team", "decision_url": "http://127.0.0.1:1/decide",
    })
    assert conflict.status_code == 409
    assert client.get("/runs").json()["active_run"]["run_id"] == run["run_id"]
