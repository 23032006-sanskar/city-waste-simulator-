# Architecture

City Waste Simulator is a deterministic world simulator. It applies raw
disturbances and mechanical commands. It never decides which bin, truck or
route is best.

## Layers

| Layer | Modules | Job |
| --- | --- | --- |
| Domain | `domain/` | Plain records: city graph (nodes, roads), bins, trucks, enums. |
| Engines | `engines/` | Clock, bin fill (`simulation_engine.py`), sensor faults (`sensor_engine.py`), `world_version.py`. |
| Events | `events/` | Event types and append-only `EventStore`. `world_event_engine.py` applies raw disturbances. |
| Observations | `observations/` | Append-only observation store (sensor readings and worker reports). |
| Scenarios | `scenarios/` | Strict loader and scheduled disturbance engine. |
| Commands | `commands/` | `command_engine.py` checks and executes truck commands. `contract_service.py` owns v1 decisions, idempotency and conflicts. |
| Ground truth | `ground_truth/` | Hidden real fill and sensor condition. Never imported by public routes or `benchmark/public_snapshot.py`. |
| Evaluation | `evaluation/` | Offline factual report from hidden truth (legacy `/evaluation/report` only). |
| Benchmark | `benchmark/` | Run storage, public snapshot, facts, metrics, comparison, replay, contract relay. |
| Security | `security/` | Outbound URL validation (`outbound.py`) and rate limiters (`ratelimit.py`). |
| Adapters | `adapters/` | HTTP relay to a decision app (`generic_rest.py`). |
| API | `api/routers/` | Legacy routes at `/...` and versioned routes at `/api/v1/...`. Schemas in `api/schemas/`. |
| City import | `city_profiles/` | Parse, validate and activate city profiles (GeoJSON/CSV/JSON/YAML). |
| Dashboard | `dashboard/index.html` | Single-page UI: Leaflet street map plus SVG schematic, plans, runs, manual. |

## Public and hidden boundary

- Public data: nodes, roads, bins, trucks, depots, clock, weather, raw sensor
  observations, worker observations, public events, command results.
- Hidden data: real fill %, real fill kg, real sensor condition, fill rates,
  future scenario actions, evaluator report, synthetic seeds.
- `benchmark/public_snapshot.py` builds the v1 snapshot from public stores
  only. It does not import `ground_truth`.
- The v1 auto relay sends only the public snapshot and accepts only mechanical
  commands. The legacy `/benchmark/auto-run` keeps its old factual `report`
  field for compatibility.

## State and versioning

- `WorldVersion` is a counter on `app.state.world_version`. It bumps on every
  event emit, tick, scenario load, disturbance and hidden sensor change.
- `EventStore` and `ObservationStore` assign a monotonic `sequence` to each
  record. UI and apps poll with `since_sequence`; timestamps are not cursors.
- v1 timestamps append the time zone offset (`SIM_TIMEZONE_OFFSET`, default
  `+05:30`).
- A truck has a `route_version` that bumps when its route is set, moved,
  invalidated or cancelled. Commands carry `expected_route_version`.
- A run pins `run_id` and decisions carry `decision_id`, `based_on_tick` and
  `based_on_world_version`. A decision with a tick that does not match, or a
  world version that is ahead or behind the current version, is rejected with a
  conflict instead of being applied to a changed world.
- One shared `run_lock` serializes state changes and consistent public reads
  across ticks, commands, raw events, scenario loads, resets, profile switches
  and run lifecycle operations. External HTTP relay calls happen outside the
  lock; stale checks reject decisions made against an old snapshot.
- `RunStore` has its own lock, atomic file replace and corrupt-file recovery.

## Determinism

- Sensor faults are deterministic per bin, condition and tick.
- City profiles without supplied ground truth get a synthetic hidden seed
  derived from the profile ID.
- Replay (`POST /api/v1/runs/{id}/replay`) resets the world and loads the saved
  plan (scenarios and custom events). It does not replay decision commands.
  Determinism holds for the same simulator version, plan and seeds.

## City profiles

`city_profiles/profile.py` parses a bundle (nodes, roads, bins, trucks, depots,
optional ground truth and scenarios), validates it, snaps bins to nodes and
builds a profile. Roads support GeoJSON LineString and MultiLineString geometry;
geometry lengths are used before the straight-line fallback, with explicit
warnings. One-way roads and disconnected-component warnings are preserved. `main.py` swaps `app.state` world objects on activation and
returns to the built-in world for `default`. Imported profiles live under
`city_profiles/` on disk.

## Startup and runtime safety

- On app start, any v1 run still marked `running` from a previous process is
  marked `interrupted`.
- Optional bearer auth (`SIM_API_TOKEN`) protects all non-GET requests except
  health.
- Rate limiters guard relay and run endpoints (429 with `Retry-After`).
- Outbound decision URLs follow `security/outbound.py` rules and all relays
  use `adapters/generic_rest.py` (validated URL, DNS re-check, peer check, no
  redirects, timeout, response size and JSON-depth caps).
- Request bodies have a configurable size cap; unhandled exceptions return a
  generic 500 response and are logged server-side.

## Source tree (key files)

```
main.py                     app wiring, middleware, recovery, profile world
api/routers/v1/             versioned contract routes
api/schemas/v1_schemas.py   Pydantic source of contract schemas
contracts/                  versioned JSON Schemas and OpenAPI summary
scripts/export_contract_schemas.py   regenerate JSON Schemas
scripts/build_city_profiles.py       regenerate demo and template profiles
benchmark/                  runs, snapshot, metrics, compare, replay, relay
city_profiles/              profile parser, demo and template bundles
examples/contract_decision_app.py    sample v1 decision app
docs/                       this guide set
```

## Limitations

- Single world, single active run, one process; no multi-user session isolation.
- In-memory event/observation logs and command idempotency caches grow until a
  world reset/restart; no retention policy is applied.
- No continuous traffic, weather, or vehicle-motion physics. Disturbances are
  scheduled raw facts, and the built-in world uses curated approximate road
  lengths rather than surveyed road geometry.
