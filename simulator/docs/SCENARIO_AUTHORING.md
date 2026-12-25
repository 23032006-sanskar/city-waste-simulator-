# Scenario Authoring

Scenarios are raw disturbances scheduled by tick. They never make decisions.
The loader is strict: unknown actions, unknown IDs, bad types and missing
fields are rejected with HTTP 422.

## File shape

```yaml
scenario:
  id: my_scenario
scripted_events:
  - {tick: 1, action: weather_change, params: {weather: HEAVY_RAIN}}
  - {tick: 2, action: flood_road, params: {road_id: R14, reason: WATERLOGGING}}
  - {tick: 3, action: bin_accessibility, params: {bin_id: B7, access_status: INACCESSIBLE, reason: LOCKED}}
```

Ticks are integers >= 1. Actions for the same tick run in file order. Scenario
IDs are free text. Library files live in `scenarios/library/` and are loaded by
name via `POST /scenarios/library/{name}` or in a run plan by `scenario_names`.

## Actions

| Action | Params (required in bold) | Effect |
| --- | --- | --- |
| `block_road` | **road_id**, `reason` | Closes the road. Active trucks on it stop; emits COMMAND_INVALIDATED. |
| `flood_road` | **road_id**, `reason` (default FLOODING) | Marks the road WATERLOGGED. It becomes impassable; active paths are invalidated. |
| `set_road_one_way` | **road_id**, `one_way` (default true), `reason` | Makes the road one-way from `start_node` to `end_node`, or restores two-way with `false`. |
| `traffic_change` | **road_id**, **traffic_state**, **current_travel_time_min** | Sets traffic (LOW, MEDIUM, HIGH, JAM) and travel time. |
| `accident` | **road_id**, `description` | Emits an ACCIDENT event. |
| `truck_breakdown` | **truck_id**, `reason` | Sets the truck to BROKEN. |
| `truck_status` | **truck_id**, **status**, `reason` | Sets AVAILABLE, DELAYED, UNAVAILABLE, MAINTENANCE or BROKEN. |
| `weather_change` | **weather** | Changes weather (for example CLEAR, RAIN, HEAVY_RAIN, HOT). |
| `bin_waste_dump` | **bin_id**, **added_kg** (0 < kg <= 100000), `reason` | Adds hidden fill up to capacity. Emits BIN_WASTE_DUMPED with public kg only. |
| `sensor_condition` | **bin_id**, **condition** | Sets NORMAL, NOISY, STUCK, SPIKE, DRIFT, WRONG_READING, OFFLINE or DELAYED. Silent: no public event. |
| `worker_observation` | **bin_id**, **reported_fill_pct** (0..100), `note` | Records a WORKER observation. It is a public report, not hidden truth. |
| `bin_accessibility` | **bin_id**, **access_status**, `reason` | Sets ACCESSIBLE, INACCESSIBLE or REMOVED. COLLECT_BIN refuses inaccessible bins. |
| `depot_status` | **status**, `reason` | Sets depot OPEN or CLOSED. Return-to-depot refuses while closed. |
| `generation_multiplier` | **multiplier** (0 < x <= 50), `location_type`, `reason` | Scales hidden bin fill generation, optionally for one location type. |

## Discovery and validation

- `GET /api/v1/scenarios/actions` — list action names.
- `GET /api/v1/scenarios/library` — list library scenarios.
- `POST /api/v1/scenarios/validate` — body is the scenario document; returns
  `valid`, `scenario_id`, `scheduled_actions` or 422 with detail.
- Legacy: `POST /scenarios/load`, `POST /scenarios/library` (save YAML),
  `POST /scenarios/library/{name}` (load), `GET /scenarios/current`.

The dashboard scenario builder and manual controls still cover the original
disturbance actions. New actions can be used through the API, YAML files and
run plans (`events: [{"tick": 1, "action": "flood_road", "params": {...}}]`).

## Adding to a running test

Use `POST /runs/active/scenario` or `POST /runs/active/event` (legacy timer
flow) to add disturbances while a run is active. They take effect from the next
step. The v1 run plan accepts `scenario_names` and `events` at start.

## Library examples added in this upgrade

- `scenarios/library/flood_and_one_way.yaml`
- `scenarios/library/sensor_fault_and_worker.yaml`
- `scenarios/library/depot_closure_and_delay.yaml`

## Notes and limits

- New disturbance events (`ROAD_FLOODED`, `ROAD_DIRECTION_CHANGED`,
  `BIN_ACCESS_CHANGED`, `TRUCK_STATUS_CHANGED`, `DEPOT_STATUS_CHANGED`,
  `GENERATION_CHANGED`, `WORKER_OBSERVATION_RECORDED`) are stored in the event
  log and appear in the v1 snapshot. The legacy `/events?type=` filter accepts
  only the legacy event type names; filter new types on the client.
- Scenario actions run after bin fill and sensors in the tick order, so a
  sensor condition set at tick N affects readings from tick N+1.
- Scenario IDs must match the library file stem for run plans.

## Combined plans and limits

Multiple library scenarios and custom events can be combined in one run. Actions
are sorted by tick and applied in stable order; the same plan, seed and simulator
version produce the same events and observations. Scenario definitions are
limited to 1000 actions, ticks must be between 1 and 1,000,000, numeric fields
must be finite and within their documented bounds, and text fields are length-
limited and reject control characters. A combined plan can be validated before
use with `POST /api/v1/scenarios/validate`, and `POST /scenarios/load` rejects
invalid plans with 422 without loading partial state.
