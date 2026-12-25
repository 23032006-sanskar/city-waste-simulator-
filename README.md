# City Waste Simulator

A modular simulation platform for testing and evaluating waste-collection decision-making algorithms.

[![Python 3.14](https://img.shields.io/badge/python-3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.141-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Contract](https://img.shields.io/badge/contract-1.0-blue)](simulator/contracts/README.md)
[![Licence: Apache 2.0](https://img.shields.io/badge/licence-Apache%202.0-blue)](LICENSE)

## Overview

City Waste Simulator is a deterministic world simulator for a city waste-collection environment. It models a road network, waste bins, collection trucks, a depot, simulated time, sensor readings and operational disturbances. It exposes this world through a versioned HTTP API so that a separate program can read public facts, make decisions and send commands back to the simulator.

The simulator grew out of a simple question: how do you compare waste-collection strategies fairly when the city keeps changing? Real fleet trials are expensive, and a fixed test dataset is too static. This project keeps the environment and the decision maker apart. The simulator owns the world, applies changes and records facts. The algorithm owns every choice: which bin to visit, which truck to send, which path to take, when to return. A run can then be replayed or compared against another run on the same plan.

The built-in world is a city-wide Bhubaneswar demo with 142 roads, 98 bins and 16 trucks. It is a simplified model, not a live municipal system. Imported city profiles can replace it through the API.

This project is a simulation and evaluation platform. It is not a deployed municipal waste-management service, and it does not include an optimal or AI-based collection algorithm. Routing, scheduling and prioritization are left to external decision apps. The repository includes small example apps to show how to connect one.

## Main capabilities

- **City model:** nodes, roads with distance, travel time, one-way flags, block and flood states, bins with capacity and waste type, trucks with capacity, status and allowed waste types, and one depot.
- **Simulation engine:** simulated clock and tick steps, deterministic bin fill over time, sensor sampling and collection that resets a bin only after a valid truck command.
- **Disturbances and scenarios:** 14 raw disturbance actions (road closure, flooding, one-way change, traffic change, accident, truck breakdown and status, weather change, hidden waste dump, sensor condition, worker observation, bin access, depot status, generation multiplier). Scenarios are YAML files with strict validation. Several scenarios and custom events can be combined into one run plan.
- **Sensor model:** deterministic per-bin fault modes (normal, noisy, stuck, spike, drift, wrong reading, offline, delayed) and worker reports.
- **Hidden ground truth:** real fill, real fill kg and sensor condition live in a separate store. They never enter the public snapshot, the relay payload or the dashboard.
- **Versioned API:** contract `1.0` under `/api/v1` with snapshots, incremental changes, observations, events, decisions, runs, export, compare, replay, scenarios and city profiles. Older routes stay available for the dashboard and existing tools.
- **Mechanical command execution:** the simulator checks paths, one-way roads, closed or flooded roads, truck status, capacity, bin access, waste compatibility, depot state, route versions and decision versions. It accepts or rejects commands. It never picks a route for the caller.
- **Idempotency and conflicts:** repeated command IDs return the stored result, and stale ticks, stale world versions or mismatched runs return structured conflicts.
- **External algorithm integration:** a poll-and-post contract API, plus an automatic relay that sends the public snapshot to a decision URL and applies the returned commands.
- **Benchmarking:** run records, JSON and CSV export, side-by-side comparison of raw facts and plan replay. Runs store facts only, with no score, rank or winner.
- **Offline evaluation:** a separate read-only report from hidden state (overflow incidents, uncollected waste, waiting time). It is not sent to decision apps.
- **City profiles:** validate, import and activate a city from JSON, YAML, GeoJSON layers or CSV files.
- **Dashboard:** a single-page browser UI with a Leaflet street map (OpenStreetMap tiles, SVG schematic fallback), scenario and event plan builder, timer runs, live additions, manual pages, saved results and light/dark themes.

## Architecture

The code is split into layers with one job each. Routers accept HTTP requests, the command engine is the only place that changes truck and bin state, and hidden ground truth is isolated from public responses.

| Module | Responsibility |
| --- | --- |
| `domain/` | Plain records for the city graph, bins, trucks and enums. |
| `engines/` | Clock, bin fill, sensor faults and the world version counter. |
| `events/` | Event types, append-only event store and the world event engine that applies raw disturbances. |
| `observations/` | Append-only store for sensor readings and worker reports. |
| `scenarios/` | Strict YAML loader and tick-driven scenario engine. |
| `commands/` | Command engine (mechanical checks and execution) and the v1 contract service (decisions, idempotency, conflicts). |
| `ground_truth/` | Hidden real fill and sensor condition. Not imported by public routes or the public snapshot builder. |
| `evaluation/` | Offline factual report built from hidden state. |
| `benchmark/` | Run store, public snapshot, facts and metrics, comparison, replay, contract relay and auto runner. |
| `security/` | Outbound decision URL checks (SSRF rules, DNS checks) and rate limiters. |
| `adapters/` | HTTP relay to a decision app with redirect, timeout, size and JSON-depth limits. |
| `api/` | Legacy routers and versioned `/api/v1` routers, with Pydantic schemas. |
| `city_profiles/` | City bundle parser, validation, bin snapping, activation, demo and template profiles. |
| `dashboard/` | Static single-page dashboard served at `/dashboard/`. |

```mermaid
flowchart TB
    DASH[Dashboard] --> API
    EXT[External decision app] <-->|snapshot and decisions| API

    API["api/ (legacy routes + /api/v1)"]
    API --> BENCH["benchmark/ (relay, runs, metrics, replay)"]
    API --> CMD["commands/ (command engine, contract service)"]
    API --> SCN[scenarios/]
    API --> PROF[city_profiles/]

    BENCH -->|public snapshot only| ADAPT[adapters/ HTTP relay]
    ADAPT --> EXT
    BENCH --> SNAP[public snapshot builder]

    CMD --> ENG["engines/ (clock, fill, sensors, version)"]
    CMD --> EVT["events/ + observations/"]
    SCN --> EVT
    ENG --> GT["ground_truth/ (hidden)"]
    GT --> EVAL["evaluation/ (hidden report)"]
    EVT --> SNAP
    SNAP --> BENCH
```

The relay payload contains public data only: nodes, roads, bins, trucks, depots, clock, weather, raw observations and public events. Hidden fill, fill rates, future scenario actions, evaluator metrics and seeds stay out of it.

## How the simulator works

1. On start, the app builds the city world: graph, bins, trucks, depot, stores, clock and engines. The built-in world comes from `config/area_config.yaml` and `config/bins_trucks_config.yaml`, or from an imported city profile.
2. Time moves in ticks (`POST /api/v1/simulation/tick`). Each tick advances the clock, grows bin fill, samples sensors, fires scenario actions for that tick and records raw events and observations.
3. A decision app reads the public snapshot (`GET /api/v1/world/snapshot` or the legacy facts endpoint) and any new records with `GET /api/v1/world/changes?since_sequence=...`.
4. The app builds its own decision response with the run ID, tick and world version it used, plus zero or more commands.
5. The app submits the response to `POST /api/v1/commands` (or one of the legacy endpoints). The simulator checks contract version, active run, tick and world version, then passes each command to the command engine.
6. The command engine checks the request mechanically. It accepts, executes or rejects each command and records a result. Rejected commands do not change the world. A blocked or flooded road, or a truck status change, invalidates affected routes; the simulator does not invent a replacement route.
7. The changed state shows up in the next snapshot and in the event and observation logs. Sequence numbers, not timestamps, are the cursors.
8. For runs, the benchmark module records facts. At the end, a run holds its plan, command results, timeline, factual metrics and any relay errors. Export, compare and replay work from that record.

In automatic mode, the simulator's relay (`POST /api/v1/benchmark/auto` or `/auto-start`, and legacy `/runs/start-auto`) calls the decision URL once per round with the public snapshot. The decision app and the simulation engine stay separate in both modes. The simulator has one active world and one active run at a time.

## Technology stack

- **Language and runtime:** Python 3.14 is the tested runtime (`requirements-py314.txt`). `requirements.txt` keeps the original pinned versions for a Python 3.12 setup; it is not the tested configuration for this release.
- **Backend:** FastAPI, Uvicorn, Pydantic and PyYAML.
- **Tests:** pytest and httpx (through FastAPI/Starlette's test client).
- **Storage:** a local JSON file (`benchmark/runs.json`) for saved runs. No database.
- **Dashboard:** one static `index.html` file with plain JavaScript and CSS. No frontend build step. It loads Leaflet 1.9.4 and Leaflet.markercluster 1.5.3 from unpkg, and OpenStreetMap tiles, when the browser has internet access. The SVG schematic map works without those resources.
- **Example clients:** standard-library Python only. The RuteHijau adapter calls a separate external optimizer service over HTTP.

## Project structure

```
smart-waste-system/
├── README.md                     this file
├── LICENSE                       Apache License 2.0
├── .gitignore
└── simulator/
    ├── main.py                   FastAPI app wiring, middleware, startup recovery
    ├── requirements.txt          original Python 3.12 pins
    ├── requirements-py314.txt    tested Python 3.14 pins
    ├── .env.example              environment variable placeholders
    ├── IMPLEMENTATION_NOTES.md   dated development notes
    ├── config/                   simulation settings and built-in city data
    ├── domain/                   city graph, bin, truck and enum records
    ├── engines/                  clock, bin fill, sensors, world version
    ├── events/                   public event log and disturbance engine
    ├── observations/             sensor and worker observation log
    ├── scenarios/                scenario loader, engine and 13 library YAML files
    ├── commands/                 command engine and v1 contract service
    ├── ground_truth/             hidden fill and sensor condition
    ├── evaluation/               offline factual report
    ├── benchmark/                runs, relay, metrics, compare, replay
    ├── adapters/                 HTTP relay adapter
    ├── security/                 outbound URL rules and rate limits
    ├── api/
    │   ├── routers/              legacy routes
    │   ├── routers/v1/           versioned contract routes
    │   └── schemas/              Pydantic request/response models
    ├── contracts/                contract version, JSON Schemas and OpenAPI summary
    ├── city_profiles/            profile parser, Bhubaneswar demo and template data
    ├── scripts/                  schema, city data and source ZIP helpers
    ├── dashboard/                index.html (street map, schematic map, manual)
    ├── docs/                     architecture, API contract, city import, scenarios, benchmark
    ├── examples/                 example decision apps and the RuteHijau adapter
    └── tests/                    pytest suite
```

`docs/` and `contracts/` contain the detailed reference documents:

- [simulator/docs/ARCHITECTURE.md](simulator/docs/ARCHITECTURE.md)
- [simulator/docs/API_CONTRACT.md](simulator/docs/API_CONTRACT.md)
- [simulator/docs/CITY_IMPORT.md](simulator/docs/CITY_IMPORT.md)
- [simulator/docs/SCENARIO_AUTHORING.md](simulator/docs/SCENARIO_AUTHORING.md)
- [simulator/docs/BENCHMARK_METHODOLOGY.md](simulator/docs/BENCHMARK_METHODOLOGY.md)
- [simulator/contracts/README.md](simulator/contracts/README.md)

## Installation and setup

Requirements: Git and Python 3.14. The commands below were checked on Windows with Python 3.14.7. The same steps work on Linux and macOS with `python3.14` and the `.venv314/bin/` path.

### 1. Clone the repository

```bash
git clone https://github.com/23032006-sanskar/smart-waste-system.git
cd smart-waste-system/simulator
```

### 2. Create a virtual environment and install dependencies

Windows PowerShell:

```powershell
py -3.14 -m venv .venv314
.\.venv314\Scripts\python.exe -m pip install -r requirements-py314.txt
```

Git Bash, Linux or macOS:

```bash
python3.14 -m venv .venv314
.venv314/Scripts/python.exe -m pip install -r requirements-py314.txt   # Windows
# .venv314/bin/python -m pip install -r requirements-py314.txt          # Linux/macOS
```

All commands below use the interpreter path directly. You can also activate the environment first.

### 3. Configure environment variables (optional)

The app reads process environment variables. It does not load a `.env` file by itself. `.env.example` lists every supported variable with safe defaults. Most users do not need to set any for local use. To require a bearer token for write requests, for example, set `SIM_API_TOKEN` in your shell before starting the server:

```powershell
$env:SIM_API_TOKEN = "choose-a-local-token"
```

```bash
export SIM_API_TOKEN="choose-a-local-token"
```

Useful variables: `SIM_TICK_MINUTES`, `SIM_START_DATETIME`, `SIM_TIMEZONE_OFFSET`, `SIM_DEPLOYMENT_MODE` (`local` or `shared`), `SIM_ALLOWED_DECISION_HOSTS`, `SIM_RELAY_TIMEOUT_SECONDS`, `SIM_API_TOKEN`, `SIM_CITY_PROFILES_DIR`. See `.env.example` for the full list.

### 4. Start the app

```bash
.venv314/Scripts/python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

- Dashboard: `http://127.0.0.1:8000/dashboard/`
- Interactive API docs: `http://127.0.0.1:8000/docs`
- Health check: `GET http://127.0.0.1:8000/api/v1/health`

Keep the server on `127.0.0.1` for local use. It is a single-user simulator and must not be exposed directly to an untrusted network.

### 5. Run the tests

Windows PowerShell:

```powershell
.\.venv314\Scripts\python.exe -m pytest -q --basetemp "$env:TEMP/sws-pytest-tmp"
```

Git Bash, Linux or macOS:

```bash
.venv314/Scripts/python.exe -m pytest -q --basetemp "$TEMP/sws-pytest-tmp"
```

Run pytest from the `simulator/` folder. On Windows, use a temporary folder outside the project for `--basetemp`; OneDrive can lock a project-local temporary folder and cause permission errors.

### 6. Try an example decision app

In a second terminal, from `simulator/`:

```bash
.venv314/Scripts/python.exe examples/decision_app.py
```

It listens on `http://127.0.0.1:9000/decide`. Open the dashboard, use the Simple view, choose **Auto** in Step 3, enter that URL and press **Start timer**. The same example can be used with `POST /benchmark/auto-run`.

## API and external algorithm integration

Full references: [simulator/docs/API_CONTRACT.md](simulator/docs/API_CONTRACT.md), [simulator/contracts/README.md](simulator/contracts/README.md), the JSON Schemas in `simulator/contracts/`, and `http://127.0.0.1:8000/docs` on a running server.

### Contract v1 (base path `/api/v1`)

- `GET /api/v1/world/snapshot` returns the canonical public snapshot: contract version, run ID, scenario ID, tick, simulation time, world version, city (nodes, roads, depot), bins, trucks, observations, events and constraints.
- `GET /api/v1/world/changes?since_sequence=N` returns events and observations newer than sequence `N`, plus current state.
- `GET /api/v1/observations` and `GET /api/v1/events` support `since_sequence` and simple filters.
- `POST /api/v1/simulation/tick` advances the clock by one step. Trucks move only through commands.
- `POST /api/v1/commands` submits one decision response.
- `GET /api/v1/meta` and `GET /api/v1/health` return contract and simulator metadata.

A decision response uses contract version `1.0` and carries the run, decision and state it was based on:

```json
{
  "contract_version": "1.0",
  "run_id": "RUN-000001",
  "decision_id": "DEC-1",
  "based_on_tick": 4,
  "based_on_world_version": 12,
  "done": false,
  "commands": [
    {
      "command_id": "CMD-1",
      "type": "DISPATCH_TRUCK",
      "run_id": "RUN-000001",
      "decision_id": "DEC-1",
      "truck_id": "T1",
      "target_node_id": "N2",
      "expected_route_version": 0,
      "issued_at_sim_time": "2026-08-17T08:20:00+05:30",
      "idempotency_key": "DEC-1:CMD-1"
    }
  ],
  "telemetry": {}
}
```

Supported command types are `DISPATCH_TRUCK`, `SET_ROUTE`, `MOVE_ONE_STEP`, `COLLECT_BIN`, `RETURN_TO_DEPOT` and `CANCEL_UNSTARTED_TASK`. Every command needs `command_id`, `type`, `run_id`, `decision_id`, `truck_id`, `expected_route_version`, `issued_at_sim_time` and `idempotency_key`. `explanation` and `telemetry` are optional and stored as untrusted self-reported data.

The response contains one result per command with `accepted`, `executed`, `reason_code`, `detail`, `resulting_truck_state`, `resulting_route_version` and `idempotent_replay`. Examples of rejection codes are `ROAD_BLOCKED`, `ROAD_IMPASSABLE`, `WRONG_WAY`, `CAPACITY_EXCEEDED`, `BIN_INACCESSIBLE`, `INCOMPATIBLE_VEHICLE`, `DEPOT_CLOSED`, `TRUCK_UNAVAILABLE`, `TRUCK_NOT_AT_LOCATION`, `INVALID_PATH` and `STALE_ROUTE_VERSION`.

Version and state checks:

- `based_on_tick` must match the current tick, or the decision gets `409 STALE_DECISION`.
- `based_on_world_version` must match the current world version: ahead gives `INVALID_WORLD_VERSION`, behind gives `STALE_WORLD_VERSION`. Take a fresh snapshot after any change.
- `expected_route_version` must match the truck's current route version.
- The same `command_id` with the same payload returns the stored result without a second action. The same ID or idempotency key with a different payload returns a conflict.
- Unknown contract version returns `422 UNSUPPORTED_CONTRACT_VERSION`.

### Automatic relay

For automatic testing, the simulator calls the decision URL itself:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/benchmark/auto \
  -H "Content-Type: application/json" \
  -d '{"system_name":"Example app","decision_url":"http://127.0.0.1:9100/decide","max_rounds":20}'
```

`examples/contract_decision_app.py` is a working v1 decision app on port 9100. The relay sends only the public snapshot, never hidden data. v1 relay bodies accept `decision_url`, `max_rounds`, `round_delay_ms`, `stop_when_all_collected` and the plan fields (`scenario_name`, `scenario_names`, `events`, `algorithm_version`, `random_seed`). Outbound URLs follow SSRF rules: remote hosts need HTTPS, loopback HTTP is allowed only in `local` mode, private addresses need an explicit host allowlist, redirects are rejected and response size is capped.

### Legacy routes and example apps

The dashboard and older tools use the original routes: `/city/state`, `/bins`, `/trucks`, `/observations`, `/events`, `/simulation/tick`, `/simulation/reset`, `/dispatch`, `/route`, `/move`, `/collect`, `/return-to-depot`, `/scenarios/*`, `/controls/*`, `/runs/*` and `/benchmark/auto-run`. Their automatic mode calls a decision URL with public facts and expects `{"commands": [{"path": "/move", "body": {...}}], "done": false}`. Three examples are included:

- `examples/decision_app.py` - smallest legacy example. Sends T1 to bin B1 on port 9000.
- `examples/contract_decision_app.py` - v1 example. Picks the nearest accessible bin with a small breadth-first search on port 9100 and works on imported cities.
- `examples/rute_hijau_decision_app.py` - adapter that calls the separate [RuteHijau](https://github.com/robotjaol/rute-hijau) route optimizer (MIT) over HTTP and converts its order into legacy simulator commands. It uses truck T1 only, requires a clean plan with no closed roads on its route, and stops when no sensor-reading bins remain. The docstring has the start steps. It was tested against RuteHijau's engine with the simulator's relay timeout set to 20 seconds, because one optimization call takes about 8 seconds.

## City profiles and scenarios

### City profiles

A city profile replaces the built-in Bhubaneswar demo world. Accepted inputs:

- JSON bundle with `profile`, `nodes`, `roads`, `bins`, `trucks`, `depots`, optional `ground_truth` and optional `scenarios`.
- YAML bundle with the same keys, or a folder with `profile.yaml` plus data files.
- GeoJSON layers: `nodes.geojson` (Points), `roads.geojson` (LineString or MultiLineString, optional per-road geometry in bundles) and optional `bins.geojson` (Points).
- CSV files: `nodes.csv`, `roads.csv`, `bins.csv`, `trucks.csv`, `depots.csv`.

Coordinates use WGS84 (`EPSG:4326`). Other CRS values are rejected. Bins without `node_id` snap to the nearest node if it is within `snap_threshold_km`. If a bundle has no ground truth, deterministic synthetic hidden values are generated from the profile ID and the warning `GROUND_TRUTH_SYNTHETIC` is returned. Road distance comes from explicit `distance_km`, then geometry length, then straight-line distance, with a warning for the fallbacks. One-way flags and disconnected-network warnings are supported. Unsupported geometry types and bad values are rejected with HTTP 422 and a list of error codes.

Endpoints: `GET /api/v1/city-profiles`, `POST /api/v1/city-profiles/validate`, `POST /api/v1/city-profiles/import` and `POST /api/v1/city-profiles/{name}/activate`. Activation resets the world and is refused while a run is active. Built-in profile files are in `simulator/city_profiles/bhubaneswar_demo/` and the starting template is in `simulator/city_profiles/_template/`. See [simulator/docs/CITY_IMPORT.md](simulator/docs/CITY_IMPORT.md).

The built-in Bhubaneswar world is a curated approximation built from `config/area_config.yaml`; it is not surveyed road data. The dashboard has no upload form for city profiles; use the API.

### Scenarios

Scenario files live in `simulator/scenarios/library/`. The loader is strict: unknown actions, unknown IDs, wrong types and missing required fields return HTTP 422. Scenarios schedule raw disturbances by tick and never make decisions. The 14 actions are `block_road`, `flood_road`, `set_road_one_way`, `traffic_change`, `accident`, `truck_breakdown`, `truck_status`, `weather_change`, `bin_waste_dump`, `sensor_condition`, `worker_observation`, `bin_accessibility`, `depot_status` and `generation_multiplier`.

The 13 library scenarios are:

| File | Scenario ID |
| --- | --- |
| `normal_monday.yaml` | `normal-monday` |
| `sunday.yaml` | `sunday` |
| `monsoon.yaml` | `monsoon` |
| `festival.yaml` | `festival` |
| `accident.yaml` | `accident` |
| `truck_breakdown.yaml` | `truck-breakdown` |
| `hospital_emergency.yaml` | `hospital-zone-emergency` |
| `non_iot_region.yaml` | `non-iot-region` |
| `sensor_failure.yaml` | `sensor-failure-observation-demo` |
| `hero.yaml` | `hero-combined-disturbance` |
| `flood_and_one_way.yaml` | `flood_and_one_way` |
| `sensor_fault_and_worker.yaml` | `sensor_fault_and_worker` |
| `depot_closure_and_delay.yaml` | `depot_closure_and_delay` |

Run a scenario through `/runs/start` or `/api/v1/runs` with `scenario_name` or `scenario_names`, or load it from the dashboard. A plan can mix several library scenarios and custom events (`events: [{"tick": 1, "action": "flood_road", "params": {...}}]`). All actions are sorted by tick and applied in order. The legacy dashboard timer also supports adding a scenario or event while a run is active (`POST /runs/active/scenario`, `POST /runs/active/event`); actions start from the next step. See [simulator/docs/SCENARIO_AUTHORING.md](simulator/docs/SCENARIO_AUTHORING.md).

## Benchmarking and evaluation

The simulator records facts. It does not score, rank or pick a winner. A run record keeps the plan, system name, algorithm version, random seed, city profile, stop reason, timeline, command results and metrics.

Metric groups:

- **`simulator_facts`:** ticks, steps, collections, kg collected, bins collected, command counts, moves executed, travel distance and travel time, estimated fuel and fuel cost, unserved bin IDs, stop reason.
- **`system_reported`:** optional numbers the decision app reports in its `telemetry`. Untrusted and kept separate from simulator facts.
- **`evaluator_metrics`:** hidden-truth metrics from the offline evaluation: bins at capacity, full-bin tick records, overflow incidents, unserved-bin average waiting time and sensor-fault bins served. These are never sent to decision apps.

Measured values are counts and sums over recorded moves, events and hidden state. Fuel and cost are estimates: per-vehicle consumption assumptions are 0.35 L/km (compactor), 0.18 L/km (mini truck) and 0.30 L/km (tipper or default), with an assumed 100 INR per litre. The assumptions are returned in `estimate_assumptions`. They are rough planning figures, not calibrated fleet measurements.

Run endpoints: `POST /api/v1/runs`, `POST /api/v1/runs/{run_id}/finish`, `GET /api/v1/runs`, `GET /api/v1/runs/{run_id}`, `DELETE /api/v1/runs/{run_id}`, `POST /api/v1/benchmark/auto`, `POST /api/v1/benchmark/auto-start`, `GET /api/v1/runs/{run_id}/export?format=json|csv`, `POST /api/v1/runs/compare` and `POST /api/v1/runs/{run_id}/replay`. Legacy routes `/runs/*` and `/benchmark/auto-run` stay available for the dashboard and simple clients.

To reproduce a comparison:

1. Use the same simulator version, city profile and plan (`scenario_name`/`scenario_names`, `events`).
2. Keep `random_seed` the same. The default is `deterministic-sha256`.
3. Reset the world and run each algorithm on the same plan. Runs start from a fresh world.
4. Compare raw metric rows with `POST /api/v1/runs/compare` with `{"run_ids": [...]}`.
5. Use `POST /api/v1/runs/{run_id}/replay` to reload the saved plan on a fresh world.

Replay reloads the plan only. It does not re-execute recorded decision commands. A run stops on `done: true`, all bins collected, max rounds, relay error or a manual stop. The relay does not retry a failed decision app call. See [simulator/docs/BENCHMARK_METHODOLOGY.md](simulator/docs/BENCHMARK_METHODOLOGY.md).

## Screenshots and demonstration

![City Waste Simulator dashboard at /dashboard/](simulator/docs/images/dashboard.png)

The dashboard at `/dashboard/` after one simulation step. The page shows the summary cards, the Leaflet street map with bins, trucks and truck routes, and the scenario and event plan builder.

This screenshot was captured from a local run of the app with headless Chrome at 1440x900 pixels. The image file is `simulator/docs/images/dashboard.png`. The street map loads Leaflet and OpenStreetMap tiles from the internet; without network access, use the schematic map.

## Testing

The test framework is pytest. Run the full suite from `simulator/`:

```bash
.venv314/Scripts/python.exe -m pytest -q --basetemp "$TEMP/sws-pytest-tmp"
```

Latest verified result (2026-12-25, Windows, Python 3.14.7, `requirements-py314.txt`): **230 passed, 2 warnings** in 76 seconds. The two warnings are a third-party deprecation warning from the installed Starlette/anyio test client, not test failures.

Test areas include the core simulation phases 1-8, plan and timer behavior, benchmark and relay flows, custom scenarios, the v1 contract schemas and commands, fault and scenario handling, public snapshot isolation, city profile import and activation, contract relay integration, replay and metrics, outbound URL and auth security, and audit hardening. These are functional tests; no coverage percentage is claimed.

`IMPLEMENTATION_NOTES.md` is a dated development log. Test counts in older entries are historical and do not describe the current suite.

## Current limitations

- **Approximate geography and traffic:** the built-in Bhubaneswar road distances and travel times are curated approximations. Traffic is a per-road state and travel-time value changed by events; there is no continuous congestion, weather or vehicle-motion model.
- **Discrete movement:** one command moves a truck one edge along its committed path. Collection has no service time. Distance and travel time are reported from road facts.
- **Single world and single run:** one process, one active world and at most one active run. Concurrent state changes are serialized by one lock, but there is no multi-user isolation or per-user session state.
- **Limited persistence:** saved runs live in one local JSON file with a lock and atomic replace. Events, observations and command idempotency records are in memory and grow until a world reset or restart. A run left active by a stopped process is marked `interrupted` on the next start.
- **No built-in optimizer:** the simulator does not route, schedule, predict fill or recommend actions. All decisions come from outside.
- **No dashboard city upload:** city profiles are validated, imported and activated through the API only. The profile map keeps the built-in scenario library.
- **Dashboard dependency on the internet:** the Leaflet street map needs unpkg and OpenStreetMap tiles. Without network access, use the SVG schematic map.
- **Dashboard action coverage:** the scenario builder covers the original disturbance actions; the newer actions are available through YAML, run plans and the API.
- **One depot:** return-to-depot checks use the single depot in the active world.
- **Relay and replay limits:** a failed decision app call ends the run with `relay_error` and is not retried. Replay reloads the plan and does not replay decisions. CSV export covers the event timeline only.
- **Evaluation reporting:** evaluator metrics come from the offline hidden-state report. They are not part of the decision contract and are not used for ranking.

## Future improvements

- Replace the JSON run file with a small database so runs survive multiple processes and deployments.
- Add multi-user sessions and per-user run isolation with proper authentication.
- Improve the movement model with continuous travel time, service time and a simple traffic flow model.
- Add city profile upload and management to the dashboard.
- Expand the RuteHijau adapter to use the v1 contract and multiple trucks.

## Author

Sanskar Tyagi - [@23032006-sanskar](https://github.com/23032006-sanskar)

This repository is the simulator part of a project on testing waste-collection routing and scheduling algorithms. The decision algorithms are kept as separate systems.

## Licence

This project is licensed under the Apache License, Version 2.0. The complete licence text is in the [LICENSE](LICENSE) file.

Copyright 2026 Sanskar Tyagi ([@23032006-sanskar](https://github.com/23032006-sanskar)).

Under these terms you may use, modify and share the code, including for commercial use, if you keep the copyright and licence notices. The software is provided "AS IS", without warranties or conditions of any kind. Read the LICENSE file for the exact terms.
