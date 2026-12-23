"""Example decision app for the v1 integration contract (POST /decide).

Run from the simulator folder (standard library only):

    .venv314/Scripts/python.exe examples/contract_decision_app.py

Then run a v1 auto test against it, for example:

    curl -X POST http://127.0.0.1:8000/api/v1/benchmark/auto \
      -H "Content-Type: application/json" \
      -d '{"system_name":"Example app","decision_url":"http://127.0.0.1:9100/decide","max_rounds":20}'

or use the dashboard / contract document. The app reads the public snapshot
and returns a standard decision response. It is system-agnostic: it picks the
first available truck, finds the nearest reachable accessible bin with a small
breadth-first search over the public road graph, sends the truck there and
collects one bin. It works on the built-in city and on any imported city
profile with the same code. Replace decide() with your own logic.
"""

import json
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 9100
CONTRACT_VERSION = "1.0"
IMPASSABLE = {"BLOCKED", "WATERLOGGED"}


def _finish(snapshot: dict, decision_id: str, commands: list, done: bool, summary: str) -> dict:
    return {
        "contract_version": CONTRACT_VERSION,
        "run_id": snapshot["run_id"],
        "scenario_id": snapshot.get("scenario_id"),
        "based_on_tick": snapshot["tick"],
        "based_on_world_version": snapshot["world_version"],
        "decision_id": decision_id,
        "done": done,
        "commands": commands,
        "explanation": {"summary": summary},
        "telemetry": {"optimization_calls": 1 if commands else 0},
    }


def _neighbors(snapshot: dict) -> dict:
    """Build a directed adjacency list from the public roads, sorted by road_id."""
    graph = {}
    for road in sorted(snapshot["city"]["roads"], key=lambda r: r["road_id"]):
        if road["road_status"] in IMPASSABLE:
            continue
        graph.setdefault(road["start_node"], []).append(road["end_node"])
        if not road.get("one_way"):
            graph.setdefault(road["end_node"], []).append(road["start_node"])
    return graph


def _nearest_bin(snapshot: dict, start_node: str):
    """Breadth-first search to the closest node with an accessible bin. Returns (bin_id, path) or None."""
    bins_by_node = {}
    for bin_ in sorted(snapshot["bins"], key=lambda b: b["bin_id"]):
        if bin_.get("access_status", "ACCESSIBLE") == "ACCESSIBLE":
            bins_by_node.setdefault(bin_["location"]["node_id"], []).append(bin_["bin_id"])
    graph = _neighbors(snapshot)
    queue = deque([(start_node, [start_node])])
    seen = {start_node}
    while queue:
        node, path = queue.popleft()
        if node in bins_by_node:
            return bins_by_node[node][0], path
        for nxt in graph.get(node, []):
            if nxt not in seen:
                seen.add(nxt)
                queue.append((nxt, path + [nxt]))
    return None


def decide(snapshot: dict) -> dict:
    """Receive a public world snapshot and return a decision response."""
    tick = snapshot["tick"]
    run_id = snapshot["run_id"]
    sim_time = snapshot["sim_time"]
    decision_id = f"DEC-{run_id}-{tick}"
    trucks = sorted(snapshot["trucks"], key=lambda t: t["truck_id"])
    if not trucks:
        return _finish(snapshot, decision_id, [], True, "No trucks in this city.")

    moving = next((t for t in trucks if t["status"] == "MOVING" and len(t.get("remaining_route") or []) > 1), None)
    if moving is None:
        moving = next((t for t in trucks if t["status"] == "AVAILABLE"), None)
    if moving is None:
        return _finish(snapshot, decision_id, [], True, "No truck is available.")

    truck_id = moving["truck_id"]
    here = moving["current_location"]["node_id"]

    def command(index: int, command_type: str, **extra) -> dict:
        return {
            "command_id": f"CMD-{run_id}-{tick}-{index}",
            "type": command_type,
            "run_id": run_id,
            "decision_id": decision_id,
            "truck_id": truck_id,
            "expected_route_version": moving["route_version"],
            "issued_at_sim_time": sim_time,
            "idempotency_key": f"KEY-{run_id}-{tick}-{index}",
            **extra,
        }

    if moving["status"] == "MOVING" and len(moving.get("remaining_route") or []) > 1:
        return _finish(snapshot, decision_id, [command(1, "MOVE_ONE_STEP")], False, "Move one step along the supplied path.")

    local_bin = next(
        (
            b["bin_id"]
            for b in sorted(snapshot["bins"], key=lambda b: b["bin_id"])
            if b["location"]["node_id"] == here and b.get("access_status", "ACCESSIBLE") == "ACCESSIBLE"
        ),
        None,
    )
    if local_bin is not None:
        return _finish(
            snapshot, decision_id,
            [command(1, "COLLECT_BIN", bin_id=local_bin)],
            True, f"Collect bin {local_bin} at the truck's current node.",
        )

    target = _nearest_bin(snapshot, here)
    if target is None:
        return _finish(snapshot, decision_id, [], True, "No accessible bin is reachable.")
    bin_id, path = target
    target_node = path[-1]
    commands = [
        command(1, "DISPATCH_TRUCK", target_node_id=target_node),
        command(2, "SET_ROUTE", route={"stop_ids": [bin_id], "road_node_path": path}),
    ]
    return _finish(snapshot, decision_id, commands, False, f"Send {truck_id} to bin {bin_id} at {target_node}.")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/decide":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            snapshot = json.loads(self.rfile.read(length) or b"{}")
            answer = decide(snapshot)
        except Exception as error:  # bad input: stop the test cleanly
            answer = {"commands": [], "done": True, "error": str(error)}
        data = json.dumps(answer).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"Contract example decision app is running on http://{HOST}:{PORT}/decide (Ctrl+C to stop).")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
