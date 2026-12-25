# Implementation notes — 2026-09-14

> This is a dated development log, kept for technical history. Test counts in
> older entries are historical. See the repository README for the current
> setup, architecture summary and verified test result.

## Environment

The original `.venv` targets an inaccessible Python 3.12 Store installation. A separate `.venv314` was created without changing it. The historical pins in `requirements.txt` cannot build on Python 3.14; `requirements-py314.txt` records the verified compatible runtime.

```powershell
.\.venv314\Scripts\Activate.ps1
python -m pytest -q --basetemp "$env:TEMP/sws-pytest-tmp"
python -m uvicorn main:app --reload
```

In Git Bash, use `$TEMP/sws-pytest-tmp` instead:

```bash
.venv314/Scripts/python.exe -m pytest -q --basetemp "$TEMP/sws-pytest-tmp"
```

Do not use a `.pytest-tmp` folder inside the project; OneDrive can lock it and cause permission errors.

## Additive features

- `GET /evaluation/report`: read-only factual evaluation from existing stores.
- `GET /scenarios/library`, `POST /scenarios/library` (validate and save a custom raw-disturbance scenario as `scenarios/library/<name>.yaml`), `POST /scenarios/library/{name}`, `GET /scenarios/current`, and `POST /scenarios/load`.
- `POST /controls/event`: manual raw injection for the five supported simulator disturbance actions.
- `POST /controls/events`: inject a list of raw disturbances in order. Each item is independent and reported as accepted or rejected.
- Dashboard: Controls tab has an event list for batch injection (`Add to list` then `Inject all`); Scenarios tab has a "Create a scenario" builder (tick + action + params rows) that saves and loads the new scenario.
- `/dashboard/`: public-API-only browser dashboard. It opens in a guided simple view for normal users (plain summary cards, plain-word map, Step forward button, scenario picker, plain-sentence event list, Add-an-event buttons). The raw tools (events, evaluation report, scenario builder, single/batch controls) are in "⚙ Advanced for testers".
- `POST /simulation/reset`: reset the world to a clean start (fresh stores, tick 0). Saved benchmark runs are kept.
- `benchmark/` package: `run_store.py` (small JSON file store at `benchmark/runs.json`), `facts.py` (public facts snapshot + factual run metrics + collected kg), `auto_runner.py` (mechanical relay: send public facts to an external decision URL, apply its returned simulator commands, tick; records relay errors).
- `api/routers/benchmark_router.py`: `POST /runs/start` (reset, load library scenario, start real-time timer), `POST /runs/{run_id}/finish` (save factual result), `POST /runs/active/scenario` and `POST /runs/active/event` (add a scenario or raw event while a test is running), `GET /runs`, `GET /runs/{run_id}`, `DELETE /runs/{run_id}`, `POST /benchmark/auto-run`.
- Run records hold facts only: wall_seconds, sim_ticks_advanced, sim_minutes_elapsed, observations, commands received/accepted/rejected, invalidations, collections, collected_weight_kg, closed roads, broken trucks, scenario actions, events_by_type, relay_errors. No score, rank, or winner.
- Dashboard views: **Simple view** (plan builder, timer, live additions, final result), **? Manual** (complete guide: words, screen, simple view, events, scenarios, advanced tools, manual testing steps with curl, auto-test contract with example endpoint, saved results, API cheat sheet, rules, FAQ), **⚙ Advanced for testers**. The old Test & Compare view was removed at the user's request.
- `examples/decision_app.py`: small ready-to-run example decision app for auto-test mode (`POST /decide` on `http://127.0.0.1:9000`, standard library only). Used with Simple view -> Auto mode or `POST /benchmark/auto-run`. Not imported by the simulator.
- Ten built-in deterministic YAML scenario demonstrations in `scenarios/library/`, plus any custom scenarios saved by the user.
- Custom scenario tests in `tests/test_custom_scenarios.py`; benchmark/reset/relay tests in `tests/test_benchmark.py`.

## Preserved boundary

No endpoint or module chooses a bin/truck/path, calculates a confidence/risk/priority score, predicts fill, or reroutes. The command engine remains the only executor and still accepts/rejects caller-supplied commands mechanically. Benchmark runs only time and record facts; they do not score, rank, or declare a winner. The auto-test relay forwards public facts and applies the returned simulator commands; it decides nothing itself and never exposes hidden ground truth.

## Plan and timer update — 2026-12-22

- `bin_waste_dump` raw event: adds hidden fill to one chosen bin (capped at capacity) and emits `BIN_WASTE_DUMPED` with `{bin_id, added_kg, reason}` only. Works in scenario/plan actions and `POST /controls/event`.
- Multi-plan runs: `POST /runs/start`, `POST /runs/start-auto` and `POST /benchmark/auto-run` accept `scenario_names` (many library scenarios) and `events` (`{tick, action, params}` custom events with a road, bin, truck or weather location). All actions merge and run in step order. A single `scenario_name` still works as before.
- Background auto test: `POST /runs/start-auto` resets the world, loads the plan, starts the timer and calls the decision URL in a background thread. `POST /runs/{run_id}/finish` is the Stop timer button: it stops the loop (no more rounds, commands or ticks) and returns the final result. `GET /runs/active/progress` returns live facts (elapsed seconds, step, bins taken, collections, kg).
- Auto-stop when all 16 bins are taken: works for auto runs and manual runs (after an accepted `/collect`). The run ends with `stop_reason: "all_bins_collected"`. Other factual stop reasons: `manual_stop`, `decision_app_done`, `max_rounds`, `relay_error`.
- Run records add `bins_collected` (distinct bins collected in the run), `total_bins`, `stop_reason`, `scenario_names`, `custom_events`.
- Dashboard Simple view: Step 1 adds many scenarios, Step 2 adds many events on roads/bins (list or map click), Step 3 starts the timer (Auto URL or Manual API), shows live timer/trash cans taken and a Stop timer button, and shows the final result (trash cans taken out of 16, kg, time, steps, stop reason). Step 4 adds a scenario or event while the test runs. The Test & Compare view was removed later at the user's request.
- Tests: `tests/test_plan_timer.py` (7 tests) covers bin waste events, combined plans, validation, auto-stop on all bins (auto and manual), manual stop, and done:true.
- Saved plan in the run record: every run stores `plan: {scenarios: [...], events: [{tick, action, params}, ...]}` (the chosen scenario names and the custom events, including live additions). A finished run can be repeated by sending those fields back to `/runs/start` or `/runs/start-auto`.
- Reset world blocked while a test is running: `POST /simulation/reset` returns 409 "A test is running. Stop the timer first." and the Reset world button is disabled during an active run.
- Review fixes: background auto worker wraps the relay in try/except/finally so a run can never stay stuck in `running`; run starts are serialized with `run_lock`.
- Tests: `tests/test_plan_timer.py` now has 9 tests (adds saved-plan/repeat and reset-blocked tests).

## Live additions and dashboard cleanup — 2026-12-22

- Test & Compare view removed from the dashboard (nav button, view, results table, charts, CSV, plan filter, Repeat plan). Saved runs and the final result box stay; the fact APIs `/runs*` and `/benchmark/auto-run` stay for external apps and tests.
- Add a scenario or event during a running test: `POST /runs/active/scenario` (`{scenario_name}`) adds a library scenario; its actions start from the next step. `POST /runs/active/event` (`{action, params, tick?}`) adds one raw event; the tick is moved forward to the next step if it is missing or already passed. Both return 409 when no test is running, validate through the scenario loader, append to the run `plan` (`scenarios` / `events`), and record the addition in `live_additions` (`bins_collected` etc. are unchanged). New `ScenarioEngine.add_actions(raw_actions, tick_shift, scenario_id)` validates shifted actions, appends them to the loaded scenario and keeps old executed indices valid; the engine uses an RLock so the background auto test can tick safely.
- Dashboard Simple view is now a 5-step flow. Step 4 "Add a scenario or an event while the test runs" turns on during an active run: add a saved scenario now, or pick an event type, set "after how many steps" (1 = next step), pick the road/bin by list or map click, and press "+ Add event now". A chip list shows what was added during this test, and the final result box lists the live additions.
- Tests: `tests/test_plan_timer.py` now has 11 tests (adds live scenario/event during a run and idle/invalid live-add checks). Full suite: **128 passed, 2 warnings**.

## Map graphics, text colours and back button — 2026-12-22

- Map redrawn (still offline SVG, facts only): gradient background with a dot pattern, dark road casing with a centre highlight, road ID badges, red ✕ badge for closed roads, glow node markers, bin rings with the % inside and the bin ID outside (red pulse for readings over 70%), truck pills with a truck icon, labels with a dark outline, and a grouped legend (Roads / Trash cans / Trucks). Map SVG ids get a prefix (`s-`, `a-`) so the Simple and Advanced maps do not clash.
- Top bar has a **🎨 Text colour** picker with 6 themes: Soft white (default), Pure white, Ice blue, Mint green, Warm cream, Rose pink. The choice sets `body[data-txt]` CSS variables for the dashboard text (map status colours keep their meaning) and is kept in `localStorage` (`swsTextTheme`).
- **🏠 Main dashboard** button in the top bar shows only in Advanced and Manual views and returns to the Simple view. The Manual page button now reads "🏠 Back to main dashboard".
- Manual section 3 updated (top bar buttons, map colours). Checked in the browser: theme switch, view switch and back button; `node --check` on the dashboard script passes.

## City Waste Simulator rename and final dashboard fixes — 2026-12-23

- Renamed the simulator to **City Waste Simulator** in the dashboard title and top bar, the FastAPI docs title in `main.py`, and the README heading.
- Light mode now sets dark ink colours for all 6 text-colour themes (`body[data-mode="light"][data-txt="..."]`), plus light-mode colours for the Manual callout, the text-colour label and note text. Hard-coded grey inline text colours moved to CSS classes (`.note`, `.eid`, `.pnote`).
- Fixed the map select colour: picking a road used an undefined name (`MAP_SEL`); it now uses `P.sel`.
- Fixed the helper chat: its markup sat after the script, so `chatFab` was missing when the script ran. The chat markup now comes before the script.
- Simplified the dashboard script: plan events and live events share `eventFormHtml`, `restorePick`, `readStep` and `readEventForm`; the start-timer paths share `beginRun()` and `resetLivePick()`.
- Checks: `node --check` on the dashboard script passes; browser check of both modes, all 6 themes, map pick, plan event, live event during a run and helper chat (7 questions) with no console errors; live API end-to-end check passed 44 of 44 checks (manual run, auto run with `examples/decision_app.py`, live additions, 409 and validation cases). Full suite: **128 passed, 2 warnings**.

## Verification

`python -m pytest -q --basetemp "$env:TEMP/sws-pytest-tmp"` (PowerShell) or `--basetemp "$TEMP/sws-pytest-tmp"` (Git Bash) completed with **128 passed** and two third-party deprecation warnings.

## Simulator v1 platform upgrade — 2026-12-23

- Added the additive `/api/v1` contract (`contracts/`, generated JSON Schemas from `api/schemas/v1_schemas.py`): public snapshot, incremental changes, observations, events, decision commands with route versions, idempotency keys and conflicts, runs, auto relay, export (JSON/CSV), compare and replay.
- Extended domain and engines: `Road.one_way`, bin `waste_type`/`access_status`, truck `DELAYED`/`MAINTENANCE`/`allowed_waste_types`, event/observation `sequence` cursors, `WorldVersion`, deterministic sensor fault modes, eight new scenario actions with strict validation, `CANCEL_UNSTARTED_TASK`.
- Added city profile parsing/validation/import/activation (GeoJSON, CSV, JSON, YAML), bundled `bhubaneswar_demo` and `_template` profiles, and the model-independent demo/example data labelled as synthetic/reference.
- Added relay security (`security/outbound.py`, `security/ratelimit.py`), optional bearer token middleware, startup recovery for interrupted runs, `adapters/generic_rest.py`, and a system-agnostic `examples/contract_decision_app.py`.
- Dashboard: Leaflet + OpenStreetMap street map with layer toggles, bin clustering, popups, truck route lines, attribution, selection highlight and SVG schematic fallback; Manual updated with GIS, v1 contract, city import and benchmark/security sections.
- Docs: `docs/ARCHITECTURE.md`, `docs/API_CONTRACT.md`, `docs/CITY_IMPORT.md`, `docs/SCENARIO_AUTHORING.md`, `docs/BENCHMARK_METHODOLOGY.md`, `.env.example`, README update; three new scenario library YAML files.
- Clean source ZIP helper: `scripts/make_source_zip.py` writes `dist/city-waste-simulator-source.zip` and excludes venvs, caches, secrets, runtime runs and imported city profile folders.
- Checks: dashboard inline script passes `node --check`; Leaflet CDN and OSM tile server return 200; all three new library scenarios load; final audit full suite **226 passed, 2 warnings**; source ZIP verified with no excluded files.
- Browser check of `/dashboard/`: Leaflet loaded, street map rendered with OSM tiles and attribution, layers showed 14 roads, 16 bins, 3 trucks and 12 places, no console errors. Layer buttons, popups, clustering, schematic toggle and pick-by-click were not clicked through.

## Verification (upgrade)

`.venv314/Scripts/python.exe -m pytest -q --basetemp "$TEMP/sws-pytest-tmp"` → **206 passed, 2 warnings** (24 s).


## Review fixes — 2026-12-23

- Contract commands DISPATCH_TRUCK and COLLECT_BIN now check expected_route_version like the other commands.
- A truck status disturbance (BROKEN, DELAYED, MAINTENANCE, UNAVAILABLE, AVAILABLE) clears any active route, bumps route_version and emits COMMAND_INVALIDATED.
- Invalidated routes now report ROAD_IMPASSABLE for flooded roads and WRONG_WAY for one-way changes in the event reason_code.
- Relay URL checks reject http for allowlisted remote hosts; the HTTP adapter re-checks the URL and DNS before every call.
- DecisionResponse requires contract_version instead of defaulting it; schemas regenerated.
- Run observation metrics count only observations made during the run.
- City profiles emit BIN_SNAPPED warning, keep ground_truth_source on bundle export, and docs now match the actual validation codes and deployment modes (local/shared).
- Full suite after final audit: **226 passed, 2 warnings** (includes final hardening tests in `tests/test_audit_hardening.py`).
