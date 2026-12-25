# API Contract (v1)

Contract version: `1.0`. Base path: `/api/v1`. Legacy routes stay unchanged.

Schemas: `contracts/*.schema.json` (generated from
`api/schemas/v1_schemas.py`). Summary OpenAPI: `contracts/openapi-integration.yaml`.
Run `.venv314/Scripts/python.exe scripts/export_contract_schemas.py` after a
model change.

## Version and metadata

- `GET /api/v1/health` — health, simulator version, contract version.
- `GET /api/v1/meta` — contract version, simulator version, allowed command
  types, timezone offset, deployment mode.

## Public reads

| Route | Purpose |
| --- | --- |
| `GET /api/v1/world/snapshot` | Canonical public snapshot: `contract_version`, `run_id`, `scenario_id`, `tick`, `sim_time`, `world_version`, `simulator_version`, `city`, `bins`, `trucks`, `depots`, `observations`, `events`, `constraints`. |
| `GET /api/v1/world/changes?since_sequence=N` | Events and observations with `sequence > N`, plus current state. |
| `GET /api/v1/observations?since_sequence=&bin_id=&source=` | Raw observations. `source` is `SENSOR` or `WORKER`. |
| `GET /api/v1/events?since_sequence=&type=` | Raw public events. |

Trucks include `route_version` and `remaining_route`. Bins include
`waste_type` and `access_status`. Roads include `one_way`, `road_status`,
`geometry` (normalized list of `[lng, lat]` lines, or null) and
`distance_source` (`configured`, `explicit`, `geometry_estimate` or
`straight_line_estimate`). Depots include `status` (`OPEN` or `CLOSED`).

The snapshot never contains hidden fill, hidden sensor condition, future
scenario actions, evaluator metrics, seeds or any decision (no score, rank,
priority, candidate list, fill estimate or recommended route).

## Tick

`POST /api/v1/simulation/tick` advances the clock by one step (default 5
minutes). Bins fill, sensors read, scenario actions for the tick fire.
Trucks move only when a command moves them.

## Decision submission

`POST /api/v1/commands` accepts one decision response:

```json
{
  "contract_version": "1.0",
  "run_id": "RUN-...",
  "decision_id": "DEC-1",
  "based_on_tick": 4,
  "based_on_world_version": 12,
  "done": false,
  "commands": [
    {
      "command_id": "CMD-1",
      "type": "DISPATCH_TRUCK",
      "run_id": "RUN-...",
      "decision_id": "DEC-1",
      "truck_id": "T1",
      "target_node_id": "N2",
      "expected_route_version": 0,
      "issued_at_sim_time": "2026-01-01T08:00:00+05:30",
      "idempotency_key": "DEC-1:CMD-1"
    }
  ],
  "telemetry": {}
}
```

Optional fields: `explanation` (text), `telemetry` (self-reported numbers),
`route` on route commands. `telemetry` and `explanation` are untrusted data
and are stored separately from simulator facts.

Response: `decision_id`, `run_id`, `world_version`, `tick`, `sim_time`,
`results` (one per command), and a `summary`.

Each result has `command_id`, `type`, `accepted`, `executed`, `reason_code`,
`detail`, `resulting_truck_state`, `resulting_route_version`,
`event_sequence`, `idempotent_replay`.

### Command types

| Type | Extra fields | Effect |
| --- | --- | --- |
| `DISPATCH_TRUCK` | `target_node_id` | Records dispatch. Does not move. |
| `SET_ROUTE` | `route.road_node_path` | Commits the supplied node path as given. |
| `MOVE_ONE_STEP` | none | Moves one edge along the committed path. |
| `COLLECT_BIN` | `bin_id` | Collects at the current node if valid. |
| `RETURN_TO_DEPOT` | optional `route.road_node_path` | Commits a return path to the depot. |
| `CANCEL_UNSTARTED_TASK` | none | Cancels a route before the first move. |

`HOLD_TRUCK` is not implemented.

Every command needs `command_id`, `type`, `run_id`, `decision_id`, `truck_id`,
`expected_route_version`, `issued_at_sim_time` and `idempotency_key`.

### Checks and reason codes

- Path must start at the truck's current node, use existing roads, respect
  `one_way`, and never use `BLOCKED` or `WATERLOGGED` roads. Codes:
  `INVALID_PATH`, `ROAD_BLOCKED`, `ROAD_IMPASSABLE`, `WRONG_WAY`.
- Truck must be `AVAILABLE` for dispatch, route and collect. Codes:
  `TRUCK_NOT_FOUND`, `TRUCK_UNAVAILABLE`, `TRUCK_BROKEN`, `TRUCK_NOT_AT_LOCATION`.
- Collect needs truck at the bin node, enough capacity, an accessible bin and
  a compatible waste type. Codes: `BIN_NOT_FOUND`, `CAPACITY_EXCEEDED`,
  `BIN_INACCESSIBLE`, `INCOMPATIBLE_VEHICLE`.
- Depot operations fail with `DEPOT_CLOSED` when the depot is closed.
- Cancel works only before the first move: `NO_ACTIVE_TASK`,
  `TASK_ALREADY_STARTED`.
- `expected_route_version` must equal the truck's current `route_version`:
  `STALE_ROUTE_VERSION`.

Rejected commands do not change the world. They are recorded as results and
logged as `COMMAND_FAILED` events. A blocked or flooded road invalidates an
active path; the simulator stops the truck and never invents a new route.

### Idempotency and conflicts

- Same `command_id` and same payload: stored result returned, no second
  physical action, `idempotent_replay: true`.
- Same `command_id`, different payload: `COMMAND_ID_CONFLICT`.
- Same `idempotency_key`, different payload: `IDEMPOTENCY_KEY_CONFLICT`.
- Unknown or inactive run: HTTP 409 `NO_ACTIVE_RUN` or `RUN_MISMATCH`.
- `based_on_tick` not equal to current tick: HTTP 409 `STALE_DECISION`.
- `based_on_world_version` ahead of the world: HTTP 409 `INVALID_WORLD_VERSION`.
- `based_on_world_version` behind the current world version: HTTP 409 `STALE_WORLD_VERSION`. A fresh snapshot is required after any event, command result or tick.
- Route paths and command strings are bounded (`road_node_path` max 500 nodes, decision commands max 500, negative/invalid values rejected with 422).
- Unknown `contract_version`: HTTP 422 `UNSUPPORTED_CONTRACT_VERSION`.

## Runs, relay, export, compare, replay

| Route | Purpose |
| --- | --- |
| `POST /api/v1/runs` | Start a manual run. Body: `system_name`, optional `scenario_name`/`scenario_names`, `events`, `algorithm_version`, `random_seed`. |
| `POST /api/v1/runs/{run_id}/finish` | Stop the run and save facts. |
| `GET /api/v1/runs`, `GET /api/v1/runs/{run_id}` | List or read runs. |
| `DELETE /api/v1/runs/{run_id}` | Delete a finished run. |
| `POST /api/v1/benchmark/auto` | Synchronous relay run against a decision URL. |
| `POST /api/v1/benchmark/auto-start` | Background relay run. |
| `GET /api/v1/runs/{run_id}/export?format=json\|csv` | JSON run bundle or CSV event timeline. |
| `POST /api/v1/runs/compare` | Body `{ "run_ids": [...] }`. Raw facts side by side. |
| `POST /api/v1/runs/{run_id}/replay` | Reset world and load the saved plan. No decisions are replayed. |

Relay body: `decision_url`, `max_rounds`, `round_delay_ms`,
`stop_when_all_collected`, plus the run plan fields. The relay sends only the
public snapshot. It accepts only contract commands. Both v1 and legacy relay
routes use `GenericRestAdapter` (no redirects, timeout, response size cap,
JSON depth cap, peer address re-check, SSRF URL rules).

## Scenarios and city profiles

- `GET /api/v1/scenarios/actions` — list action names.
- `GET /api/v1/scenarios/library` — list library files.
- `POST /api/v1/scenarios/validate` — strict validation, 422 with detail.
- `GET /api/v1/city-profiles`, `POST /api/v1/city-profiles/validate`,
  `POST /api/v1/city-profiles/import`,
  `POST /api/v1/city-profiles/{name}/activate`.

## Auth, limits, errors

- Set `SIM_API_TOKEN`. Non-GET requests then need
  `Authorization: Bearer <token>` (health is open). Wrong or missing token is
  401.
- Relay and run routes are rate limited per minute. A limited caller gets
  429 with `Retry-After: 60`.
- Error bodies are `{"detail": ...}` for HTTP errors or JSON with
  `reason_code` and `detail` for contract conflicts. Request bodies over
  `SIM_MAX_REQUEST_BYTES` (default 5 MB) get HTTP 413. Unhandled server errors
  return a generic HTTP 500 body without internal details.
- Reads stay public for local dashboard use; writes require the token when set.
  Do not expose this single-session simulator directly to an untrusted network.

## Legacy routes

`/city/state`, `/bins`, `/trucks`, `/observations`, `/events`,
`/simulation/tick`, `/simulation/reset`, `/dispatch`, `/route`, `/move`,
`/collect`, `/return-to-depot`, `/evaluation/report`, `/scenarios/*`,
`/controls/*`, `/runs/*`, `/benchmark/auto-run` stay available. Legacy auto
payloads keep the factual `report` for older tools; v1 never sends it.

## Legacy routes and single-session behavior

Legacy routes keep their old shapes, but write operations share the same mechanical
command engine and the same global state lock. Legacy auto/one-call relays now
use `GenericRestAdapter`, so URL validation, response caps, timeouts and
redirect rejection apply there too.

The application has one active world and at most one active run. Concurrent
HTTP requests are serialized for state-changing operations by a shared lock;
this prevents inconsistent versions and file races, but it is not multi-user
isolation. Event and observation logs are in-memory and grow for the life of a
world reset.
