# City Waste Simulator

This is a deterministic FastAPI simulator for a city-wide Bhubaneswar waste collection world. It was first named Smart Waste Collection Simulator; it is now called City Waste Simulator in the dashboard, the API docs and this README. It provides public world state, raw observations, raw events, caller-supplied command execution, scenarios, manual disturbance controls, a read-only evaluation report, and a browser dashboard.

Status: Phases 1–8 are complete, plus the v1 integration upgrade: a versioned contract under `/api/v1`, mechanical command checks (route versions, one-way roads, flooded roads, bin access, capacity, depot state), richer scenarios and sensor faults, city profile import, a deterministic run/replay/compare harness with export, relay security, and a Leaflet street map in the dashboard (with the SVG schematic map as fallback). All 226 tests pass (2 third-party deprecation warnings).

The `/dashboard/` page is a guided simple view for normal users: 4 plain summary cards, a street map (OpenStreetMap tiles, layer toggles, bin clustering, popups, route lines) with one-click switch to the schematic SVG map, and a 5-step test flow:

1. **Add scenarios** — add as many saved scenarios as you want to one test plan.
2. **Add events on roads and trash cans** — choose a step, a place (pick a road or a trash can on the map or in the list) and add as many events as you want.
3. **Start the timer and your decision app** — Auto (simulator calls your decision app URL each round) or Manual (your app calls the simulator API). During the test you see a live timer, step and trash cans taken. Press **■ Stop timer** to stop everything. The test stops by itself when all trash cans are taken or your app answers `done: true`. The final result shows how many trash cans the trucks took and why the test stopped.
4. **Add a scenario or event while the test runs** — this step turns on when the timer is running. Add a saved scenario (it starts from the next step) or add an event (after N steps, place picked from the list or by clicking the map). Nothing is reset and the test keeps running. A list shows what you added during this test.
5. **What is happening** — events in plain sentences.

Events include closing a road, traffic change, accident, truck breakdown, weather change, and **waste at a bin** (adds hidden fill to that bin). The top bar also has:

- **? Manual** — a complete guide inside the app (how to use the screen, add events and scenarios before and during a test, test your own waste app, auto-test URL contract, saved results, API list, FAQ).
- **🎨 Text colour** — pick one of 6 text colour themes for the dashboard (the choice is saved in the browser). In light mode the themes use dark ink colours so the text stays easy to read.
- **☀️ Light mode / 🌙 Dark mode** — switch the whole dashboard, map, Manual and helper chat between dark and light (the choice is saved in the browser).
- **🤖 Help** — floating helper chat at the bottom right. It answers questions from the built-in Manual and links to the right section.
- **🏠 Main dashboard** — appears in Manual and Advanced for testers to go back to the Simple view.
- **⚙ Advanced for testers** — raw event list, evaluation report, scenario builder, single/batch raw disturbance controls.

It shows raw public facts only and makes no decisions.

It deliberately does **not** decide which bin/truck/route is best. An external intelligence service must make those decisions and call the simulator command endpoints.

## Run

```powershell
.\.venv314\Scripts\Activate.ps1
python -m uvicorn main:app --reload
```

Open `http://127.0.0.1:8000/dashboard/` and API documentation at `http://127.0.0.1:8000/docs`.

## Example decision app (auto-test)

`examples/decision_app.py` is a small ready-to-run decision app for the auto-test mode. It uses only the Python standard library.

```bash
.venv314/Scripts/python.exe examples/decision_app.py
```

It listens on `http://127.0.0.1:9000/decide`. Then open the dashboard Simple view, build your plan (any number of scenarios and events), in Step 3 choose mode **Auto**, enter that URL and press **▶ Start timer**. The simulator sends public facts to the URL every round, applies the commands it returns, and saves a factual result (time, steps, commands, trash cans taken, collections). Press **■ Stop timer** at any time; the test also stops by itself when all trash cans are taken. Replace `decide()` with your own logic. See **? Manual** → section 9 for the full contract.

## Upgrade documentation (v1 contract)

- `contracts/` — versioned JSON Schemas (`1.0`), contract README and summary OpenAPI.
- `docs/ARCHITECTURE.md` — layers, public/hidden boundary, state and profiles.
- `docs/API_CONTRACT.md` — v1 endpoints, decision response, commands, idempotency, errors.
- `docs/CITY_IMPORT.md` — GeoJSON/CSV/JSON/YAML city bundles, validation, snapping, activation.
- `docs/SCENARIO_AUTHORING.md` — all 14 scenario actions and strict validation.
- `docs/BENCHMARK_METHODOLOGY.md` — runs, metric groups, relay, export, compare, replay, security.
- `examples/contract_decision_app.py` — system-agnostic example decision app for the v1 relay (port 9100, `/decide`).
- `.env.example` — optional environment variables (token, relay rules, limits).

## Main API groups

- v1 contract (`/api/v1`, legacy routes below stay unchanged): `GET /api/v1/world/snapshot`, `GET /api/v1/world/changes?since_sequence=`, `POST /api/v1/simulation/tick`, `GET /api/v1/observations`, `GET /api/v1/events`, `POST /api/v1/commands`, `/api/v1/runs*` (start, finish, list, export json/csv, compare, replay), `POST /api/v1/benchmark/auto`, `POST /api/v1/benchmark/auto-start`, `GET/POST /api/v1/scenarios/*`, `GET/POST /api/v1/city-profiles*`, `GET /api/v1/health`, `GET /api/v1/meta`

- Public reads: `/city/state`, `/bins`, `/trucks`, `/observations`, `/events`
- Simulation: `POST /simulation/tick`, `POST /simulation/reset` (clean world start; blocked with 409 while a test is running)
- Benchmark runs (facts only): `POST /runs/start` (manual timer; body accepts `scenario_name` or `scenario_names` + `events`), `POST /runs/start-auto` (background auto test with a decision URL), `POST /runs/{run_id}/finish` (stop timer and save the final result), `POST /runs/active/scenario` (add a library scenario to the running test; starts from the next step), `POST /runs/active/event` (add one raw event to the running test), `GET /runs/active/progress`, `GET /runs`, `GET /runs/{run_id}`, `DELETE /runs/{run_id}`, `POST /benchmark/auto-run` (one-call auto test)
- Mechanical commands: `/dispatch`, `/route`, `/move`, `/collect`, `/return-to-depot`
- Scenario operations: `/scenarios/current`, `GET /scenarios/library`, `POST /scenarios/library` (save a custom scenario as YAML), `POST /scenarios/library/{name}` (load), `POST /scenarios/load`
- Manual raw disturbances: `POST /controls/event` (one event, including `bin_waste_dump` at a chosen bin), `POST /controls/events` (a list of events, applied in order)
- Offline factual evaluation: `/evaluation/report`

Run all tests with:

```powershell
.\.venv314\Scripts\python.exe -m pytest -q --basetemp "$env:TEMP/sws-pytest-tmp"
```

Or in Git Bash:

```bash
.venv314/Scripts/python.exe -m pytest -q --basetemp "$TEMP/sws-pytest-tmp"
```

Expected result: 226 passed, 2 warnings. Do not use a `.pytest-tmp` folder inside the project; OneDrive can lock it and cause permission errors.

Clean source ZIP (no venvs, caches, secrets or run data):

```bash
.venv314/Scripts/python.exe scripts/make_source_zip.py
```

It writes `dist/city-waste-simulator-source.zip`.

## What is realistic and what is approximate

Realistic or mechanically enforced:

- Public/hidden separation: hidden fill, hidden sensor condition, fill rates, evaluator data and future scenario actions never enter the v1 public snapshot or decision relay.
- Bin fill grows from capacity and elapsed simulated time; collection resets the physical bin only after an accepted truck operation at the same node.
- Truck capacity, waste compatibility, bin access, depot state, one-way direction, road closures, flooded roads, active route invalidation, stale route versions and idempotent replays are enforced mechanically.
- Sensor faults (noise, bias, stuck, spike, drift, delayed, offline) are deterministic per bin, condition and tick.
- Scenario actions are tick-driven raw disturbances. Replays with the same simulator version, plan and seeds are deterministic.
- Road geometry can be LineString or MultiLineString; geometry lengths are computed from coordinates when explicit distance is absent. One-way, speed limits, normal travel time, traffic travel time, blockages and flooding are represented.

Approximate or deliberately out of scope:

- The built-in Bhubaneswar road distances are curated approximations from `config/area_config.yaml`, labelled `configured`. They are not surveyed road lengths. Imported profiles that supply `distance_km` are labelled `explicit`; when distance is missing, geometry length (`geometry_estimate`) is used first, then straight-line node distance (`straight_line_estimate`).
- The simulator does not solve routing, dispatch, collection scheduling or optimization. An external algorithm supplies every route and move.
- Travel is one edge per `MOVE_ONE_STEP` command; command movement and collection are not simulated as continuous motion or timed service. Distance and travel time are reported as factual edge facts.
- Traffic is a per-road state plus travel-time value changed by events; there is no continuous congestion flow model. Monsoon effects are scenario-driven disturbances, not a weather physics model.
- Fuel and cost values in benchmark facts are rough planning estimates with explicit assumptions (see `docs/BENCHMARK_METHODOLOGY.md`); they are not calibrated fleet measurements.
- The app is a single-world, single-active-run local simulator. It does not provide multi-user session isolation. Concurrent HTTP writes are serialized by one shared lock, and one active run at a time is enforced.

## Security notes

- Outbound decision URLs are validated with `security/outbound.py`: http/https only, no credentials, DNS/IP checks, blocked link-local/metadata and reserved ranges, private ranges only by explicit host allowlist, https required for remote hosts, and loopback http only in `local` mode or when allowlisted.
- Requests use `GenericRestAdapter` for both v1 and legacy relays: redirects are rejected, timeouts and response size caps apply, content types are restricted, JSON depth is capped, and the connected peer address is re-checked where the transport exposes it. DNS is revalidated before each call to reduce rebinding risk.
- Set `SIM_API_TOKEN` to require `Authorization: Bearer <token>` for all non-GET requests. GET routes remain public for local dashboard use; do not expose the API to an untrusted network without a reverse proxy or additional access control.
- Request bodies have a size limit (`SIM_MAX_REQUEST_BYTES`, default 5 MB). Scenario names, profile names, library paths and run IDs are validated. Invalid payloads return 4xx, and unhandled server errors return a generic 500 body.
- Debug/evaluation endpoints and legacy `/evaluation/report` expose evaluator facts for local use; they are not part of the decision contract and must not be sent to external algorithms.
