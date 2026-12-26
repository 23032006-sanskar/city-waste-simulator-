# Simulator Integration

The City Waste Simulator (`../simulator/`, commit `bd60737`) is locked. SMS integrates through its versioned HTTP contract `1.0` only. This document is based on the inspected simulator code and schema files: `docs/API_CONTRACT.md`, `contracts/*.schema.json`, `contracts/openapi-integration.yaml`, `benchmark/contract_runner.py`, and `adapters/generic_rest.py`.

## 1. Boundary rules

- No Python import from `simulator/`.
- No reading or writing of `simulator/benchmark/runs.json` or any simulator file.
- HTTP with `httpx` only, in `backend/app/integrations/simulator/`.
- Production entities (users, citizens, complaints, driver names, crew data, API keys) never go to the simulator.
- Simulation results never mutate production bins, vehicles, routes, or tasks.
- Simulator bearer token (`SIM_API_TOKEN`) is referenced by environment variable name in `integration_instances.credential_ref`, never stored in the database or returned by the API.

## 2. What the simulator actually provides

Checked against the locked code:

| Capability | Endpoint / behavior |
| --- | --- |
| Health and meta | `GET /api/v1/health`, `GET /api/v1/meta` |
| Public snapshot | `GET /api/v1/world/snapshot` — fields in `public-world.schema.json`: `contract_version`, `run_id`, `scenario_id`, `tick`, `sim_time`, `world_version`, `simulator_version`, `city{nodes,roads,weather}`, `bins`, `trucks`, `depots`, `observations`, `events`, `constraints` |
| Snapshot bin fields | `bin_id`, `location{node_id,lat,lng}`, `capacity_kg`, `location_type`, `iot_available`, `sensor_id`, `last_observation_time`, `waste_type`, `access_status` |
| Snapshot truck fields | `truck_id`, `capacity_kg`, `current_load_kg`, `current_location`, `vehicle_type`, `status`, `speed_kmph`, `route_version`, `remaining_route` |
| Snapshot road fields | `road_id`, `start_node`, `end_node`, `distance_km`, `normal_travel_time_min`, `current_travel_time_min`, `traffic_state`, `road_status`, `one_way`, `geometry`, `distance_source` |
| Snapshot observation | `sequence`, `observation_id`, `timestamp`, `bin_id`, `sensor_reading_pct`, `source` (`SENSOR`/`WORKER`) |
| Start manual run | `POST /api/v1/runs` with `system_name`, optional `scenario_name`/`scenario_names`, `events`, `algorithm_version`, `random_seed` |
| Submit decisions | `POST /api/v1/commands` with a contract `1.0` decision response |
| Advance time | `POST /api/v1/simulation/tick` |
| Finish run | `POST /api/v1/runs/{run_id}/finish` |
| Read run | `GET /api/v1/runs/{run_id}`; export `GET /api/v1/runs/{run_id}/export?format=json|csv`; compare `POST /api/v1/runs/compare`; replay `POST /api/v1/runs/{run_id}/replay` |
| Auto relay | `POST /api/v1/benchmark/auto`, `/auto-start`: simulator POSTs the public snapshot to a decision URL. No auth headers are sent. No retry. |
| Scenarios | `GET /api/v1/scenarios/library`, `GET /api/v1/scenarios/actions`, `POST /api/v1/scenarios/validate` |
| City profiles | `GET /api/v1/city-profiles`, `POST /api/v1/city-profiles/validate`, `/import`, `/{name}/activate` |
| Auth | Optional `Authorization: Bearer <SIM_API_TOKEN>` on non-GET requests; health open |
| Limits | Single active world and one active run; request body cap 5 MB (default); rate limits on relay/run routes (429 + `Retry-After`); 409 on state conflicts |
| Hidden data | Never sent: actual fill, fill rates, sensor condition, future scenario actions, evaluator metrics, seeds, decisions |

Command contract: every command needs `command_id`, `type`, `run_id`, `decision_id`, `expected_route_version`, `issued_at_sim_time`, `idempotency_key`. Types: `DISPATCH_TRUCK` (`target_node_id`), `SET_ROUTE` (`route.road_node_path` ≤ 500 nodes), `MOVE_ONE_STEP`, `COLLECT_BIN` (`bin_id`), `RETURN_TO_DEPOT` (optional `route.road_node_path`), `CANCEL_UNSTARTED_TASK`. Decision response needs `contract_version` (`1.0`), `run_id`, `decision_id`, `based_on_tick`, `based_on_world_version`, `done`, `commands` (≤ 500), optional `explanation` and `telemetry`.

Important conflict rules from the simulator:

- `based_on_tick` must equal the current tick → else HTTP 409 `STALE_DECISION`.
- `based_on_world_version` ahead → 409 `INVALID_WORLD_VERSION`; behind → 409 `STALE_WORLD_VERSION`.
- Same `command_id` and payload → stored result, `idempotent_replay: true`; different payload → conflict.
- `expected_route_version` must match the truck's current route version.
- Rejected commands do not change the world and emit `COMMAND_FAILED` events.

## 3. Integration mode

**Chosen mode: pull-driven manual run.** SMS starts the run and calls the simulator. Rejected alternative: the simulator auto relay calling an SMS endpoint. Reasons:

- The simulator relay sends no auth headers and cannot forward a bearer token, so an SMS callback endpoint would need an unauthenticated public URL.
- Pull mode uses only documented endpoints and keeps the token in SMS.
- Pull mode gives full control over round timing, cancellation, and snapshot/command pairing.
- The contract still allows a future inbound relay mode: `external_event_inbox` and a signed callback route can be added without schema change. Not built in v1.

Flow:

```mermaid
sequenceDiagram
    participant API as SMS API
    participant Q as Celery queue (simulator)
    participant R as Experiment runner
    participant OPT as SMS optimizer
    participant SIM as City Waste Simulator (contract 1.0)
    participant DB as SMS PostgreSQL

    API->>DB: INSERT simulation_experiments (PENDING)
    API->>Q: enqueue run_simulation_experiment(id)
    Q->>R: run job
    R->>R: acquire Redis lock lock:experiment:{instance_id}
    opt city_profile_id set
        R->>SIM: POST /api/v1/city-profiles/{name}/activate
    end
    R->>SIM: POST /api/v1/runs {system_name, scenario_names, events, algorithm_version, random_seed}
    SIM-->>R: run_id
    R->>DB: status RUNNING, simulator_run_id, started_at
    loop until done / max_rounds / error / cancel
        R->>SIM: GET /api/v1/world/snapshot
        SIM-->>R: public snapshot
        R->>OPT: optimize (in-memory mapping)
        OPT-->>R: commands
        R->>SIM: POST /api/v1/commands (decision response)
        SIM-->>R: results per command
        R->>SIM: POST /api/v1/simulation/tick
    end
    R->>SIM: POST /api/v1/runs/{run_id}/finish
    SIM-->>R: finished run record
    R->>DB: store metrics, stop_reason, status COMPLETED/FAILED
    R->>R: release Redis lock
```

## 4. Adapter design (`app/integrations/simulator/`)

```
app/integrations/simulator/
├── __init__.py
├── client.py        SimulatorClient (httpx, sync; used by Celery worker)
├── errors.py        SimulatorError types with reason codes
├── schemas.py       Pydantic mirrors of contract 1.0 (validated against simulator schema files in tests)
├── mapping.py       snapshot -> optimizer inputs; optimizer output -> contract commands
├── runner.py        experiment loop (pure orchestration, takes client + optimizer callables)
└── url_policy.py    base URL validation (SSRF rules)
```

`SimulatorClient` methods:

| Method | Simulator call | Notes |
| --- | --- | --- |
| `health()` / `meta()` | `GET /api/v1/health`, `/api/v1/meta` | No retry needed; short timeout |
| `list_profiles()` | `GET /api/v1/city-profiles` | For picker |
| `list_scenarios()` | `GET /api/v1/scenarios/library` | For picker |
| `validate_scenario(payload)` | `POST /api/v1/scenarios/validate` | Pre-check custom events |
| `activate_profile(name)` | `POST /api/v1/city-profiles/{name}/activate` | Only if `city_profile_id` set; 409 if a run active |
| `start_run(payload)` | `POST /api/v1/runs` | Sends `system_name = "SMS <algorithm_version> experiment <id>"`, `algorithm_version`, `random_seed`, scenario/events |
| `snapshot(run_id)` | `GET /api/v1/world/snapshot` | Validates `run_id` matches |
| `submit_decision(decision)` | `POST /api/v1/commands` | Maps 409 conflict codes to typed errors |
| `tick(run_id)` | `POST /api/v1/simulation/tick` | Advance clock |
| `finish_run(run_id)` | `POST /api/v1/runs/{run_id}/finish` | Always called in `finally` if run started |
| `get_run(run_id)` | `GET /api/v1/runs/{run_id}` | Fetch metric groups |
| `export_run(run_id)` | `GET /api/v1/runs/{run_id}/export?format=json` | Stored as sanitized `result_bundle` |

Transport rules:

- `httpx.Client(timeout=connect 3s, read = instance.timeout_seconds (default 15s), write 10s, pool 5s)`, `follow_redirects=False`, `trust_env=False` (no proxy env leak).
- Header `Authorization: Bearer <token>` read from env var named by `credential_ref` at call time; never logged.
- Header `Content-Type: application/json`, `Accept: application/json`.
- Retries: only for idempotent GETs (`health`, `meta`, `snapshot`) — 2 retries with 0.5 s and 1.5 s backoff on connection errors, timeouts, and 502/503/504. No retry on `POST /runs`, `POST /commands`, `POST /tick`, `POST /finish`; the runner handles conflicts by re-reading state where safe.
- Response size cap: 10 MB; JSON depth cap: 12.
- TLS verification always on for https. HTTP allowed only for loopback hosts (`127.0.0.1`, `localhost`, `::1`) when `deployment_mode = local`, or for hosts in `SIMULATOR_ALLOWED_HOSTS`.

URL policy (`url_policy.py`):

- Scheme: `https` always; `http` only for loopback + local mode or allowlisted hosts.
- Block metadata addresses (`169.254.169.254`, `fd00:ec2::254`), link-local, multicast, unspecified, and private ranges unless the hostname is explicitly allowlisted (same reasoning as the simulator's own SSRF rules).
- Resolve DNS before each connection test and re-check the resolved IPs against the policy (blocks DNS rebinding).
- Reject URLs with credentials in them (`user:pass@host`).
- On failure, return a generic error (`SIMULATOR_UNREACHABLE`, `UNSAFE_URL`) without internal network details.

## 5. Resource-ID mapping

Simulation IDs never become production IDs. Mapping is built fresh in memory for each experiment:

| Simulation field | Optimizer field | Rule |
| --- | --- | --- |
| `run_id` | not an optimizer field; used in `decision_id`, `command_id`, `idempotency_key` prefixes | Format: `DEC-{run_id}-{tick}-{seq}`, `CMD-{run_id}-{tick}-{n}`, `KEY-{run_id}-{tick}-{n}` (same style as example app; within 80/120 char limits) |
| snapshot `city.nodes[].node_id`, `lat`, `lng` | `NodeInput` | Direct |
| snapshot `city.roads[]` | `RoadEdge` | `road_id` → `road_id`; `current_travel_time_min` → `travel_time_min`; `distance_km` → `distance_km`; `one_way` → `one_way`; `road_status in {BLOCKED, WATERLOGGED}` → `blocked = True` |
| snapshot `bins[].bin_id` | `BinInput.bin_id` | Direct (sim ID stays in memory only) |
| snapshot `bins[].location.node_id` | `BinInput.node_id` | Direct |
| snapshot `bins[].capacity_kg`, `waste_type`, `access_status`, `location_type` | same fields | Direct |
| snapshot `bins[].importance` | `importance` | Not in snapshot; default 3; experiment settings may supply `sim_importance_default` |
| snapshot `observations` + `bins[].last_observation_time` | `BinInput.observations` | Collect snapshot observations per bin for the run; `sensor_reading_pct` → `reading_pct`; source mapped (`SENSOR` → SENSOR, `WORKER` → WORKER); quality flag inferred only by input validation rules; no hidden fill used |
| snapshot `trucks[].truck_id` | `VehicleInput.vehicle_id` | Direct |
| snapshot `trucks[].capacity_kg`, `current_load_kg`, `current_location.node_id`, `vehicle_type`, `status`, `route_version` | optimizer vehicle context | `current_load_kg` reduces remaining capacity; load already on truck cannot be dropped |
| snapshot `trucks[].remaining_route` | battle state for MOVING trucks | If truck MOVING, continue `MOVE_ONE_STEP` along committed route; optimizer does not re-route a moving truck unless a conflict forces a new decision |
| vehicle allowed waste types | bridge memory | Not exposed by snapshot. Bridge tracks rejections with `INCOMPATIBLE_VEHICLE` per (truck_id, waste_type) and treats those as disallowed; unlisted types are attempted and rejected by simulator mechanically |
| snapshot `depots[0].node_id` | depot node | Single depot per snapshot |
| tick timing | `now` for optimizer | Use `sim_time` parsed, not wall clock |
| shift window for sim trucks | synthetic | Each truck gets `shift_start = sim_time`, `shift_end = sim_time + remaining max_rounds * tick_length_minutes` |

Reverse mapping (optimizer → commands):

| Optimizer output | Contract command |
| --- | --- |
| First action for an idle truck | `DISPATCH_TRUCK` with `target_node_id = first stop node` |
| Planned legs | `SET_ROUTE` with `route.road_node_path` = flattened node path, `route.stop_ids` = stop bin IDs (≤ 500 nodes; if longer, split route into segments and set next segment after reaching a split node) |
| Moving to next node | `MOVE_ONE_STEP` |
| At a stop node with target bin | `COLLECT_BIN` with `bin_id` |
| Returning to depot | `RETURN_TO_DEPOT` with `route.road_node_path` when returning |
| No more work | Decision `done = true` |

Command construction rules:

- `expected_route_version` comes from the latest snapshot truck's `route_version`; when several commands for the same truck are in one decision, only the first changes route version, so use the snapshot value for all commands in that decision (the simulator checks each command in order against the evolving route version; the bridge sends route-changing commands in separate rounds if the simulator reports `STALE_ROUTE_VERSION` for later commands).
- `issued_at_sim_time` = snapshot `sim_time`.
- `based_on_tick` and `based_on_world_version` = snapshot values exactly.
- Never reuse `command_id` or `idempotency_key` across decisions.
- Max 500 commands per decision; the bridge emits at most a few commands per truck per round.

## 6. Experiment lifecycle and error handling

| Situation | Handling | Experiment status |
| --- | --- | --- |
| All bins collected (simulator returns stop reason `all_bins_collected`) | Finish run, store metrics | COMPLETED |
| Decision `done = true` (`decision_app_done`) | Finish run, store metrics | COMPLETED |
| Max rounds reached (`max_rounds`) | Finish run, store metrics | COMPLETED |
| User cancel | Stop before next round, call finish, store partial metrics | CANCELLED (or COMPLETED with `stop_reason = manual_stop`? Choose: status CANCELLED, metrics stored if finish succeeded) |
| HTTP 409 `STALE_DECISION` / `STALE_WORLD_VERSION` / `INVALID_WORLD_VERSION` | Refetch snapshot, rebuild decision from new state (up to 3 attempts in the same round) | continues; counted in `relay_errors` as info? Keep `conflict_retries` in stats, not errors |
| HTTP 409 `NO_ACTIVE_RUN` / `RUN_MISMATCH` | Stop, finish not possible | FAILED, `error_code = SIMULATOR_RUN_LOST` |
| HTTP 422 `UNSUPPORTED_CONTRACT_VERSION` or malformed body | Stop, finish run | FAILED, `error_code = SIMULATOR_CONTRACT_ERROR` |
| HTTP 401/403 | Stop, finish run | FAILED, `error_code = SIMULATOR_AUTH_ERROR` |
| HTTP 429 | Wait `Retry-After` seconds (max 60) once per call, retry the call | continues |
| Connection error / timeout on snapshot | Retry per GET policy; if still failing, stop | FAILED, `error_code = SIMULATOR_UNREACHABLE` |
| Connection error on POST command/tick | No blind retry; mark failed and best-effort finish | FAILED, `error_code = SIMULATOR_UNREACHABLE` |
| Command-level rejection (accepted=false, e.g. `ROAD_BLOCKED`, `CAPACITY_EXCEEDED`) | Record result detail in `relay_errors` list? Store in per-round log summary (`command_rejections`), update bridge model, continue with fresh snapshot | continues; repeated identical rejections (≥ 5 same code for same truck) → mark bin/edge in memory as blocked/excluded |
| Redis lock busy (another experiment on same instance) | Leave job PENDING and requeue after 10 s (Celery retry, max 180 retries) | PENDING |
| Unexpected exception | Release lock, best-effort finish run, store error | FAILED, `error_code = INTERNAL_ERROR` |

Cancellation flag: API sets `simulation_experiments.status = CANCELLED` request flag in Redis `cancel:experiment:{id}`; runner checks before each round and between HTTP calls.

After each run:

- `POST /api/v1/runs/{run_id}/finish`; then `GET /api/v1/runs/{run_id}`. The stored run record contains `metrics` with `simulator_facts`, `system_reported`, `evaluator_metrics` (the run bundle shape returned by `GET /runs/{id}`). Extract:
  - `metrics_simulator_facts` ← `metrics.simulator_facts` (copy as-is)
  - `metrics_evaluator` ← `metrics.evaluator_metrics` (copy as-is; simulation-only data)
  - `system_reported` ← `metrics.system_reported`
  - `stop_reason` ← `stop_reason` from run or local runner reason
  - `result_bundle` ← sanitized JSON export (public simulator facts; no token)
- If finish fails (run already interrupted), still store locally known errors and metrics if `GET /runs/{id}` works.

## 7. Timeouts, idempotency, and conflicts summary

- Connect timeout 3 s, read timeout configurable per instance (default 15 s, max 120 s).
- SMS's own experiment `Idempotency-Key` prevents duplicate experiments on client retry; each simulator command uses deterministic-per-round unique IDs, so a retried HTTP request after network uncertainty would replay stored result instead of double-applying (`idempotent_replay`). The runner still does not auto-retry POSTs; idempotency protects future retry logic and manual replays.
- Conflict retries are bounded (3 per round). If conflicts repeat, the experiment fails with `SIMULATOR_CONFLICT`.
- Requests are never sent with production tokens or user data. Only `system_name`, `algorithm_version`, `random_seed`, plan (`scenario_names`, `events`), public snapshot-derived data, and contract commands.

## 8. Experiment storage and comparisons

- Experiments store the plan, settings, algorithm version, simulator/contract versions, stop reason, round count, raw metric groups, relay errors, error details, and sanitized run bundle in `simulation_experiments.result_bundle`.
- `POST /simulator-experiments/compare` returns raw rows side by side; no score, rank, or winner (matching the simulator's methodology).
- Production entities and simulation experiments share no tables except `municipalities` (ownership) and `users` (creator). Deleting an experiment never affects production data; deleting production bins/routes never affects experiments (simulation IDs are plain strings).

## 9. Failure modes and limits (declared, not hidden)

- Simulator has one world and one active run. Experiments on one instance run strictly one at a time. A developer running the simulator dashboard manually will conflict with a running experiment (409 `NO_ACTIVE_RUN`/active run). UI shows "Simulator is busy".
- Scenario or city-profile state changes made by another user on the simulator host are outside SMS control. Experiments activate the requested city profile when `city_profile_id` is set; if omitted, the current simulator world is used (displayed in the experiment form).
- Simulator auto relay is not used. The simulator dashboard can still auto-call any decision URL separately.
- `events` custom payloads are validated against simulator rules before the run. The simulator validates again on its side.
- Reference to existing simulator files for exact field types: `simulator/contracts/public-world.schema.json`, `decision-response.schema.json`, `command.schema.json`, `command-result.schema.json`, `openapi-integration.yaml`.
- No change to the simulator repository is needed or allowed.
