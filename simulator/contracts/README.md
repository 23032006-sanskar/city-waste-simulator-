# City Waste Simulator integration contract (v1)

Contract version: **1.0** (see `VERSION`).

This folder is the published contract between the simulator and any tested
decision system. The simulator owns the world and executes commands; it never
decides which bin, truck or route is best.

## Files

| File | Meaning |
| --- | --- |
| `VERSION` | Contract version string. |
| `public-world.schema.json` | Shape of `GET /api/v1/world/snapshot`. |
| `decision-response.schema.json` | Shape the decision system returns to the simulator. |
| `command.schema.json` | One command object inside a decision response. |
| `command-result.schema.json` | Shape of `POST /api/v1/commands` response. |
| `event.schema.json` | One raw public event record. |
| `scenario.schema.json` | Scenario document shape (`POST /scenarios/load`, `/api/v1/scenarios/validate`). |
| `openapi-integration.yaml` | Short OpenAPI 3 description of the v1 routes. |

The JSON Schema files are generated from the Pydantic models in
`api/schemas/v1_schemas.py`. After a model change run:

```bash
.venv314/Scripts/python.exe scripts/export_contract_schemas.py
```

## Endpoints

- `GET /api/v1/world/snapshot` — canonical public world snapshot.
- `GET /api/v1/world/changes?since_sequence=N` — incremental events and observations plus current state.
- `GET /api/v1/observations?since_sequence=N&bin_id=&source=` — raw observations (sensor and worker).
- `GET /api/v1/events?since_sequence=N&type=` — raw public events.
- `POST /api/v1/commands` — send one decision response, get one result per command.
- `GET /api/v1/meta`, `GET /api/v1/health` — contract metadata.
- `POST /api/v1/runs`, `POST /api/v1/runs/{run_id}/finish`, `GET /api/v1/runs`, `GET /api/v1/runs/{run_id}` — runs.
- `POST /api/v1/benchmark/auto` and `POST /api/v1/benchmark/auto-start` — contract auto relay.
- `GET /api/v1/runs/{run_id}/export?format=json|csv` — run bundle and event timeline.
- `POST /api/v1/runs/compare` — raw metric comparison of stored runs.
- `POST /api/v1/runs/{run_id}/replay` — reset the world and load the saved plan (no decision commands are replayed).
- City profiles: `GET /api/v1/city-profiles`, `POST /api/v1/city-profiles/validate`, `POST /api/v1/city-profiles/import`, `POST /api/v1/city-profiles/{name}/activate`.

## Common metadata

Every snapshot and decision response carries `contract_version`, `run_id`,
`scenario_id`, `tick`, `sim_time` (ISO-8601 with `+05:30` offset by default),
`world_version` (monotonic), `decision_id` (decisions) and `sequence` numbers
on observations and events. Timestamps alone are not cursors; use `sequence`
or `since_sequence`.

## Command vocabulary

| Type | Required fields | Effect |
| --- | --- | --- |
| `DISPATCH_TRUCK` | `truck_id`, `target_node_id` | Records a dispatch; does not move. |
| `SET_ROUTE` | `truck_id`, `route.road_node_path` | Commits the supplied node path without changes. |
| `MOVE_ONE_STEP` | `truck_id` | Moves one edge along the committed path. |
| `COLLECT_BIN` | `truck_id`, `bin_id` | Collects at the current node if physically valid. |
| `RETURN_TO_DEPOT` | `truck_id`, optional `route.road_node_path` | Commits a return path to the depot. |
| `CANCEL_UNSTARTED_TASK` | `truck_id` | Cancels a route before the first move only. |

Every command needs `command_id`, `type`, `run_id`, `decision_id`, `truck_id`,
`expected_route_version`, `issued_at_sim_time` and `idempotency_key`.

A decision response also has `based_on_tick`, `based_on_world_version`,
`decision_id`, `done`, `commands`, optional `explanation` (untrusted text) and
optional `telemetry` (untrusted self-reported numbers).

## Rules the simulator enforces

- Paths must start at the truck's current node, use existing roads, respect
  one-way roads, and never use blocked or flooded (`WATERLOGGED`) roads.
- A truck must be `AVAILABLE` (not broken, delayed, in maintenance or moving)
  for dispatch/route/collect. Collection needs the truck at the bin's node,
  enough capacity, an `ACCESSIBLE` bin and a compatible waste type.
- `expected_route_version` must equal the truck's current `route_version`
  (exposed in the snapshot). Stale decisions get `STALE_ROUTE_VERSION`.
- `based_on_tick` must equal the current tick, or the whole decision gets a
  structured `409 STALE_DECISION`.
- A repeated `command_id` with the same payload returns the stored result and
  repeats no physical action (`idempotent_replay: true`). The same
  `command_id` with a different payload is rejected with `COMMAND_ID_CONFLICT`.
- A blocked or flooded road invalidates affected paths; the simulator never
  invents a replacement route.
- Rejections carry a `reason_code`, for example `ROAD_BLOCKED`,
  `ROAD_IMPASSABLE`, `WRONG_WAY`, `CAPACITY_EXCEEDED`, `BIN_INACCESSIBLE`,
  `INCOMPATIBLE_VEHICLE`, `DEPOT_CLOSED`, `TRUCK_UNAVAILABLE`,
  `STALE_ROUTE_VERSION`, `TRUCK_NOT_AT_LOCATION`, `INVALID_PATH`.
- HTTP `409` is used for run/state conflicts (`NO_ACTIVE_RUN`, `RUN_MISMATCH`,
  `STALE_DECISION`, `INVALID_WORLD_VERSION`); HTTP `422` is used for malformed
  payloads and `UNSUPPORTED_CONTRACT_VERSION`.

## What the decision input never contains

No hidden ground truth (`actual_fill_pct`, `actual_fill_kg`,
`actual_sensor_condition`, fill rates), no future scenario actions, no
evaluator report, no internal seed values, and no computed decision (no score,
ranking, candidate list, priority, confidence, fill estimate or route).

The legacy endpoints (`/city/state`, `/bins`, `/trucks`, `/observations`,
`/events`, `/dispatch`, `/route`, `/move`, `/collect`, `/return-to-depot`,
`/runs/*`, `/benchmark/auto-run`) stay available for the existing dashboard
and older tester tools. The legacy auto-test payload keeps its factual
`report` section for compatibility; the v1 relay never sends it.
