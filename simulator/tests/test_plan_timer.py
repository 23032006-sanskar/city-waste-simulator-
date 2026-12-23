"""Tests for multi-scenario plans, bin events, the start/stop timer, and auto-stop when all bins are taken."""
import json
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from benchmark import run_store
from config.settings import settings
from main import create_app

FORBIDDEN_KEYS = {"score", "rank", "ranking", "winner", "best", "priority", "confidence", "quality", "optimal"}
TOTAL_BINS = len(settings.load_bins_trucks_config()["bins"])


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(run_store, "RUNS_FILE", tmp_path / "runs.json")

    def _make():
        return TestClient(create_app())

    return _make


@pytest.fixture
def client(make_client):
    return make_client()


class _Server:
    def __init__(self, decide):
        state = {"decide": decide, "calls": 0}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                facts = json.loads(self.rfile.read(length) or b"{}")
                state["calls"] += 1
                try:
                    answer = state["decide"](facts)
                except Exception as error:  # bad test input: stop cleanly
                    answer = {"commands": [], "done": True, "error": str(error)}
                data = json.dumps(answer).encode()
                self.send_response(200)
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


@pytest.fixture
def serve():
    servers = []

    def _serve(decide):
        server = _Server(decide)
        servers.append(server)
        return server

    yield _serve
    for server in servers:
        server.close()


def _wait_finished(client, run_id, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = client.get(f"/runs/{run_id}").json()
        if run["status"] == "finished":
            return run
        time.sleep(0.05)
    raise AssertionError("run did not finish in time")


def _roads_from_facts(facts):
    return facts["city"]["roads"]


def _shortest_path(roads, start, goal):
    adjacency = {}
    for road in roads:
        if road["road_status"] == "BLOCKED":
            continue
        adjacency.setdefault(road["start_node"], []).append(road["end_node"])
        adjacency.setdefault(road["end_node"], []).append(road["start_node"])
    previous = {start: None}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if node == goal:
            break
        for nxt in sorted(adjacency.get(node, [])):
            if nxt not in previous:
                previous[nxt] = node
                queue.append(nxt)
    if goal not in previous:
        return None
    path = []
    current = goal
    while current is not None:
        path.append(current)
        current = previous[current]
    return list(reversed(path))


def _assign_bins_to_trucks(trucks, bins):
    """Static worst-case packing: each bin's full capacity fits in its truck."""
    ordered_trucks = sorted(trucks, key=lambda t: (-float(t["capacity_kg"]), t["truck_id"]))
    remaining = {t["truck_id"]: float(t["capacity_kg"]) for t in trucks}
    assignment = {t["truck_id"]: [] for t in trucks}
    for bin_ in sorted(bins, key=lambda b: (-float(b["capacity_kg"]), b["bin_id"])):
        needed = float(bin_["capacity_kg"])
        chosen = next((t for t in ordered_trucks if remaining[t["truck_id"]] >= needed), None)
        if chosen is None:
            raise RuntimeError("fleet capacity cannot cover all bins")
        assignment[chosen["truck_id"]].append(bin_)
        remaining[chosen["truck_id"]] -= needed
    return assignment


def _decide_collect_all(facts):
    """A test decision app: use the fleet to collect every bin in the city."""
    trucks = facts["trucks"]
    bins = facts["bins"]
    collected = {
        e["raw_data"].get("bin_id")
        for e in facts["events"]
        if e["event_type"] == "COLLECT_COMPLETED"
    }
    remaining = {b["bin_id"] for b in bins if b["bin_id"] not in collected}
    if not remaining:
        return {"commands": [], "done": True}
    assignment = _assign_bins_to_trucks(trucks, bins)
    roads = _roads_from_facts(facts)
    commands = []
    for truck in trucks:
        tid = truck["truck_id"]
        assigned = [b for b in assignment[tid] if b["bin_id"] in remaining]
        if not assigned:
            continue
        here = truck["current_location"]["node_id"]
        at_node = [b for b in assigned if b["location"]["node_id"] == here]
        if at_node:
            commands.extend(
                {"path": "/collect", "body": {"truck_id": tid, "bin_id": b["bin_id"]}}
                for b in at_node
            )
            continue
        if truck["status"] == "MOVING":
            commands.append({"path": "/move", "body": {"truck_id": tid}})
            continue
        if truck["status"] != "AVAILABLE":
            continue
        target_nodes = sorted({b["location"]["node_id"] for b in assigned})
        best = None
        for node in target_nodes:
            path = _shortest_path(roads, here, node)
            if path is not None and (best is None or len(path) < len(best)):
                best = path
        if best is None:
            continue
        commands.append({"path": "/dispatch", "body": {"truck_id": tid, "target_node_id": best[-1]}})
        commands.append({"path": "/route", "body": {"truck_id": tid, "path": best}})
    if not commands:
        return {"commands": [], "done": True}
    return {"commands": commands}


def test_bin_waste_event_changes_world_and_emits_raw_event(client):
    app = client.app
    before_kg = app.state.ground_truth_store.get_bin_ground_truth("B1").actual_fill_kg
    response = client.post("/controls/event", json={
        "action": "bin_waste_dump",
        "params": {"bin_id": "B1", "added_kg": 100, "reason": "ILLEGAL_DUMP"},
    })
    assert response.status_code == 200
    assert response.json()["event_type"] == "BIN_WASTE_DUMPED"
    assert app.state.ground_truth_store.get_bin_ground_truth("B1").actual_fill_kg == before_kg + 100

    events = client.get("/events").json()
    assert events[-1]["entity_id"] == "B1"
    assert events[-1]["raw_data"] == {"bin_id": "B1", "added_kg": 100.0, "reason": "ILLEGAL_DUMP"}
    text = client.get("/events").text.lower()
    assert "actual_fill" not in text
    assert "ground_truth" not in text

    # The bin's hidden fill is capped at capacity and never shown by the event.
    client.post("/controls/event", json={"action": "bin_waste_dump", "params": {"bin_id": "B1", "added_kg": 99999}})
    assert app.state.ground_truth_store.get_bin_ground_truth("B1").actual_fill_kg == 300


def test_plan_combines_many_scenarios_and_custom_events(client):
    response = client.post("/runs/start", json={
        "system_name": "Plan Team",
        "scenario_names": ["monsoon", "festival"],
        "events": [
            {"tick": 1, "action": "bin_waste_dump", "params": {"bin_id": "B2", "added_kg": 150}},
            {"tick": 2, "action": "block_road", "params": {"road_id": "R1", "reason": "TEST"}},
            {"tick": 3, "action": "accident", "params": {"road_id": "R2", "description": "PLAN"}},
        ],
    })
    assert response.status_code == 200
    run = response.json()
    assert run["scenario"] is None
    assert run["scenario_names"] == ["monsoon", "festival"]
    assert run["custom_events"] == 3
    assert run["scenario_id"].startswith("combined-monsoon-festival")
    assert run["status"] == "running"

    client.post("/simulation/tick")
    types = [e["event_type"] for e in client.get("/events").json()]
    assert types == ["WEATHER_CHANGED", "TRAFFIC_CHANGED", "WEATHER_CHANGED", "BIN_WASTE_DUMPED"]
    assert client.get("/city/state").json()["weather"] == "FESTIVAL_CLEAR"

    client.post("/simulation/tick")
    client.post("/simulation/tick")
    events = client.get("/events").json()
    roads = {r["road_id"]: r for r in client.get("/city/state").json()["roads"]}
    assert roads["R14"]["road_status"] == "BLOCKED"  # from monsoon
    assert roads["R1"]["road_status"] == "BLOCKED"  # custom event
    assert any(e["event_type"] == "ACCIDENT" and e["entity_id"] == "R2" for e in events)

    finished = client.post(f"/runs/{run['run_id']}/finish").json()
    assert finished["scenario_actions_executed"] == 7
    assert finished["bins_collected"] == 0
    assert finished["total_bins"] == TOTAL_BINS
    assert finished["stop_reason"] == "manual_stop"
    assert set(finished).isdisjoint(FORBIDDEN_KEYS)


def test_single_scenario_and_custom_only_plans(client):
    single = client.post("/runs/start", json={
        "system_name": "One", "scenario_names": ["hero"],
    }).json()
    assert single["scenario"] == "hero"
    assert single["scenario_names"] == ["hero"]
    assert single["scenario_id"] == client.get("/scenarios/current").json()["scenario"]["id"]
    client.post(f"/runs/{single['run_id']}/finish")

    custom = client.post("/runs/start", json={
        "system_name": "Two",
        "events": [{"tick": 1, "action": "weather_change", "params": {"weather": "RAIN"}}],
    }).json()
    assert custom["scenario"] is None
    assert custom["scenario_names"] == []
    assert custom["scenario_id"] == "custom-plan"
    client.post("/simulation/tick")
    assert client.get("/city/state").json()["weather"] == "RAIN"


def test_run_record_keeps_full_plan_and_can_be_repeated(client):
    plan_events = [
        {"tick": 1, "action": "bin_waste_dump", "params": {"bin_id": "B2", "added_kg": 150}},
        {"tick": 2, "action": "block_road", "params": {"road_id": "R1", "reason": "TEST"}},
    ]
    run = client.post("/runs/start", json={
        "system_name": "Plan Keeper",
        "scenario_names": ["monsoon", "festival"],
        "events": plan_events,
    }).json()
    assert run["plan"] == {"scenarios": ["monsoon", "festival"], "events": plan_events}
    finished = client.post(f"/runs/{run['run_id']}/finish").json()
    assert finished["plan"] == run["plan"]
    assert finished["scenario_actions_executed"] == 0

    stored = client.get(f"/runs/{run['run_id']}").json()
    assert stored["plan"] == {"scenarios": ["monsoon", "festival"], "events": plan_events}

    # Repeat the saved plan exactly.
    again = client.post("/runs/start", json={
        "system_name": "Plan Keeper",
        "scenario_names": stored["plan"]["scenarios"],
        "events": stored["plan"]["events"],
    })
    assert again.status_code == 200
    repeat = again.json()
    assert repeat["plan"] == stored["plan"]
    assert repeat["scenario_id"] == stored["scenario_id"]
    client.post("/simulation/tick")
    client.post("/simulation/tick")
    events = client.get("/events").json()
    assert [e["event_type"] for e in events] == [
        "WEATHER_CHANGED", "TRAFFIC_CHANGED", "WEATHER_CHANGED", "BIN_WASTE_DUMPED",
        "ROAD_BLOCKED", "ROAD_BLOCKED",
    ]
    repeat_done = client.post(f"/runs/{repeat['run_id']}/finish").json()
    assert repeat_done["scenario_actions_executed"] == 6

    empty = client.post("/runs/start", json={"system_name": "Empty"}).json()
    assert empty["plan"] == {"scenarios": [], "events": []}
    client.post(f"/runs/{empty['run_id']}/finish")


def test_reset_world_is_blocked_while_a_test_is_running(client, serve):
    run = client.post("/runs/start", json={"system_name": "Busy"}).json()
    client.post("/simulation/tick")
    blocked = client.post("/simulation/reset")
    assert blocked.status_code == 409
    assert "Stop the timer first" in blocked.json()["detail"]
    assert client.get("/city/state").json()["clock"]["tick_number"] == 1
    assert client.get(f"/runs/{run['run_id']}").json()["status"] == "running"

    client.post(f"/runs/{run['run_id']}/finish")
    assert client.post("/simulation/reset").status_code == 200
    assert client.get("/city/state").json()["clock"]["tick_number"] == 0

    slow = serve(lambda facts: {"commands": [], "done": False})
    auto = client.post("/runs/start-auto", json={
        "system_name": "Busy Auto", "decision_url": slow.url,
        "round_delay_ms": 5000, "max_rounds": 50,
    }).json()
    assert client.post("/simulation/reset").status_code == 409
    assert client.post(f"/runs/{auto['run_id']}/finish").status_code == 200
    assert client.post("/simulation/reset").status_code == 200


def test_bad_plan_is_rejected_and_world_is_untouched(client):
    client.post("/simulation/tick")
    cases = [
        ({"events": [{"tick": 1, "action": "reroute_truck", "params": {}}]}, 422),
        ({"events": [{"tick": 1, "action": "bin_waste_dump", "params": {"bin_id": "B999", "added_kg": 10}}]}, 422),
        ({"events": [{"tick": 1, "action": "bin_waste_dump", "params": {"bin_id": "B1", "added_kg": 0}}]}, 422),
        ({"events": [{"tick": 0, "action": "weather_change", "params": {"weather": "RAIN"}}]}, 422),
        ({"scenario_names": ["no_such_scenario"]}, 404),
    ]
    for extra, expected in cases:
        response = client.post("/runs/start", json={"system_name": "Bad", **extra})
        assert response.status_code == expected
    assert client.get("/city/state").json()["clock"]["tick_number"] == 1
    assert client.get("/runs").json() == {"active_run": None, "runs": []}


def test_background_auto_run_stops_when_all_bins_are_taken(client, serve):
    server = serve(_decide_collect_all)
    start = client.post("/runs/start-auto", json={
        "system_name": "Collector",
        "decision_url": server.url,
        "scenario_names": ["normal_monday"],
        "max_rounds": 800,
        "round_delay_ms": 0,
    })
    assert start.status_code == 200
    run = start.json()
    assert run["status"] == "running"
    assert run["scenario_names"] == ["normal_monday"]

    done = _wait_finished(client, run["run_id"])
    assert done["status"] == "finished"
    assert done["stop_reason"] == "all_bins_collected"
    assert done["bins_collected"] == TOTAL_BINS
    assert done["total_bins"] == TOTAL_BINS
    assert done["successful_collections"] >= TOTAL_BINS
    assert done["commands_accepted"] > 0
    assert done["wall_seconds"] >= 0
    assert set(done).isdisjoint(FORBIDDEN_KEYS)
    assert client.get("/runs").json()["active_run"] is None
    assert client.get("/runs/active/progress").json() == {"active": None}


def test_background_auto_run_stops_on_done_and_on_manual_stop(client, serve):
    done_server = serve(lambda facts: {"commands": [], "done": True})
    run = client.post("/runs/start-auto", json={
        "system_name": "Quick", "decision_url": done_server.url, "max_rounds": 20,
    }).json()
    finished = _wait_finished(client, run["run_id"])
    assert finished["stop_reason"] == "decision_app_done"
    assert finished["bins_collected"] == 0
    assert finished["total_bins"] == TOTAL_BINS

    def slow_moves(facts):
        time.sleep(0.05)
        return {"commands": [{"path": "/dispatch", "body": {"truck_id": "T1", "target_node_id": "N2"}},
                             {"path": "/route", "body": {"truck_id": "T1", "path": ["N10", "N11", "N9", "N7", "N1", "N2"]}}]}

    slow = serve(slow_moves)
    run = client.post("/runs/start-auto", json={
        "system_name": "Stopper", "decision_url": slow.url,
        "round_delay_ms": 100, "max_rounds": 500,
    }).json()
    deadline = time.time() + 5
    while time.time() < deadline:
        progress = client.get("/runs/active/progress").json()["active"]
        if progress and progress.get("end_tick", 0) >= 1:
            break
        time.sleep(0.05)

    stopped = client.post(f"/runs/{run['run_id']}/finish")
    assert stopped.status_code == 200
    body = stopped.json()
    assert body["status"] == "finished"
    assert body["stop_reason"] == "manual_stop"
    end_tick = body["end_tick"]

    time.sleep(0.4)
    again = client.get(f"/runs/{run['run_id']}").json()
    assert again["status"] == "finished"
    assert again["end_tick"] == end_tick
    assert client.get("/runs").json()["active_run"] is None
    # The run stays finished; finishing a second time is refused.
    assert client.post(f"/runs/{run['run_id']}/finish").status_code == 409


def _collect_all_with_fleet(client):
    """Collect every bin with the fleet using ordinary public API calls."""
    while True:
        bins = client.get("/bins").json()
        collected = {
            e["raw_data"].get("bin_id") for e in client.get("/events").json()
            if e["event_type"] == "COLLECT_COMPLETED"
        }
        remaining = {b["bin_id"] for b in bins if b["bin_id"] not in collected}
        if not remaining:
            return
        trucks = client.get("/trucks").json()
        roads = client.get("/city/state").json()["roads"]
        assignment = _assign_bins_to_trucks(trucks, bins)
        progressed = False
        for truck in trucks:
            tid = truck["truck_id"]
            assigned = [b for b in assignment[tid] if b["bin_id"] in remaining]
            if not assigned:
                continue
            truck = next(t for t in client.get("/trucks").json() if t["truck_id"] == tid)
            here = truck["current_location"]["node_id"]
            at_node = [b for b in assigned if b["location"]["node_id"] == here]
            if at_node:
                for bin_ in at_node:
                    resp = client.post("/collect", json={"truck_id": tid, "bin_id": bin_["bin_id"]})
                    assert resp.status_code == 200, resp.text
                    remaining.discard(bin_["bin_id"])
                progressed = True
                continue
            if truck["status"] != "AVAILABLE":
                continue
            target_nodes = sorted({b["location"]["node_id"] for b in assigned})
            paths = [(p, n) for n in target_nodes if (p := _shortest_path(roads, here, n)) is not None]
            if not paths:
                continue
            path = min(paths, key=lambda item: len(item[0]))[0]
            assert client.post("/dispatch", json={"truck_id": tid, "target_node_id": path[-1]}).status_code == 200
            assert client.post("/route", json={"truck_id": tid, "path": path}).status_code == 200
            for _ in path[1:]:
                assert client.post("/move", json={"truck_id": tid}).status_code == 200
            for bin_ in [b for b in assigned if b["location"]["node_id"] == path[-1]]:
                resp = client.post("/collect", json={"truck_id": tid, "bin_id": bin_["bin_id"]})
                assert resp.status_code == 200, resp.text
                remaining.discard(bin_["bin_id"])
            progressed = True
        if not progressed:
            raise AssertionError("no progress while collecting all bins")


def test_add_scenario_and_event_while_a_test_runs(client):
    run = client.post("/runs/start", json={"system_name": "Live Team"}).json()
    client.post("/simulation/tick")
    assert client.get("/city/state").json()["clock"]["tick_number"] == 1

    added_scn = client.post("/runs/active/scenario", json={"scenario_name": "monsoon"})
    assert added_scn.status_code == 200
    body = added_scn.json()
    assert body["scenario_names"] == ["monsoon"]
    assert body["plan"]["scenarios"] == ["monsoon"]
    assert body["live_additions"][0]["kind"] == "scenario"
    assert body["live_additions"][0]["at_tick"] == 2

    event = {"tick": 3, "action": "block_road", "params": {"road_id": "R1", "reason": "LIVE"}}
    added_evt = client.post("/runs/active/event", json={"action": "block_road", "params": {"road_id": "R1", "reason": "LIVE"}, "tick": 3})
    assert added_evt.status_code == 200
    body = added_evt.json()
    assert body["custom_events"] == 1
    assert body["plan"]["events"] == [event]
    assert body["live_additions"][-1] == {"kind": "event", **event}

    client.post("/simulation/tick")  # tick 2: monsoon action 1 (heavy rain)
    assert client.get("/city/state").json()["weather"] == "HEAVY_RAIN"
    client.post("/simulation/tick")  # tick 3: monsoon closes R14 and the live event closes R1
    roads = {r["road_id"]: r for r in client.get("/city/state").json()["roads"]}
    assert roads["R14"]["road_status"] == "BLOCKED"
    assert roads["R1"]["road_status"] == "BLOCKED"

    done = client.post(f"/runs/{run['run_id']}/finish").json()
    assert done["scenario_actions_executed"] == 3
    assert done["plan"]["scenarios"] == ["monsoon"]
    assert done["plan"]["events"] == [event]
    assert len(done["live_additions"]) == 2
    assert set(done).isdisjoint(FORBIDDEN_KEYS)


def test_live_add_needs_a_running_test_and_a_valid_event(client):
    idle_evt = client.post("/runs/active/event", json={"action": "weather_change", "params": {"weather": "RAIN"}})
    assert idle_evt.status_code == 409
    idle_scn = client.post("/runs/active/scenario", json={"scenario_name": "monsoon"})
    assert idle_scn.status_code == 409

    run = client.post("/runs/start", json={"system_name": "Live Bad"}).json()
    assert client.post("/runs/active/event", json={"action": "reroute", "params": {}}).status_code == 422
    assert client.post("/runs/active/scenario", json={"scenario_name": "no_such"}).status_code == 404

    client.post("/simulation/tick")
    client.post("/simulation/tick")
    res = client.post("/runs/active/event", json={"action": "weather_change", "params": {"weather": "RAIN"}, "tick": 1})
    assert res.status_code == 200
    assert res.json()["live_additions"][-1]["tick"] == 3  # old step -> next step
    client.post("/simulation/tick")
    assert client.get("/city/state").json()["weather"] == "RAIN"
    client.post(f"/runs/{run['run_id']}/finish")


def test_manual_run_auto_stops_when_all_bins_are_taken(client):
    run = client.post("/runs/start", json={"system_name": "Manual Team"}).json()
    assert run["status"] == "running"

    _collect_all_with_fleet(client)

    done = client.get(f"/runs/{run['run_id']}").json()
    assert done["status"] == "finished"
    assert done["stop_reason"] == "all_bins_collected"
    assert done["bins_collected"] == TOTAL_BINS
    assert done["total_bins"] == TOTAL_BINS
    assert done["successful_collections"] == TOTAL_BINS
    assert done["collected_weight_kg"] > 0
    assert set(done).isdisjoint(FORBIDDEN_KEYS)
    assert client.get("/runs").json()["active_run"] is None
