# Intelligent Decision-Making Engine

The optimization engine is SMS's own production decision system. It lives in `backend/app/optimizer/` as a pure Python package. It has no database, HTTP, or Redis imports. Inputs are plain dataclasses. Same inputs and settings always give the same outputs (deterministic, sorted tie-breaks, no wall-clock or random state).

It is used in two places:

1. Production plans and reoptimization jobs (inside Celery worker).
2. Simulator experiments (in memory inside the adapter bridge, same code).

## 1. Package layout

```
app/optimizer/
├── __init__.py          public entry points: score_bins, predict_fill, optimize_plan, reoptimize_route
├── contracts.py         input/output dataclasses and enums
├── validation.py        input validation and data quality flags
├── graph.py             road graph, Dijkstra, A* (heuristic), blocked/one-way handling
├── prediction.py        fill-rate estimation, EWMA, time-of-day profile, time-to-overflow
├── priority.py          explainable priority score
├── routing.py           baseline multi-vehicle insertion + 2-opt + validation
├── reoptimize.py        dynamic reoptimization for remaining stops
└── version.py           ALGORITHM_VERSION = "sms-opt-1.0.0"
```

## 2. Input and output contracts

```python
@dataclass(frozen=True)
class GeoPoint:
    lat: float
    lng: float

@dataclass(frozen=True)
class RoadEdge:
    road_id: str
    start_node: str
    end_node: str
    distance_km: float
    travel_time_min: float
    one_way: bool
    blocked: bool          # road_status in {BLOCKED, WATERLOGGED}

@dataclass(frozen=True)
class Observation:
    reading_pct: float
    observed_at: datetime
    quality_flag: str      # OK, STALE, OUTLIER, SUSPECT, DUPLICATE

@dataclass(frozen=True)
class BinInput:
    bin_id: str            # production UUID or simulation bin_id
    code: str
    node_id: str           # nearest graph node (resolved by caller)
    waste_type: str
    capacity_kg: float
    importance: int        # 1..5
    access_status: str     # ACCESSIBLE, BLOCKED, TEMPORARILY_BLOCKED
    status: str            # ACTIVE, INACTIVE, MAINTENANCE
    location_type: str
    last_collected_at: datetime | None
    observations: tuple[Observation, ...]      # newest first, max 500
    open_complaint_severity: str | None        # max severity of open complaints
    is_demo: bool = False

@dataclass(frozen=True)
class VehicleInput:
    vehicle_id: str
    vehicle_type: str      # COMPACTOR, MINI_TRUCK, TIPPER
    capacity_kg: float
    allowed_waste_types: tuple[str, ...]
    start_node_id: str     # depot node
    shift_start: datetime
    shift_end: datetime
    driver_id: str
    team_id: str
    shift_id: str

@dataclass(frozen=True)
class PriorityWeights:
    fill: float = 0.25
    overflow_urgency: float = 0.20
    fill_rate: float = 0.10
    age: float = 0.15
    complaint: float = 0.15
    importance: float = 0.15

@dataclass(frozen=True)
class OptimizationSettings:
    weights: PriorityWeights
    service_minutes: int = 5
    max_shift_hours: float = 8.0
    horizon_minutes: int = 240       # planning horizon for urgency
    age_cap_hours: float = 72.0
    reference_fill_rate_pct_per_hour: float = 5.0
    travel_speed_override_kmph: float | None = None

@dataclass(frozen=True)
class OptimizationRequest:
    municipality_id: str
    plan_id: str | None
    route_id: str | None
    now: datetime
    graph_nodes: tuple[GeoPoint + node_id ...]   # NodeInput(node_id, lat, lng)
    roads: tuple[RoadEdge, ...]
    bins: tuple[BinInput, ...]
    vehicles: tuple[VehicleInput, ...]
    settings: OptimizationSettings
    # For reoptimization only:
    fixed_completed_bin_ids: tuple[str, ...] = ()
    current_positions: dict[str, str] = field(default_factory=dict)  # vehicle_id -> node_id
    remaining_bin_ids: tuple[str, ...] | None = None

@dataclass(frozen=True)
class BinPriority:
    bin_id: str
    score: float                  # 0..100
    components: dict[str, float]  # normalized 0..1 per component
    weights: dict[str, float]
    fill_pct_estimate: float
    confidence: float             # 0..1
    flags: tuple[str, ...]        # NO_DATA, LOW_CONFIDENCE, STALE, INACCESSIBLE, ...
    time_to_overflow_min: float | None

@dataclass(frozen=True)
class PlannedStop:
    bin_id: str
    sequence_order: int
    arrival_at: datetime
    service_minutes: int
    priority: BinPriority
    cumulative_load_kg: float

@dataclass(frozen=True)
class PlannedRoute:
    vehicle_id: str
    shift_id: str
    team_id: str
    driver_id: str
    depot_node_id: str
    stops: tuple[PlannedStop, ...]
    legs: tuple[RouteLeg, ...]   # road node paths per movement
    total_distance_km: float
    total_duration_min: float
    total_load_kg: float
    warnings: tuple[str, ...]

@dataclass(frozen=True)
class ExcludedBin:
    bin_id: str
    code: str
    reason: str                  # INACTIVE, INACCESSIBLE, NO_VALID_PATH, INCOMPATIBLE_VEHICLE, CAPACITY, TIME_WINDOW, NO_VEHICLE
    detail: str

@dataclass(frozen=True)
class OptimizationResult:
    algorithm_version: str
    routes: tuple[PlannedRoute, ...]
    excluded_bins: tuple[ExcludedBin, ...]
    priorities: tuple[BinPriority, ...]
    input_hash: str
    stats: dict[str, int | float]
```

The module validates all invariants and returns structured errors as values (`ValidationIssue`) rather than raising for business-level problems.

## 3. Data ingestion and validation

### 3.1 Inputs

Production loader (`app/modules/optimization/input_builder.py`) collects:

| Optimizer input | Source table |
| --- | --- |
| Bins, capacity, waste type, importance, access, status | `bins` filtered by plan wards and municipality |
| Observations (last 500 valid per bin, 14-day window for rates) | `bin_observations` where `quality_flag IN ('OK')` and `observed_at` within 14 days |
| Open complaint severity per bin | `complaints` where `bin_id` set and status in SUBMITTED/UNDER_REVIEW/ASSIGNED/IN_PROGRESS |
| Last collection time | latest `collection_records` with `verification_status IN ('PENDING_REVIEW','VERIFIED')` or `collection_tasks.completed_at` |
| Vehicles and depot nodes | `vehicles`, `depots`, `shifts` (one shift per vehicle in the plan window) |
| Road graph | `road_nodes` and `road_segments` for the municipality (imported through `POST /api/v1/roads/import`); closed segments are skipped, one-way flags are honored |

**Road data:** production routing uses the municipality road network stored in `road_nodes` and `road_segments` (defined in [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md)). The graph builder converts open segments to directed edges: both directions for two-way segments, one direction for one-way segments, and no edge for closed segments. A municipality without a road network cannot run optimization (job fails `ROAD_NETWORK_MISSING`).

Production loader details:
- Road nodes/segments for municipality with `is_closed = false` become edges; `one_way` respected.
- Bin `node_id` resolved by nearest road node within 200 m; if none → excluded with `NO_VALID_PATH`.
- Shifts selectable for plan window (overlapping plan window, status SCHEDULED, vehicle AVAILABLE or ASSIGNED to that shift).

Simulation loader (in `app/integrations/simulator/bridge.py`):
- From public snapshot `city.nodes` → `NodeInput` by `node_id` with lat/lng; `city.roads` → `RoadEdge` with `road_status in {BLOCKED, WATERLOGGED}` as blocked, `one_way`, `current_travel_time_min` as travel time; bins → `BinInput` with observations from snapshot `observations` for that bin (source SENSOR/WORKER) and `access_status`, `waste_type`, `capacity_kg`, `importance` default 3, `open_complaint_severity = None`; trucks with status `AVAILABLE` (or reachable MOVING truck handled by previous route steps) become vehicles with capacity, allowed waste types from `vehicle_type` mapping? Snapshot trucks do not expose `allowed_waste_types`; the bridge uses recorded mapping from prior `INCOMPATIBLE_VEHICLE` results or assumes all waste types allowed when vehicle type unknown. State this limitation and handle rejections by marking bin excluded for that truck.
- Hidden ground truth is never used.

### 3.2 Validation and quality flags

Validation runs per bin and returns flags (not silent drops):

| Rule | Action |
| --- | --- |
| No observations in 14 days | `NO_DATA`; fill estimate = historical average or 0 with confidence 0; keep candidate but low priority |
| Latest valid observation older than `stale_observation_minutes` (360 default) | flag `STALE`; reduce confidence; still use last level with rate projection, capped at 100 |
| reading < 0 or > 100 | reject observation as invalid input (`VALIDATION_ERROR`, skipped) |
| reading jumps > 60 points within 60 min without collection in between | `OUTLIER`; ignore for rate; keep for level only if no better data |
| duplicate timestamp/source | `DUPLICATE`; keep first |
| Bin status INACTIVE or MAINTENANCE | exclude with `INACTIVE` |
| `access_status != ACCESSIBLE` | exclude from routing with `INACCESSIBLE`; priority still computed for reporting |
| Unknown waste type or vehicle compatibility none | exclude with `INCOMPATIBLE_VEHICLE` |
| No road path from depot or between required nodes (directed graph) | exclude with `NO_VALID_PATH` |
| Invalid coordinates (NaN, out of range) | reject input row with `INVALID_COORDINATES` |
| Vehicle shift window invalid (end ≤ start or in the past) | exclude vehicle; if no vehicles left → job fails `NO_AVAILABLE_VEHICLES` |
| Vehicle capacity ≤ 0 | Exclude vehicle; if no vehicles remain, job fails `NO_AVAILABLE_VEHICLES`. |
| Estimated bin load `capacity_kg * fill_pct/100` exceeds a vehicle's whole capacity | Vehicle cannot serve that bin (the simulator rejects partial over-capacity collection with `CAPACITY_EXCEEDED`); try other compatible vehicles; if none fits, exclude bin with `CAPACITY`. |

## 4. Fill-level prediction

### 4.1 Fill estimate per bin

Let observations (valid, newest first) be `(t_i, y_i)` with `y_i` in percent.

1. **Latest level** `L0 = y_latest` adjusted to `now` with the current estimated rate `r_hat`: `L_now = min(100, L0 + r_hat * hours(t_now - t_latest))`.
2. **Fill rate** `r_hat` (percent points per hour) is computed robustly:
   - Build intervals between consecutive valid observations where `y_i >= y_{i+1}` (no collection between; if `y_i < y_{i+1}` a collection happened, discard that interval).
   - Rate per interval `(y_i - y_{i+1}) / hours(t_i - t_{i+1})`; discard intervals < 10 min (noise) or > 24 h (too sparse).
   - Use the weighted median of interval rates, weights = min(interval_hours, 6) to favor longer intervals; cap at `MAX_RATE_PCT_PER_HOUR = 20`.
   - If fewer than 2 valid intervals: use bin historical mean rate for the same time-of-day bucket over the last 14 days; if none: location-type prior rate table (config): RESIDENTIAL 1.2, MARKET 2.5, HOSPITAL 2.0, BUS_STAND 1.8, RAILWAY 2.0, EDUCATIONAL 1.5, INDUSTRIAL 1.0, PARK 1.0, OTHER 1.2 (%/h). Mark `PRIOR_RATE` flag.
3. **Exponential smoothing (EWMA)** for online updates when observations stream in: `L_t = alpha * y_t + (1 - alpha) * (L_{t-1} + r_hat * dt_hours)` with `alpha = 0.4`. Used when multiple new observations exist since last planning run (the observation series gives a smoothed level; the latest raw level stays the base for snapshot planning). For planning jobs, compute the EWMA over the series within the window and use the smoothed level at `t_latest`; if the series has fewer than 3 points, use raw `L0`.
4. **Time-of-day and day-of-week profile (hourly rates):** For each bin, aggregate observed rates by `(day_type, hour_bucket)` where day_type is weekday/weekend and hour_bucket is a 3-hour block (8 blocks). Compute multiplier `m = median_r(bucket) / median_r(all)` clipped to [0.5, 2.0], using buckets with at least 3 samples; else 1.0. Predicted rate `r_pred = r_hat * m` for the horizon's time buckets (weighted average of the next 3-hour blocks over `horizon_minutes`).
5. **Predicted fill at horizon** `H`: `F_H = min(100, L_now + r_pred * H_hours)`.
6. **Time to overflow:** if `L_now >= 100` → 0 min. Else if `r_pred <= 0.01` → `None` (treated as very long, urgency 0). Else `T_overflow = (100 - L_now) / r_pred` hours → minutes.

Validation of predictor: backtesting script computes MAE and bias of 1-hour and 3-hour ahead predictions on historical observations per municipality; results are shown in job stats and in a model card in `docs/`? Keep a `BacktestReport` returned by a CLI script `scripts/backtest_prediction.py` used in tests, not a runtime feature.

ML future approach (not in v1): HistGradientBoostingRegressor on features (hour, weekday, location type, waste type, 24 h lag levels, 24 h lag rates, recent collections). Training data from `bin_observations` joined with collections; walk-forward validation by time; model artifacts versioned in S3 with a `model_version` recorded on each prediction; monitoring of MAE drift and fallback to the statistical predictor. No ML code or claims in v1.

## 5. Priority scoring

All components normalized to [0, 1]:

| Symbol | Component | Formula |
| --- | --- | --- |
| F | Fill level | `clamp(fill_pct_estimate / 100, 0, 1)` |
| U | Overflow urgency | if `T_overflow is None`: 0; else `clamp(1 - T_overflow_min / horizon_minutes, 0, 1)` (full bin → 1) |
| R | Historical fill rate | `clamp(r_hat / reference_fill_rate_pct_per_hour, 0, 1)`; `r_hat` and the reference are in percent points per hour; default reference 5.0 %/h, configurable in settings |
| A | Age since last collection | `clamp(hours_since_last_collection / age_cap_hours, 0, 1)`; if no history: 1.0 and flag `NO_COLLECTION_HISTORY` |
| C | Complaint severity | max open complaint on bin: CRITICAL 1.0, HIGH 0.75, MEDIUM 0.5, LOW 0.25, none 0 |
| I | Location importance | `(importance - 1) / 4` → 0, 0.25, 0.5, 0.75, 1.0 |

Weights default: `F 0.25, U 0.20, R 0.10, A 0.15, C 0.15, I 0.15` (sum 1.0). Weights are configurable per municipality in `municipalities.settings.priority_weights` or per job in `optimization_jobs.settings`. The API rejects weights outside [0, 1] or not summing to 1.0 (±0.001). All weights and component values are stored in the explanation.

Sensor confidence `S ∈ [0,1]` is computed as:

- Start 1.0.
- Fresh valid observation (age ≤ 1 h): no penalty.
- Age > 1 h: multiply by `max(0.3, 1 - (age_hours - 1) / 24)`; age > 24 h → 0.3 cap; stale flag → max 0.3.
- No observations: 0.0.
- Latest observation flagged OUTLIER/SUSPECT: × 0.6.
- Readings noisy by > 25 points in last hour without collection: × 0.7.

Final score with confidence fallback:

```
evidence = wF*F + wU*U + wR*R + wA*A + wC*C + wI*I
fallback = 0.5*A + 0.3*I + 0.2*C
score = 100 * (S * evidence + (1 - S) * fallback)
```

Rationale: when sensor data is weak, the score falls back toward age, location importance, and complaints instead of trusting bad fill readings. Flags: `NO_DATA` (S=0), `LOW_CONFIDENCE` (S < 0.5), `STALE`, `INACCESSIBLE`, `NO_COLLECTION_HISTORY`.

Edge cases:

- Full bin (`fill = 100`): `U = 1`, `F = 1`, overflow time 0.
- Rate 0 bin with old age: score driven by A, C, I.
- INACCESSIBLE bin: score computed and reported, but excluded from route candidates with reason `INACCESSIBLE`.
- Complaint on a bin with no sensor: confidence is 0, so the fallback keeps the complaint term `0.2*C`; citizen reports still raise priority for non-IoT bins.
- New bin with no data and no complaints: low score, sorted last by tie-break.

Tie-break order: higher score, then earlier `T_overflow`, then older `last_collected_at`, then `bin_id` lexicographic (stable). This makes output deterministic.

Worked example: bin with L=82%, r_hat=4%/h, horizon 240 → T=4.5 h=270 min? `T = (100-82)/4 = 4.5 h = 270 min > 240` → U = clamp(1 - 270/240,0,1) = 0. F=0.82, R=4/5=0.8, A=0.5 (36 h/72), C=0.75 (HIGH complaint), I=0.75 (importance 4). Weights default: evidence = 0.25*0.82 + 0.20*0 + 0.10*0.8 + 0.15*0.5 + 0.15*0.75 + 0.15*0.75 = 0.205 + 0 + 0.08 + 0.075 + 0.1125 + 0.1125 = 0.585. With S=0.9: fallback = 0.3 + 0.225 + 0.15 = 0.675; wait fallback = 0.5*A + 0.3*I + 0.2*C = 0.25+0.225+0.15=0.625. score = 100*(0.9*0.585 + 0.1*0.625) = 100*(0.5265+0.0625)=58.9. Good.

## 6. Routing

### 6.1 Shortest paths

- Graph: directed edges from `RoadEdge`; for non-one-way roads add both directions; skip blocked edges. Edge weight = `travel_time_min`; secondary = `distance_km` for tie-break.
- **Dijkstra** with `heapq` from each unique source (vehicle start, each depot, each candidate bin) over the directed graph. Cache path and cost in a dict. Complexity `O((V + E) log V)` per source; for ≤ 500 bins and ~200 nodes this is instant.
- **A\***: implemented with Euclidean heuristic (haversine distance / max speed) for single-pair queries (reoptimization from current position). Used only when a single pair is needed; Dijkstra is the default baseline.
- Unreachable pair → no path; bin excluded when unreachable from any feasible vehicle.
- Path reconstruction gives `node_path` and per-leg distances/times; `RouteLeg` holds `from_node`, `to_node`, `node_path`, `distance_km`, `duration_min`. Estimated arrival = shift start + cumulative driver time; check `arrival + service_minutes <= shift_end`.

### 6.2 Baseline algorithm (v1): priority-ordered greedy insertion with 2-opt

Why this baseline: simple to explain, deterministic, respects all hard constraints, good enough for hundreds of bins, and easy to benchmark against the simulator. Advanced VRP heuristics (Clarke-Wright savings, regret insertion, OR-Tools) are future work and must be benchmarked against this baseline with the simulator before replacing it.

Pseudocode:

```
function optimize_plan(request):
    validate inputs, build graph, drop blocked edges
    predictions = predict_fill(bins)
    priorities = score_bins(bins, predictions, weights)
    candidates = bins where status ACTIVE and access ACCESSIBLE
    exclude unreachable/incompatible with reasons
    sort candidates by (score desc, T_overflow asc, age desc, bin_id asc)

    routes = [Route(v) for v in feasible_vehicles]   # each starts/ends at its depot
    for bin in candidates:
        feasible_assignments = []
        for route in routes:
            vehicle = route.vehicle
            if bin.waste_type not in vehicle.allowed_waste_types: continue
            if route.load + est_load(bin) > vehicle.capacity_kg: continue
            best_pos, best_delta = best_insertion(route, bin)
                # tries every position in the stop sequence;
                # delta = added travel time (prev->bin->next) - (prev->next)
                # simulated arrival times must keep shift_end feasible
            if best_pos exists:
                feasible_assignments.append((route, best_pos, best_delta))
        if not feasible_assignments:
            exclude bin with reason (CAPACITY | TIME_WINDOW | INCOMPATIBLE_VEHICLE | NO_VEHICLE)
            continue
        choose assignment with minimum delta / priority? -> minimum delta,
            tie-break: lower route index, lower position
        insert bin into route at best_pos, update load and arrival schedule

    for each route:
        improve with 2-opt within the route (reverse segment if total travel time decreases
            and time windows/capacity stay feasible); repeat until no improvement or 50 passes
        recompute arrival times, metrics, legs

    return OptimizationResult(routes, excluded_bins, priorities, input_hash, stats)
```

Insertion cost details:
- Travel time uses `shortest_path(prev_node, bin_node).time + shortest_path(bin_node, next_node).time - shortest_path(prev_node, next_node).time`. Loading all-pairs between candidate bins and stops is precomputed lazily with cache.
- `est_load(bin) = bin.capacity_kg * fill_pct_estimate / 100` (kg). If `est_load(bin) > vehicle.capacity_kg`, vehicle cannot serve this bin alone → assignment skipped for that vehicle; if no vehicle fits → excluded `CAPACITY`.
- Arrival schedule is recomputed from shift start: depot start, travel, service, ..., return to depot (include return travel time in duration and shift end check).
- 2-opt: reverse sub-sequence `[i..j]` when symmetric time saved; respects one-way paths because each leg is recomputed with Dijkstra on the directed graph. Capacity unchanged by reorder; shift end must stay feasible.
- Determinism: sorted inputs, stable loops, no random.

Complexity: `O(B^2 * V + B * V * K)` with B bins, V vehicles, K positions; for B=500 and V=20 worst case ~5M cheap operations plus cached shortest paths, under a few seconds in Python. Job limit: reject plans > 1000 candidate bins with `TOO_MANY_BINS`.

### 6.3 Route validation (post-check)

`validation.py` exposes `validate_route(route, request)` used after optimization, manual edits, and before approval/publish:

- Each leg path starts at previous node, ends at next node, every edge exists, respects one-way, has no blocked edge.
- Cumulative estimated load ≤ vehicle capacity.
- Every bin waste type allowed by vehicle.
- Every bin ACTIVE and ACCESSIBLE.
- Arrival + service ≤ shift end; return to depot included.
- Stop count equals tasks; sequence numbers 1..N unique.
- Every stop bin unique per route.
- Returns list of `ValidationIssue` with codes; empty list = feasible.

### 6.4 Failure handling

- Optimizer returns `OptimizationResult` with `excluded_bins` and route warnings; job `SUCCEEDED` even if some bins are excluded (summary shows reasons).
- No vehicles → job `FAILED` with `NO_AVAILABLE_VEHICLES`.
- No candidate bins → `FAILED` with `NO_CANDIDATE_BINS`.
- Validation error on inputs → `FAILED` with `INVALID_INPUT` and detail.
- Unhandled exception → `FAILED` with `INTERNAL_OPTIMIZER_ERROR`, logged with stack trace, no partial route writes (transaction rollback).

## 7. Dynamic reoptimization

### 7.1 Triggers

| Trigger | Source | Default policy |
| --- | --- | --- |
| Road blockage incident linked to an active route | `incidents` | Creates recommendation PENDING_APPROVAL |
| Vehicle breakdown | `incidents` | Creates recommendation PENDING_APPROVAL |
| Supervisor/manager requests reoptimize on active route | API | PENDING_APPROVAL |
| New HIGH/CRITICAL complaint? | complaints | Does not auto-trigger in v1; supervisor can request |
| Bin overflow reported | observations/incidents | No auto-trigger in v1 |

Policy: `municipalities.settings.reoptimize_policy = "ALWAYS_APPROVAL"` (default, and the only v1 value). Automatic application is not implemented in v1. A future `AUTO_LOW_IMPACT` policy would need explicit opt-in and separate tests; it is not part of this release.

### 7.2 Reoptimization algorithm

Inputs: source route `R`, current vehicle positions (`current_node_id` from driver location or last completed stop node), completed task IDs, remaining stops, current blocked edges (from incidents and road closures), remaining shift time from `now`.

```python
def reoptimize_route(request):
    completed = set(request.fixed_completed_bin_ids)
    remaining = request.remaining_bin_ids or [s.bin_id for s in source_route.stops if s.bin_id not in completed]
    drop completed bins from candidates
    rebuild graph excluding currently blocked/closed edges
    recompute priorities with current time and data
    keep each vehicle at its current node; remaining capacity = capacity - load_already_collected
    remaining_time = shift_end - now (must be > 0)
    run greedy insertion (same as optimize_plan) on remaining candidates with:
        - vehicles with no remaining time are excluded (vehicle stuck -> all its remaining bins redistributed)
        - bins unreachable from current positions excluded with NO_VALID_PATH
        - capacity uses remaining capacity
        - arrival schedule starts at now from current node
    run 2-opt per new route
    produce new route version(s):
        - same shift/vehicle if original still usable; extra routes for redistributed bins need free vehicles/shifts (or fail with NO_VEHICLE)
        - parent_route_id = source route id, version_no = source.version_no + 1
        - copy route geometry, new tasks for remaining bins, mark origin REOPTIMIZATION
    return result with a diff summary (unchanged stops, added/removed stops, delta distance/time/load)
```

Behavior for incidents:

- ROAD_BLOCKAGE: mark affected road edges blocked. If source route path uses any blocked edge, reoptimize; else no route change needed, record "no impact".
- VEHICLE_BREAKDOWN: vehicle unavailable from now; redistribute its remaining stops to other available vehicles/shifts; if impossible, report excluded bins for human decision.
- CAPACITY exhaustion: remaining stops of full vehicle redistributed.
- Shared approval: new route PENDING_APPROVAL; old route remains PUBLISHED/IN_PROGRESS. Approval + publish supersedes old route in one transaction (unfinished old tasks cancelled with `ROUTE_SUPERSEDED`, remaining copied stops already present in new route; completed tasks stay on old route). Driver/workers are notified.

### 7.3 Reoptimization guarantees

- No completed stop is moved or duplicated.
- No unapproved change affects an active route.
- Old route always remains auditable in its final state.
- If reoptimization cannot serve every remaining bin, the result lists excluded bins and the approver decides (skip, manual route, or cancel).

## 8. Reproducibility and explainability

- `input_hash = sha256(canonical_json({bin_ids, priorities inputs, observation timestamps+values, edges, vehicles, settings, now rounded to minute}))`. Stored on job/experiment. Same hash + version = same output.
- Each task keeps `priority_explanation` JSON: components, weights, confidence, flags, fill estimate, T_overflow, arrival estimate.
- `ALGORITHM_VERSION` bumps on any formula or algorithm change; jobs and experiments store the version. Comparisons only make sense at the same version (UI shows version next to each result).
- Telemetry reported to simulator via decision `telemetry`: `{ "optimization_calls": n, "decision_rounds": n }` only. Never production facts or hidden data.

## 9. Simulator bridge (in-memory)

The bridge converts snapshot → `OptimizationRequest` (each round, using current tick as `now`) and optimizer result → contract commands:

1. For each snapshot truck that is `MOVING` with a remaining route, the bridge plans moves along its committed path to the next stop using `MOVE_ONE_STEP` commands (one per round) and `COLLECT_BIN` when the truck is at the bin node.
2. For `AVAILABLE` trucks with no active route, the bridge runs `optimize_plan` with vehicles = available trucks (capacity from snapshot, allowed waste types tracked from previous rejections, max rounds horizon), then emits `DISPATCH_TRUCK`, `SET_ROUTE` (road_node_path from Dijkstra legs, ≤ 500 nodes, chunked routes if needed), and later `COLLECT_BIN` when at the bin's node.
3. Every response echoes `contract_version`, `run_id`, `based_on_tick`, `based_on_world_version`, unique `decision_id`, `done` when all accessible bins are collected or no truck can act.
4. Contract rejections (`ROAD_BLOCKED`, `ROAD_IMPASSABLE`, `CAPACITY_EXCEEDED`, etc.) are recorded; the bridge updates its in-memory model (mark edge blocked, reduce remaining capacity) and the next round re-plans from the fresh snapshot. A rejection never ends the experiment unless it repeats without progress or the simulator returns HTTP 409 conflict (stale version handled by refetching snapshot and rebuilding the decision).
5. Hidden ground truth is never available to the bridge.

See [SIMULATOR_INTEGRATION.md](SIMULATOR_INTEGRATION.md) for HTTP details.

## 10. Benchmarking with the simulator

- Experiments run the same `ALGORITHM_VERSION` against the same city profile, scenario names, events, seed, and max rounds.
- Compare raw `simulator_facts` and `evaluator_metrics` rows side by side. SMS adds no composite score and no winner label.
- To compare a new algorithm version, run both versions as separate experiments with identical plan inputs and settings; store both; compare.
- Known simulator limits: one active run per simulator instance; relay is pull-driven by SMS; simulator does not retry decisions.
