"""Adapter: use the RuteHijau optimizer (GitHub) as a simulator decision app.

RuteHijau is a separate open-source waste-collection route optimizer:
https://github.com/robotjaol/rute-hijau (MIT license, FastAPI + OR-Tools).

Step 1 - start the RuteHijau engine (Python 3.12):

    git clone https://github.com/robotjaol/rute-hijau.git
    cd rute-hijau
    py -3.12 -m venv .venv
    .venv\\Scripts\\python.exe -m pip install -r engine\\requirements.txt
    .venv\\Scripts\\python.exe -m uvicorn engine.app:app --host 127.0.0.1 --port 9200

Step 2 - start this adapter from the simulator folder:

    .venv314\\Scripts\\python.exe examples\\rute_hijau_decision_app.py

Step 3 - dashboard Simple view -> Step 3 -> Auto -> decision URL
http://127.0.0.1:9000/decide -> Start timer. Use a clean plan (no scenarios,
no closed roads) and set the simulator relay timeout to at least 20 seconds
(SIM_RELAY_TIMEOUT_SECONDS=20), because one optimizer call takes about 8 s.

What it does each time the truck is free:
1. Reads the public facts (bins, latest sensor readings, roads, truck).
2. Selects the neediest bins that fit the truck.
3. Calls the RuteHijau engine POST /api/optimize to order those bins.
4. Finds a road path to the first stop and sends /dispatch, /route.
5. Moves one road at a time with /move, then collects with /collect.
The run ends when the planned bins are collected.

This adapter is a demo bridge. It uses truck T1 only. It does not collect
bins without a sensor reading. If a road closes during a route, the truck
gets stuck and the run ends.
"""

import argparse
import json
import sys
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_PORT = 9000
DEFAULT_ENGINE_URL = "http://127.0.0.1:9200"
DEFAULT_TRUCK = "T1"
DEFAULT_STOPS = 40
IMPASSABLE = {"BLOCKED", "WATERLOGGED"}
CAPACITY_SAFETY = 0.9


class Adapter:
    def __init__(self, engine_url: str, truck_id: str, max_stops: int) -> None:
        self.engine_url = engine_url.rstrip("/")
        self.truck_id = truck_id
        self.max_stops = max_stops
        self.last_tick = None
        self.plan = []  # bin IDs in the order returned by RuteHijau
        self.collected = set()

    def reset(self) -> None:
        self.plan = []
        self.collected = set()

    # ----- helpers on public facts -----
    @staticmethod
    def _latest_readings(facts: dict) -> dict:
        latest = {}
        for obs in facts.get("observations") or []:
            bin_id = obs.get("bin_id")
            reading = obs.get("sensor_reading_pct")
            if bin_id is None or reading is None:
                continue
            stamp = str(obs.get("timestamp") or "")
            if bin_id not in latest or stamp >= latest[bin_id][0]:
                latest[bin_id] = (stamp, float(reading))
        return {bin_id: value[1] for bin_id, value in latest.items()}

    @staticmethod
    def _road_graph(facts: dict) -> dict:
        graph = {}
        roads = sorted(facts["city"]["roads"], key=lambda r: r["road_id"])
        for road in roads:
            if road.get("road_status") in IMPASSABLE:
                continue
            start, end = road["start_node"], road["end_node"]
            graph.setdefault(start, []).append(end)
            if not road.get("one_way"):
                graph.setdefault(end, []).append(start)
        return graph

    @staticmethod
    def _shortest_path(graph: dict, start: str, goal: str):
        if start == goal:
            return [start]
        queue = deque([(start, [start])])
        seen = {start}
        while queue:
            node, path = queue.popleft()
            for nxt in graph.get(node, []):
                if nxt in seen:
                    continue
                if nxt == goal:
                    return path + [nxt]
                seen.add(nxt)
                queue.append((nxt, path + [nxt]))
        return None

    def _call_rute_hijau(self, depot: dict, points: list, capacity_kg: int):
        payload = {
            "depot": {"id": 0, "name": "current truck position", "lat": depot["lat"],
                      "lon": depot["lng"], "demand_kg": 0},
            "points": points,
            "fleet": {"vehicles": 1, "capacity_kg": max(1, int(capacity_kg))},
            "distance_mode": "haversine",
        }
        request = urllib.request.Request(
            self.engine_url + "/api/optimize",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    def decide(self, facts: dict) -> dict:
        tick = facts.get("tick")
        if (tick == 0 and self.last_tick != 0) or (self.last_tick is not None and tick < self.last_tick):
            self.reset()
        self.last_tick = tick

        truck = next((t for t in facts.get("trucks", []) if t["truck_id"] == self.truck_id), None)
        if truck is None:
            print(f"Truck {self.truck_id} is not in the facts. Stop.", file=sys.stderr)
            return {"commands": [], "done": True}
        if truck["status"] == "MOVING":
            return {"commands": [{"path": "/move", "body": {"truck_id": self.truck_id}}]}
        if truck["status"] == "BLOCKED_ON_ROUTE":
            print("The truck route was cancelled (closed road). Stop.", file=sys.stderr)
            return {"commands": [], "done": True}
        if truck["status"] != "AVAILABLE":
            print(f"Truck {self.truck_id} status is {truck['status']}. Stop.", file=sys.stderr)
            return {"commands": [], "done": True}

        bins = {b["bin_id"]: b for b in facts.get("bins", [])}
        readings = self._latest_readings(facts)
        current_node = truck["current_location"]["node_id"]
        capacity = float(truck["capacity_kg"])
        load = float(truck.get("current_load_kg") or 0.0)
        remaining = capacity - load

        def demand_kg(bin_id: str) -> float:
            return readings.get(bin_id, 0.0) / 100.0 * float(bins[bin_id]["capacity_kg"])

        # 1. Collect bins at the current node that are in the plan (and still full).
        local = []
        remaining_after = remaining
        for bin_id in self.plan:
            if bin_id in self.collected or bin_id not in bins or bin_id not in readings:
                continue
            if readings[bin_id] <= 0 or bins[bin_id]["location"]["node_id"] != current_node:
                continue
            need = demand_kg(bin_id)
            if need <= remaining_after * CAPACITY_SAFETY:
                local.append(bin_id)
                remaining_after -= need
        if local:
            self.collected.update(local)
            print(f"Collect at {current_node}: {', '.join(local)}")
            return {"commands": [
                {"path": "/collect", "body": {"truck_id": self.truck_id, "bin_id": bin_id}}
                for bin_id in local
            ]}

        graph = self._road_graph(facts)

        # 2. Try the next bin in the RuteHijau order.
        while self.plan:
            target = self.plan[0]
            if target in self.collected or readings.get(target, 0.0) <= 0:
                self.plan.pop(0)
                continue
            if target not in bins or demand_kg(target) > remaining * CAPACITY_SAFETY:
                self.plan.pop(0)
                continue
            path = self._shortest_path(graph, current_node, bins[target]["location"]["node_id"])
            if path is None or len(path) < 2:
                self.plan.pop(0)
                continue
            print(f"Go to {target} at {path[-1]} ({len(path) - 1} roads), order: {', '.join(self.plan)}")
            return {"commands": [
                {"path": "/dispatch", "body": {"truck_id": self.truck_id,
                                               "target_node_id": path[-1]}},
                {"path": "/route", "body": {"truck_id": self.truck_id, "path": path}},
            ]}

        # 3. No plan left: ask RuteHijau to order the next set of neediest bins.
        candidates = []
        total = 0.0
        ranked = sorted(
            (
                (reading, bin_id)
                for bin_id, reading in readings.items()
                if reading > 0 and bin_id in bins and bin_id not in self.collected
            ),
            key=lambda item: (-item[0], item[1]),
        )
        for reading, bin_id in ranked:
            if len(candidates) >= self.max_stops:
                break
            need = demand_kg(bin_id)
            if need <= 0 or need > remaining * CAPACITY_SAFETY or total + need > remaining * CAPACITY_SAFETY:
                continue
            candidates.append((bin_id, need))
            total += need
        if not candidates:
            if not facts.get("observations"):
                # No sensor readings exist yet (for example at step 0). Wait one step.
                return {"commands": [], "done": False}
            print("No more bins with a sensor reading. Stop.")
            return {"commands": [], "done": True}

        points = []
        for index, (bin_id, need) in enumerate(candidates, start=1):
            location = bins[bin_id]["location"]
            points.append({"id": index, "name": bin_id, "lat": location["lat"],
                           "lon": location["lng"], "demand_kg": max(1, int(round(need)))})
        try:
            answer = self._call_rute_hijau(truck["current_location"], points, remaining * CAPACITY_SAFETY)
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            print(f"RuteHijau engine call failed: {error}", file=sys.stderr)
            return {"commands": [], "done": True}
        routes = (answer.get("optimized") or {}).get("routes") or []
        sequence = routes[0].get("sequence") if routes else []
        order = []
        for index in sequence:
            if isinstance(index, int) and 1 <= index <= len(points):
                order.append(points[index - 1]["name"])
        if not order:
            print("RuteHijau returned no route. Stop.")
            return {"commands": [], "done": True}
        self.plan = order
        print(f"RuteHijau order: {', '.join(order)}")
        return self.decide(facts)


def main() -> None:
    parser = argparse.ArgumentParser(description="RuteHijau adapter for the simulator auto test.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--engine-url", default=DEFAULT_ENGINE_URL)
    parser.add_argument("--truck", default=DEFAULT_TRUCK)
    parser.add_argument("--max-stops", type=int, default=DEFAULT_STOPS)
    args = parser.parse_args()

    adapter = Adapter(args.engine_url, args.truck, max(1, args.max_stops))

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/decide":
                self.send_response(404)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            try:
                facts = json.loads(self.rfile.read(length) or b"{}")
                answer = adapter.decide(facts)
            except Exception as error:  # bad input: stop the test cleanly
                print(f"Adapter error: {error}", file=sys.stderr)
                answer = {"commands": [], "done": True, "error": str(error)}
            data = json.dumps(answer).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    print(f"RuteHijau adapter is running on http://127.0.0.1:{args.port}/decide "
          f"(engine {args.engine_url}, truck {args.truck}, stop the app with Ctrl+C).")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
