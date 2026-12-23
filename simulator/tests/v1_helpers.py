"""Shared helpers for the v1 contract tests."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient

from benchmark import run_store
from main import create_app


class DecisionServer:
    """Tiny local decision endpoint that records every snapshot it receives."""

    def __init__(self, decide, status=200, raw_body=None):
        state = {"decide": decide, "payloads": [], "calls": 0, "status": status, "raw_body": raw_body}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"null")
                state["payloads"].append(payload)
                state["calls"] += 1
                if state["raw_body"] is not None:
                    data = state["raw_body"]
                else:
                    try:
                        answer = state["decide"](payload)
                    except Exception as error:
                        answer = {"error": str(error)}
                    data = json.dumps(answer).encode("utf-8")
                self.send_response(state["status"])
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.state = state
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/decide"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def make_app_client(tmp_path, monkeypatch):
    monkeypatch.setattr(run_store, "RUNS_FILE", tmp_path / "runs.json")
    app = create_app()
    return app, TestClient(app)


def snapshot(client):
    response = client.get("/api/v1/world/snapshot")
    assert response.status_code == 200
    return response.json()


def start_v1_run(client, system_name="Test system", **extra):
    response = client.post("/api/v1/runs", json={"system_name": system_name, **extra})
    assert response.status_code == 200, response.text
    return response.json()


def make_command(
    snap,
    command_id,
    type_,
    *,
    decision_id="__DECISION__",
    truck_id="T1",
    expected_route_version=None,
    idempotency_key=None,
    **extra,
):
    truck = next((t for t in snap["trucks"] if t["truck_id"] == truck_id), None)
    if expected_route_version is None:
        expected_route_version = truck["route_version"] if truck is not None else 0
    return {
        "command_id": command_id,
        "type": type_,
        "run_id": snap["run_id"],
        "decision_id": decision_id,
        "truck_id": truck_id,
        "expected_route_version": expected_route_version,
        "issued_at_sim_time": snap["sim_time"],
        "idempotency_key": idempotency_key or f"KEY-{command_id}",
        **extra,
    }


def make_decision(
    snap,
    commands,
    *,
    decision_id="DEC-1",
    done=False,
    based_on_tick=None,
    based_on_world_version=None,
    run_id=None,
    contract_version="1.0",
):
    aligned = []
    for command in commands:
        item = dict(command)
        if item.get("decision_id") == "__DECISION__":
            item["decision_id"] = decision_id
        aligned.append(item)
    return {
        "contract_version": contract_version,
        "run_id": run_id or snap["run_id"],
        "scenario_id": snap.get("scenario_id"),
        "based_on_tick": snap["tick"] if based_on_tick is None else based_on_tick,
        "based_on_world_version": (
            snap["world_version"] if based_on_world_version is None else based_on_world_version
        ),
        "decision_id": decision_id,
        "done": done,
        "commands": aligned,
        "explanation": {"summary": "test decision"},
    }


def send_decision(client, snap, commands, **kwargs):
    return client.post("/api/v1/commands", json=make_decision(snap, commands, **kwargs))


def tick(client, count=1):
    for _ in range(count):
        response = client.post("/api/v1/simulation/tick")
        assert response.status_code == 200, response.text


PATH_T1_TO_B1 = ["N10", "N11", "N9", "N7", "N1", "N2"]


def walk_t1_to_b1(client):
    """Use the contract to dispatch + route T1 to N2 and move to the last edge."""
    snap = snapshot(client)
    result = send_decision(
        client, snap,
        [
            make_command(snap, "WALK-DISPATCH", "DISPATCH_TRUCK", target_node_id="N2"),
            make_command(
                snap, "WALK-ROUTE", "SET_ROUTE",
                route={"stop_ids": ["B1"], "road_node_path": PATH_T1_TO_B1},
            ),
        ],
        decision_id="WALK-1",
    )
    assert result.status_code == 200, result.text
    while True:
        snap = snapshot(client)
        truck = next(t for t in snap["trucks"] if t["truck_id"] == "T1")
        if truck["status"] == "AVAILABLE":
            break
        move_result = send_decision(
            client, snap,
            [make_command(snap, f"WALK-MOVE-{snap['tick']}-{truck['current_location']['node_id']}", "MOVE_ONE_STEP")],
            decision_id=f"WALK-MOVE-{snap['tick']}-{truck['current_location']['node_id']}",
        )
        assert move_result.status_code == 200, move_result.text
        tick(client)
    return snap


def forbidden_text_terms():
    return [
        "actual_fill", "actual_sensor_condition", "actual_fill_rate", "ground_truth",
        "evaluator", "report", "\"score\"", "ranking", "\"winner\"", "predicted_fill",
        "estimated_fill", "confidence", "priority", "\"risk\"", "candidate_bins",
        "optimized_route", "future_events", "scenario_schedule",
    ]
