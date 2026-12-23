# Smart Waste Collection Dynamic Routing — Master Instructions and Handover

**Repository:** `C:\Users\sansk\OneDrive\Desktop\smart-waste-system\simulator`  
**Document purpose:** Preserve the user's approved simulator plan, completed work, verification history, and remaining work. Treat this as the project handover/source-of-truth brief for any future developer or coding agent.  
**Last consolidated:** 2026-12-21  
**Last verified test baseline:** `.venv314/Scripts/python.exe -m pytest -q --basetemp "$TEMP/sws-pytest-tmp"` → **108 passed, 2 warnings** (the warnings are third-party FastAPI/Starlette `httpx` deprecation warnings; they are not test failures).

---

## 1. Non-negotiable project identity

This repository is **only the simulator / world generator** for the Smart Waste Collection Dynamic Routing project.

The simulator creates and maintains a difficult, changing, imperfect waste-collection world. A separate external intelligence system consumes simulator facts and chooses what to do. That external system is not part of this repository.

The architectural contract is:

```text
Simulator creates world conditions/problems
        ↓
Simulator exposes world state, observations, and raw events
        ↓
External intelligence system makes a decision
        ↓
External intelligence sends an imperative command
        ↓
Simulator validates and mechanically executes or rejects it
        ↓
Simulator reports the factual outcome
```

The simulator must **never** turn into the external intelligence system.

### The simulator is allowed to

- Maintain city/world state and simulation time.
- Maintain hidden ground truth.
- Generate and accumulate waste.
- Generate raw sensor/manual observations and sensor faults.
- Generate traffic changes, road blockages, accidents, weather changes, truck breakdowns, hospital events, and multiple simultaneous disturbances.
- Load/run deterministic scenarios that create predefined disturbances.
- Emit and retain raw events.
- Receive, record, validate, execute, reject, and invalidate externally supplied commands.
- Record factual simulation history.
- Generate a separate, read-only/offline evaluation report from recorded facts and hidden ground truth.

### The simulator is forbidden from doing

- Estimating, predicting, smoothing, or interpolating bin fill.
- Calculating confidence, risk, priority, severity aggregation, or scores that drive an action.
- Selecting bins, candidate bins, trucks, targets, or assignments.
- Calculating VRP, A*, Dijkstra, shortest paths, best/optimal routes, route optimization, detours, rerouting, or replanning.
- Deciding when to re-plan or issuing/queueing/retrying a command autonomously.
- Recommending an action or deciding what an external intelligence system should do.
- Producing analysis-derived compound events such as `SYSTEM_CRITICAL`, `CITYWIDE_EMERGENCY`, `MULTIPLE_CRITICAL_EVENTS`, `HIGH_PRIORITY_SITUATION`, or `SYSTEM_STRESS`.
- Changing the world because of an expected/assumed intelligence response.

Names may vary, but the underlying behavior is equally forbidden. For example, a score followed by an automatic choice is still decision logic even if it is not named `risk` or `priority`.

---

## 2. Six-way taxonomy

Keep these concepts distinct everywhere in code, API models, tests, and documentation.

| Concept | Meaning | Examples |
| --- | --- | --- |
| **World state** | Current public physical state of the simulated world. | Truck at node `N7`; road `R21` blocked; truck `T3` broken. |
| **Ground truth** | Hidden simulator state. It must not appear in normal intelligence-facing APIs. | `actual_fill_pct`, actual fill rate, `actual_sensor_condition`. |
| **Observation** | A raw sensor/manual report, possibly incomplete/noisy/faulty. | `sensor_reading_pct = 74.2`, timestamp, sensor/bin identity. |
| **Event** | A factual occurrence. | `ROAD_BLOCKED`, `ACCIDENT`, `TRUCK_BREAKDOWN`, `COMMAND_FAILED`, `COLLECT_COMPLETED`. |
| **Command** | An imperative instruction provided by the external intelligence system. | Dispatch a specified truck; execute a supplied path; move one hop; collect a stated bin. |
| **Decision** | Reasoning that chooses which command to send. | Routing, prioritization, assignment, forecast, recommendation. **This belongs outside this repository.** |

---

## 3. Public-API and ground-truth isolation rules

Normal simulator endpoints may expose only legitimate public world facts, raw observations, raw events, and command outcomes. Examples include roads, nodes, traffic, weather, truck position/status/load, bin metadata, current time, raw sensor readings, manual readings, and event records.

The normal public endpoints must not expose ground truth or intelligence-derived fields through direct fields, nested models, debug data, logs returned from APIs, or implicit serialization. In particular, do not expose these through `/bins`, `/trucks`, `/city/state`, `/roads`, `/observations`, `/events`, `/weather`, `/time`, or equivalent normal endpoints:

- `actual_fill`, `actual_fill_pct`, `actual_fill_kg`, `actual_fill_rate`
- `actual_sensor_condition`
- true future scenario events
- `confidence`, `estimated_fill`, `predicted_fill`, `risk`, `priority`
- `candidate_bins`, `assigned_truck`, `optimized_route`, `reroute_recommended`
- `recommended_action`, `best_truck`, `best_bin`, `best_route`, `alternate_route`
- evaluation score, decision quality, route optimality, missed-event/prediction metrics, or ground-truth comparisons

Ground truth is allowed to change when a physical command succeeds (for example, collection). A command response may expose only an explicitly legitimate observable physical outcome, such as collected weight if the established command contract supports it; it must not dump unrelated hidden state.

### Non-IoT observation rule

A non-IoT bin must not be given a fabricated current fill merely because it would be useful. It may have historical/manual observations if the existing model supports them. Do not estimate, interpolate, smooth, or predict missing observations.

---

## 4. Engineering and workflow rules

1. The current repository and tests are authoritative. Inspect them before making design changes; do not blindly follow a prompt where it conflicts with existing approved architecture.
2. Preserve working phases. Extend the architecture; do not rewrite `SimClock`, `CityGraph`, public bin/truck models, `GroundTruthStore`, `SimulationEngine`, `SensorEngine`, `ObservationStore`, the event system, the scenario engine, or existing API contracts unless a minimal change is genuinely required.
3. Before implementation, run `py -m pytest -q`. Do not proceed with unrelated implementation if the baseline is failing.
4. Add dedicated tests for newly added behavior. Do not delete, skip, weaken, or alter old tests merely to accommodate a flawed implementation.
5. If a test fails, inspect the actual root cause, make the smallest correct fix, rerun the affected tests, then rerun the full suite.
6. Keep behavior deterministic: same initial state + random seed + scenario + command sequence must produce the same observable world evolution/event/observation/result sequence where the existing architecture guarantees determinism.
7. Preserve independent simultaneous events. Five disturbances at the same tick must create five independent raw effects/events and must not be aggregated.
8. Prefer small Python modules, FastAPI/Pydantic conventions already present, YAML configuration where appropriate, in-memory stores, deterministic logic, and pytest.
9. Do **not** add databases, Kafka, Redis, Celery, Kubernetes, message brokers, microservices, distributed queues, or other unnecessary infrastructure.
10. Do not automatically start a future phase merely because the preceding work is complete.

---

## 5. Phase plan and requirements

### Phase 1 — City foundation and simulation clock (complete)

The simulator provides the foundational city graph/configuration and a deterministic simulation clock.

### Phase 2 — Public entities and hidden ground truth (complete)

Bins and trucks are represented with public models separated from hidden ground truth. `GroundTruthStore` owns actual fill/sensor condition and remains isolated from ordinary public APIs.

### Phase 3 — Waste accumulation, ticking, and collection (complete)

Waste evolves as simulation time advances. The existing collection implementation changes the appropriate physical/ground-truth state. Command execution must reuse these mechanics rather than rewriting collection logic.

### Phase 4 — Sensor simulation and observations (complete)

Raw sensor observations are generated from the hidden world. Bins `B7` and `B14` have **NORMAL ground-truth sensor conditions** in configuration. Their intended fault behavior remains inside `SensorEngine`/observation generation; the seed ground truth must not be corrupted to encode that behavior.

### Phase 5 — Dynamic world state and raw events (complete)

The event/world system creates raw factual disturbances. It supports road blocking, traffic changes, accidents, truck failures, weather changes, and independent event storage/querying. It does not prioritize or analyze them.

Required/implemented raw event behavior:

- Road status and traffic state are world facts.
- Accidents, road blockages, truck failures, and weather changes are independent events.
- Event history is append-only/in-memory and uses deterministic IDs.
- Public event retrieval is factual only.

### Phase 6 — Scenario engine (complete)

The scenario engine is a deterministic **problem-generation** mechanism:

- A declarative YAML-compatible definition contains a scenario ID and scheduled actions.
- The loader validates structure, tick values, supported actions, parameters, and entity references when applicable.
- Invalid scenarios/actions/references fail clearly; they are never silently ignored.
- At a scheduled tick, each action executes exactly once.
- Multiple same-tick actions remain independent.
- Scenarios can invoke only supported simulator world-generation mechanisms, not a decision/solver action.
- No scenario action may reroute, optimize, assign, select, prioritize, estimate, predict, calculate confidence/risk/VRP/A*, or recommend.
- A clean/reset run must not retain executed actions from a previous independent run.

The existing action set is intentionally small and based on Phase 5 support: `block_road`, `traffic_change`, `accident`, `truck_breakdown`, and `weather_change`. Do not add a dynamic sensor-fault scenario action unless the actual event/sensor architecture is extended intentionally and tested; the Phase 4 B7/B14 behavior is currently observation-side.

### Phase 7 — Command execution engine (complete)

The command engine behaves mechanically: inspect current world state once, then execute **exactly the supplied command** or return a structured failure. It never improves, queues, retries, reroutes, or substitutes a command.

Approved implemented command concepts:

| Command | Mechanical responsibility |
| --- | --- |
| `DispatchCommand` / `POST /dispatch` | Make a caller-chosen available truck ready for the caller-supplied target/action. It does not select a truck, target, or route. |
| `RouteCommand` / `POST /route` | Commit an exact supplied node path. It validates the stated path and executes only its stated hops. |
| `MoveCommand` / `POST /move` | Move one hop along the already caller-supplied/committed route. No path planning. |
| `CollectCommand` / `POST /collect` | Collect only when physical preconditions hold, including the truck being at the bin node and capacity constraints. It does not move the truck or choose a substitute. |
| `ReturnToDepotCommand` / `POST /return-to-depot` | Use a caller-supplied exact path. When the established contract omits a path, the only allowed fallback is mechanical reversal of the truck's actual travelled path—not pathfinding. |

#### Exact-route rule

If the caller sends `[N4, N7, N9, N12]`, the simulator must execute precisely `N4 → N7 → N9 → N12`. It must never replace this with another/shorter/safer path, remove nodes, add nodes, or use a different truck.

#### Command validation and failure rules

Validate against the current raw world state and fail loudly/structurally when impossible. Existing reason codes include the established equivalents of:

- `TRUCK_NOT_FOUND`
- `TRUCK_UNAVAILABLE`
- `TRUCK_BROKEN`
- `TRUCK_NOT_AT_LOCATION`
- `BIN_NOT_FOUND`
- `INVALID_PATH`
- `ROAD_BLOCKED`
- `CAPACITY_EXCEEDED`

An impossible command must not silently wait, retry, queue, partially repair itself, reroute, choose another entity, or proceed unless existing explicit command semantics require a partial operation.

For API failures, use the established structured 409 response convention with factual fields such as `accepted: false`, `reason_code`, and `detail`.

Every rejected command must emit a raw `COMMAND_FAILED` event containing factual command/world details such as command ID/type, truck ID where applicable, reason code, timestamp, and relevant raw state. It must never include a recommendation, alternate route, priority, risk, or confidence.

#### Mid-route invalidation rule

If a supplied route becomes physically impossible because an upcoming edge is blocked:

1. Stop at the last successfully reached node.
2. Update only the factual truck state (the existing implementation uses `BLOCKED_ON_ROUTE`).
3. Mark the committed path invalidated.
4. Emit `COMMAND_INVALIDATED` with factual command ID/type, truck ID, `ROAD_BLOCKED`, blocked road/edge, current node, and remaining path.
5. Stop and wait for a new externally supplied command.

No detour, reroute, automatic continuation, automatic dispatch, or recommendation is allowed.

### Phase 8 — Evaluation, run recording, and final integration (complete)

Phase 8 is implemented in the `evaluation/` package (`evaluation/reporting.py`) and exposed through `GET /evaluation/report` (`api/routers/evaluation_router.py`). It is an **offline/read-only simulator-side reporting concern**, not a solver and not a live intelligence endpoint. The numbered requirements below are the approved specification that the implementation follows.

Required minimal behavior:

1. Audit existing `EventStore`, `ObservationStore`, `GroundTruthStore`, scenario state, command engine/history, simulation state/history, and APIs first. Reuse those stores rather than duplicating event/observation/ground-truth history.
2. Add the smallest in-memory run recorder only for data that is not already recorded, especially factual commands received and their accepted/rejected results.
3. For each received external command, retain factual data such as command ID, type, simulation timestamp, truck ID when relevant, original payload, acceptance/rejection, reason code if any, and execution result. Do not store or generate a `decision`/quality/recommendation field.
4. Add `GET /evaluation/report` only if it is missing. This route is explicitly a separate offline/side-channel report; normal public endpoints must not depend on it or return its information.
5. The report may read hidden ground truth, command records, event history, observation history, world history, and scenario identity only to report after/during a controlled evaluation run.
6. The report must be read-only. It must never modify the clock, world state, ground truth, sensor state, scenario state, command validator, traffic, truck state, or event/observation sequence, and must never feed data back into the live simulation.
7. Use factual metrics only, derived from already available facts, for example:
   - simulation duration/timestamp range
   - scenario ID and number of scenario actions executed
   - number of observations
   - events by raw type
   - commands received, accepted, rejected, failures, invalidations
   - successful collections
   - factual current/count state such as roads blocked or trucks broken
8. Do not create a routing/decision score, an optimal route, best truck/bin, route quality, recommended action, confidence, priority, risk, or prediction system.
9. Add Phase 8 tests for command run recording, report correctness, report read-only behavior, normal API/ground-truth isolation, reset/run isolation, deterministic reports, independent simultaneous events, and an end-to-end predetermined flow:

```text
clean simulation → load scenario → advance tick → raw events →
predetermined external command → execute/reject → factual history →
evaluation report
```

10. If no comprehensive scenario already exists, add one deterministic demonstration scenario with supported overlapping disturbances (for example road blockage, traffic change, accident, truck breakdown, weather change, plus normal waste accumulation). Do not invent unsupported action types merely to make the scenario look broader. It must not contain solve/route/assign/prioritize/optimize/recommend actions.

Phase 8 must preserve all Phase 1–7 behavior and stop after its complete verification. The user did **not** authorize automatically beginning another phase. The completed Phase 8 preserved all Phase 1–7 behavior; full verification is **92 passed, 2 warnings** (see Section 6 and Section 10).

### Phase 9

No approved Phase 9 implementation exists in the project instructions available at the time of this handover. Do not invent or start one automatically. If a future request mentions Phase 9, inspect actual project documentation/tests and request/confirm its concrete scope before implementing it.

---

## 6. Work completed in the repository

### Earlier recovery and Phase 1–4 compatibility fixes

The original Claude-generated project was preserved and a complete backup was created before modifications:

`C:\Users\sansk\project-backups\simulator-pre-recovery-backup-20260821`

The backup must not be deleted without the user's explicit instruction.

Applied fixes:

- `engines/simulation_engine.py`: `sensor_engine` and `observation_store` became optional to retain backward-compatible construction behavior.
- `config/bins_trucks_config.yaml`: B7 and B14 hidden ground-truth sensor conditions were restored to `NORMAL`.
- `engines/sensor_engine.py`: the B7/B14 fault behavior was correctly retained in observation generation through `_FAULTY_SENSOR_BIN_IDS = {"B7", "B14"}` rather than hidden ground truth.

Result after recovery/fixes: **66 tests passed**.

### Phase 5 implementation

Created:

- `events/__init__.py`
- `events/event.py`
- `events/event_store.py`
- `events/world_event_engine.py`
- `api/schemas/event_schemas.py`
- `api/routers/events_router.py`
- `tests/test_phase5.py`

Modified:

- `main.py`
- `api/schemas/city_schemas.py`
- `api/routers/city_router.py`

Delivered event types initially covering road blockage, traffic changes, accidents, truck breakdowns, and weather changes; deterministic in-memory event IDs; event querying; raw public weather state; and six Phase 5 tests.

Verification after Phase 5: **72 tests passed**.

### Phase 6 implementation

Created:

- `scenarios/__init__.py`
- `scenarios/scenario.py`
- `scenarios/scenario_loader.py`
- `scenarios/scenario_engine.py`
- `tests/test_phase6.py`

Modified:

- `engines/simulation_engine.py`
- `main.py`

Delivered strict, YAML-compatible scenario loading; scheduled, one-time deterministic action execution; entity/action/parameter validation; and integration with the Phase 5 world event engine. Eight Phase 6 tests cover valid/malformed scenarios, invalid actions/references, exact timing/one-time execution, same-tick independence, determinism, and public-contract boundary checks.

Verification after Phase 6: **80 tests passed**.

### Phase 7 implementation

Created:

- `commands/__init__.py`
- `commands/command_engine.py`
- `api/schemas/command_schemas.py`
- `api/routers/commands_router.py`
- `tests/test_phase7.py`

Modified:

- `domain/truck.py` — added factual `TruckStatus.BLOCKED_ON_ROUTE`.
- `events/event.py` — added `COMMAND_EXECUTED`, `COMMAND_FAILED`, `COMMAND_INVALIDATED`, and `COLLECT_COMPLETED` raw events.
- `events/world_event_engine.py` — added road-block listener registration so active routes invalidate immediately when a relevant road is blocked.
- `main.py` — command engine/router wiring and invalidation listener registration.
- `api/routers/trucks_router.py` — documentation/read-only public view consistency after physical truck changes.

Delivered deterministic command IDs (`CMD-000001`, etc.), exact caller-supplied route execution, one-hop movement, physical collection based on existing Phase 3 mechanics, return-to-depot paths/factual reversal only, structured command rejection, failure events, and immediate mid-route invalidation with no rerouting.

Phase 7 targeted testing: **10 tests passed**.  
Full verification after Phase 7: **90 passed, 1 warning**.

### Phase 8 implementation (complete)

Implemented after the handover:

- `evaluation/__init__.py`, `evaluation/reporting.py` — read-only factual report built from the existing `EventStore`, `ObservationStore`, `GroundTruthStore`, simulation clock, scenario state, and command history. It reuses those stores and does not duplicate them.
- `api/routers/evaluation_router.py` — `GET /evaluation/report` (separate offline/side-channel route; normal public endpoints do not depend on it).
- `tests/test_phase8.py` — Phase 8 tests for command run recording, report correctness, report read-only behavior, normal API/ground-truth isolation, reset/run isolation, deterministic reports, independent simultaneous events, and the end-to-end predetermined flow.
- Ten deterministic YAML demonstration scenarios in `scenarios/library/`, served by `GET /scenarios/library`, `POST /scenarios/library/{name}`, and `GET /scenarios/current`.
- `POST /controls/event` — manual raw disturbance injection for the five supported simulator disturbance actions.
- `main.py` — `GET /` redirects to `/dashboard/`; `/dashboard/` is a public-API-only dashboard in a guided "simple view": 4 plain summary cards (bins with reading over 70%, fullest bin by raw reading, closed roads, broken trucks), offline SVG city map (plain-word legend, bin % labels, truck status words), "Step forward 5 minutes" button, scenario picker with friendly names, "What is happening" plain-sentence event list, and five "Add an event" buttons. The technical tools (raw events, evaluation report, scenario builder, single/batch controls) are in "⚙ Advanced for testers". Shows public facts only; no decisions.

Verification after Phase 8: **92 passed, 2 warnings** (`.venv314/Scripts/python.exe -m pytest -q --basetemp "$TEMP/sws-pytest-tmp"`).

### Later user-requested testing additions (complete)

Added after Phase 8 at the user's request, staying raw-only with no decision logic:

- `POST /controls/events` (`api/routers/controls_router.py`) — inject a list of raw disturbances in order. Each item is independent; the response reports `accepted`, `rejected`, and per-item results with `event_id`/`event_type`/`timestamp` or an error. Existing `POST /controls/event` is unchanged.
- `POST /scenarios/library` (`api/routers/scenarios_router.py`) — validate a scenario with the strict `ScenarioLoader`, then save it as `scenarios/library/<name>.yaml`. Names use lowercase letters, digits, `_` or `-` (max 40). A duplicate name returns 409 unless `overwrite: true`. Unsupported/decision actions, unknown entities, and bad ticks return 422 and write no file.
- Dashboard — Controls tab has an event list (`Add to list`, then `Inject all`); Scenarios tab has a "Create a scenario" builder (rows of tick + action + params) that saves and loads the new scenario.
- Tests — `tests/test_custom_scenarios.py` covers batch injection (order, partial rejection, unknown action), saving/loading/reusing custom scenarios, invalid definitions and names, and overwrite behavior. Full suite after these additions: **108 passed, 2 warnings**.

### Benchmark and manual additions (user-requested, complete)

Added later at the user's request so this simulator can be shared on GitHub as a testing platform for any waste management decision app. Still facts only; no decision logic in the simulator:

- `main.py` — state setup moved into `_init_simulator_state(app)`; `app.state.reset_world` rebuilds a clean world; `app.state.run_store` is created once and kept across resets.
- `POST /simulation/reset` (`api/routers/simulation_router.py`) — reset the world to a clean start (tick 0, empty events/observations, clear scenario, trucks/bins back to config).
- `benchmark/` package — `run_store.py` (JSON file store at `benchmark/runs.json`), `facts.py` (builds the same public facts as the HTTP API and factual run metrics including total collected kg), `auto_runner.py` (mechanical relay that POSTs public facts to an external decision URL, applies the returned simulator commands `/dispatch`, `/route`, `/move`, `/collect`, `/return-to-depot`, ticks once per round unless the app answers `done: true`, and records relay errors). The relay decides nothing itself and sends no hidden truth.
- `api/routers/benchmark_router.py` — `POST /runs/start` (checks no active run, validates scenario, resets world, loads library scenario, starts real-time timer), `POST /runs/{run_id}/finish` (snapshots factual metrics), `GET /runs` (`{active_run, runs}`), `GET /runs/{run_id}`, `DELETE /runs/{run_id}`, `POST /benchmark/auto-run` (start + relay + finish in one call). One active run at a time (409). Run records include `scenario` (library file name), `scenario_id`, `wall_seconds`, `sim_ticks_advanced`, `sim_minutes_elapsed`, commands, collections, `collected_weight_kg`, roads blocked, trucks broken, scenario actions, `events_by_type`, and `relay_errors` when present. No score, rank, or winner is calculated.
- Dashboard — top bar now has **? Manual** next to **⚙ Advanced for testers** (the old Test & Compare view was removed later at the user's request). Simple view gained a **Reset world** button. Manual is a 13-section in-app guide (words, screen, simple view, add events, scenarios with all 10 described, advanced tools, manual testing steps with curl example, auto-test decision URL contract with example endpoint, results meaning, API cheat sheet, rules, FAQ). Test & Compare has a start form (system name, scenario, manual or auto mode with URL / max rounds / delay), live timer panel, Finish test button, results table, scenario filter, three bar charts (time, collections, kg), CSV download, and delete.
- `tests/test_benchmark.py` — 9 tests: reset, run lifecycle and metrics, validation, persistence across app instances, delete rules, auto relay success + public-facts-only payload, bad app responses, unreachable URL, bad URL and active-run conflict. Full suite after the plan/timer update: **128 passed, 2 warnings**.
- `examples/decision_app.py` — small standalone example decision app (standard library `http.server`) that answers `POST /decide` on `http://127.0.0.1:9000` and returns simulator commands to collect bin B1 with truck T1. Not imported by the simulator; for trying auto-test mode right away. Manual section 9 and README explain how to run it.

### Plan and timer additions (user-requested, complete)

- **Multi-scenario + multi-event plans:** `POST /runs/start`, `POST /runs/start-auto` and `POST /benchmark/auto-run` accept `scenario_names` (many library scenarios) and `events` (`{tick, action, params}`, each with a road, bin, truck or weather target). Actions merge and run in tick order. Old `scenario_name` still works.
- **Bin event:** new raw action `bin_waste_dump` (`{bin_id, added_kg, reason?}`) adds hidden fill to a chosen bin (capped at capacity) and emits `BIN_WASTE_DUMPED` showing only `{bin_id, added_kg, reason}`. Allowed in plans/scenarios and `POST /controls/event`.
- **Start/stop timer:** `POST /runs/start-auto` resets the world, loads the plan, starts the timer and calls the decision URL in a background thread. `POST /runs/{run_id}/finish` is Stop timer: sets the stop event, joins the loop (no more commands/ticks) and returns the final result. `GET /runs/active/progress` returns live facts (elapsed seconds, step, bins taken, collections, kg).
- **Auto-stop when all trash cans are taken:** the auto relay stops with `stop_reason: "all_bins_collected"`; manual runs auto-finish after an accepted `/collect` when every bin has a COLLECT_COMPLETED event in the run. Other stop reasons: `manual_stop`, `decision_app_done`, `max_rounds`, `relay_error`. Run records add `bins_collected`, `total_bins`, `stop_reason`, `scenario_names`, `custom_events`.
- **Dashboard Simple view:** Step 1 adds many scenarios; Step 2 adds many events on roads/bins (click on map or pick from list) with a step number; Step 3 starts the timer (Auto URL or Manual API), shows live timer/trash cans taken and a Stop timer button, and shows the final result (trash cans taken out of 16, kg, time, steps, stop reason). Manual updated.
- **Saved plan & repeat:** every run stores `plan: {scenarios, events}`; API can repeat by sending the saved fields back. `POST /simulation/reset` is blocked (409) while a run is active and the dashboard Reset world button is disabled.
- **Tests:** `tests/test_plan_timer.py` covers bin waste events, combined plans, plan validation, saved plan + repeat, reset blocking, auto-stop on all bins (auto and manual), manual stop, and done:true.

### Live additions and dashboard cleanup (user-requested, complete)

- **Test & Compare removed:** the dashboard view, nav button, results table, charts, CSV download, plan filter and Repeat plan button are gone. Simple view (with the final result box) and the fact APIs `/runs*` and `/benchmark/auto-run` stay.
- **Add a scenario or event while a test runs:** `POST /runs/active/scenario` and `POST /runs/active/event` add to the active run only (409 when no test runs). A live scenario's actions start from the next step; a live event uses the given tick, moved to the next step if missing or passed. Both validate through the scenario loader, append to the run `plan`, and record the change in `live_additions`. `ScenarioEngine.add_actions` appends shifted actions under an RLock.
- **Dashboard Simple view is now 5 steps:** Step 4 "Add a scenario or an event while the test runs" turns on during an active run (add scenario now; add event after N steps with road/bin list or map click). Chips show what was added; the final result box lists live additions.
- **Tests:** `tests/test_plan_timer.py` (11 tests); full suite **128 passed, 2 warnings**.

### Dashboard polish, helper chat and rename (user-requested, complete)

- **Rename:** the app is now called **City Waste Simulator** (dashboard title and top bar, FastAPI docs title in `main.py`, README heading).
- **Map graphics:** offline SVG map redrawn with a gradient background, road casing and ID badges, closed-road markers, glow nodes, bin rings with % and ID, truck pills, outlined labels and a grouped legend. Still facts only.
- **Top bar tools:** text colour picker with 6 themes (Soft white, Pure white, Ice blue, Mint green, Warm cream, Rose pink); dark/light mode button; 🏠 Main dashboard button in Advanced and Manual views.
- **Helper chat:** floating 🤖 Help button opens a chat that answers from the built-in Manual sections with keyword matching and a link to the right section. No external service.
- **Final fixes:** light mode uses dark ink colours for all 6 themes so pale text never sits on white panels; the undefined map select colour (`MAP_SEL`) is fixed; the chat markup moved before the script so the chat starts; duplicated plan/live event form code merged into shared helpers.
- **Checks:** `node --check` passes; browser check of both modes, all 6 themes, map pick, plan event, live event during a run and helper chat passed with no console errors; live API end-to-end check passed 44 of 44 checks with `examples/decision_app.py`; full suite **128 passed, 2 warnings**.

---

## 7. Existing architecture to reuse during future work

Use these existing components rather than creating parallel systems:

| Need | Existing component |
| --- | --- |
| Simulation time/ticks | `engines/clock.py`, `engines/simulation_engine.py` |
| City roads/world data | `domain/city_graph.py` and city configuration |
| Bins/trucks/public models | `domain/bin.py`, `domain/truck.py`, API schemas/routers |
| Hidden world state/history | `ground_truth/ground_truth_store.py`, `ground_truth/bin_ground_truth.py` |
| Raw observations/history | `observations/observation.py`, `observations/observation_store.py`, `engines/sensor_engine.py` |
| Raw world disturbances/history | `events/event.py`, `events/event_store.py`, `events/world_event_engine.py` |
| Scheduled disturbances | `scenarios/scenario.py`, `scenarios/scenario_loader.py`, `scenarios/scenario_engine.py` |
| External command mechanics | `commands/command_engine.py`, command schemas/router |
| App wiring/API conventions | `main.py`, `api/routers/`, `api/schemas/` |
| Offline evaluation report | `evaluation/reporting.py`, `api/routers/evaluation_router.py` |
| Benchmark runs / auto-test relay | `benchmark/`, `api/routers/benchmark_router.py` |
| Regression coverage | `tests/test_phase1.py` through `tests/test_phase8.py`, `tests/test_custom_scenarios.py`, `tests/test_benchmark.py` |

The Phase 8 recorder is the small separate `evaluation/` package. It references these stores; it does not replace/reimplement them or make normal endpoints depend on them.

---

## 8. Required test and release procedure for future changes

From the simulator directory, run (PowerShell):

```powershell
cd C:\Users\sansk\OneDrive\Desktop\smart-waste-system\simulator
.\.venv314\Scripts\python.exe -m pytest -q --basetemp "$env:TEMP/sws-pytest-tmp"
```

Or in Git Bash:

```bash
.venv314/Scripts/python.exe -m pytest -q --basetemp "$TEMP/sws-pytest-tmp"
```

Do not use a `.pytest-tmp` folder inside the project: OneDrive can lock it and cause permission errors.

For any new implementation:

1. Inspect the relevant actual modules and tests.
2. Run the complete baseline and record its exact result.
3. Implement only the confirmed missing scope.
4. Add tests for that scope without altering old tests to hide regressions.
5. Run the targeted tests.
6. Run the full suite with the `--basetemp "$TEMP/sws-pytest-tmp"` command (PowerShell: `"$env:TEMP/sws-pytest-tmp"`).
7. Fix actual failures, then rerun the full suite once more.
8. Report the exact final test output, every created/modified/deleted file, any test failure, and confirm the boundary was preserved.
9. Stop when the requested phase is complete; do not begin a new phase automatically.

---

## 9. Original instruction-source archive

The following user-provided source prompts are retained by Codex and were reviewed when compiling this handover. Several are duplicate/revised Phase 6 specifications. This document consolidates their substantive requirements; the files below preserve the original wording if historical comparison is needed.

| Source | Original location |
| --- | --- |
| Master instruction — Smart Waste Collection Dynamic Routing Project | `C:\Users\sansk\.codex\attachments\86263f09-6b94-4f84-b014-ca838436984d\pasted-text.txt` |
| Takeover/recovery instruction | `C:\Users\sansk\.codex\attachments\62adfd9d-0516-4541-a3e7-3b72e3d93e4a\pasted-text.txt` |
| Smart Waste Collection Dynamic Routing — Codex Master Instruction | `C:\Users\sansk\.codex\attachments\dc33e02b-8c41-4c88-8f2e-d4b80ddf9b38\pasted-text.txt` |
| Phase 6 scenario-engine version | `C:\Users\sansk\.codex\attachments\106aa1a7-404d-4c76-9039-d52b32898388\pasted-text.txt` |
| Phase 6 scenario-engine duplicate/revision | `C:\Users\sansk\.codex\attachments\0d4ecedb-c8dd-42b2-8772-de2e4497f152\pasted-text.txt` |
| Simulator master instruction | `C:\Users\sansk\.codex\attachments\b8257374-6ad6-4386-823d-be8a09e78e6e\pasted-text.txt` |
| Phase 6 scenario-engine and deterministic events revision | `C:\Users\sansk\.codex\attachments\e95b24f5-d3e9-4c65-afb0-d3d1f2331308\pasted-text.txt` |
| Phase 6 scenario-engine duplicate/revision | `C:\Users\sansk\.codex\attachments\b32d1e39-f285-4656-b541-151f1238b863\pasted-text.txt` |

Later user instructions in this conversation supplied the Phase 7 Command Execution Engine specification, Phase 8 Evaluation/Run Recording specification, and final completion/audit requirements. Their complete substantive requirements are incorporated in Sections 1–8 above.

---

## 10. Current concise status

- **Protected completed scope:** Phases 1–8. The simulator's approved plan is complete.
- **Last verified suite:** `128 passed, 2 warnings`.
- **Outstanding approved scope:** none for the simulator. No Phase 9 exists.
- **Testing additions (user-requested):** batch raw controls `POST /controls/events`, custom scenario saving `POST /scenarios/library`, dashboard event list and scenario builder; covered by `tests/test_custom_scenarios.py`.
- **Benchmark and manual additions (user-requested):** `POST /simulation/reset`, `/runs/*` (timed factual runs stored in `benchmark/runs.json`), `POST /benchmark/auto-run` (mechanical relay to an external decision URL), in-app Manual view; covered by `tests/test_benchmark.py`. No scoring/ranking/winner logic. The Test & Compare view was removed later at the user's request; `POST /runs/active/scenario` and `POST /runs/active/event` allow live additions.
- **Plan and timer additions (user-requested):** many scenarios + many custom events per test plan (roads, bins, trucks), `bin_waste_dump` event, background auto test with Start timer / Stop timer, live progress, auto-stop when all 16 bins are taken, final result with trash cans taken; covered by `tests/test_plan_timer.py`.
- **Next project work (separate repository, not started):** the external intelligence/decision service that reads public simulator facts and sends commands to the simulator API. Do not put decision logic in this repository; do not begin it without user approval.
- **Test command:** `.venv314/Scripts/python.exe -m pytest -q --basetemp "$TEMP/sws-pytest-tmp"` (PowerShell: `"$env:TEMP/sws-pytest-tmp"`). Leftover `.pytest-tmp` and `.pytest-run-*` folders were removed.
- **Visual prototype:** the map dashboard at `/dashboard/` is built. It opens in a guided simple view for normal users; the top bar also has "? Manual"; the raw tools are in "⚙ Advanced for testers".
- **Backup retained:** `C:\Users\sansk\project-backups\simulator-pre-recovery-backup-20260821`.
- **Definition of done for the simulator’s currently approved plan:** met — Phase 8 passes alongside all previous tests, evaluation is separate/read-only, ground truth stays hidden from normal APIs, and no routing/optimization/decision logic exists in the simulator.


## 11. Simulator v1 platform upgrade — 2026-12-23

- **Status:** implemented and tested; uncommitted in the working tree.
- **Contract:** additive `/api/v1` layer (contract version `1.0`), schemas in `contracts/`, docs in `docs/`. Legacy routes and dashboard flows kept; 128 legacy tests still pass.
- **Last verified suite:** `212 passed, 2 warnings` (`.venv314/Scripts/python.exe -m pytest -q --basetemp "$TEMP/sws-pytest-tmp"`).
- **New docs:** `docs/ARCHITECTURE.md`, `docs/API_CONTRACT.md`, `docs/CITY_IMPORT.md`, `docs/SCENARIO_AUTHORING.md`, `docs/BENCHMARK_METHODOLOGY.md`, `.env.example`.
- **New examples:** `examples/contract_decision_app.py` (system-agnostic v1 decision app), `scenarios/library/{flood_and_one_way,sensor_fault_and_worker,depot_closure_and_delay}.yaml`, `scripts/make_source_zip.py`.
- **Dashboard:** Leaflet street map with OSM tiles, layer toggles, clustering, popups, routes and SVG fallback; manual updated. Browser check: map loaded with tiles, attribution and all layers, no console errors. Toggles, popups, clustering and schematic switch were not clicked through.
- **Known limitations:** replay loads the saved plan only; dashboard has no city-profile upload form; new event types are not accepted by the legacy `/events?type=` filter; relay does not retry failed decision calls.
