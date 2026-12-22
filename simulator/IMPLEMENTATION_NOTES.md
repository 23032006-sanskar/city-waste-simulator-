# Implementation notes — 2026-09-14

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
- `api/routers/benchmark_router.py`: `POST /runs/start` (reset, load library scenario, start real-time timer), `POST /runs/{run_id}/finish` (save factual result), `GET /runs`, `GET /runs/{run_id}`, `DELETE /runs/{run_id}`, `POST /benchmark/auto-run`.
- Run records hold facts only: wall_seconds, sim_ticks_advanced, sim_minutes_elapsed, observations, commands received/accepted/rejected, invalidations, collections, collected_weight_kg, closed roads, broken trucks, scenario actions, events_by_type, relay_errors. No score, rank, or winner.
- Dashboard views: **? Manual** (complete guide: words, screen, simple view, events, scenarios, advanced tools, manual testing steps with curl, auto-test contract with example endpoint, results meaning, API cheat sheet, rules, FAQ), **📊 Test & Compare** (start/finish test, live timer, results table, three bar charts, scenario filter, CSV download, delete), Reset world button in the simple view.
- `examples/decision_app.py`: small ready-to-run example decision app for auto-test mode (`POST /decide` on `http://127.0.0.1:9000`, standard library only). Used with Test & Compare -> Auto mode or `POST /benchmark/auto-run`. Not imported by the simulator.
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
- Dashboard Simple view: Step 1 adds many scenarios, Step 2 adds many events on roads/bins (list or map click), Step 3 starts the timer (Auto URL or Manual API), shows live timer/trash cans taken and a Stop timer button, and shows the final result (trash cans taken out of 16, kg, time, steps, stop reason). Test & Compare shows the new columns and plan filter.
- Tests: `tests/test_plan_timer.py` (7 tests) covers bin waste events, combined plans, validation, auto-stop on all bins (auto and manual), manual stop, and done:true.
- Saved plan in the run record: every run stores `plan: {scenarios: [...], events: [{tick, action, params}, ...]}` (the chosen scenario names and the custom events). A finished run can be repeated by sending those fields back to `/runs/start` or `/runs/start-auto`; Test & Compare has a **Repeat plan** button that loads the saved plan into Simple view. CSV export includes `plan`.
- Reset world blocked while a test is running: `POST /simulation/reset` returns 409 "A test is running. Stop the timer first." and the Reset world button is disabled during an active run.
- Review fixes: background auto worker wraps the relay in try/except/finally so a run can never stay stuck in `running`; run starts are serialized with `run_lock`.
- Tests: `tests/test_plan_timer.py` now has 9 tests (adds saved-plan/repeat and reset-blocked tests).

## Verification

`python -m pytest -q --basetemp "$env:TEMP/sws-pytest-tmp"` (PowerShell) or `--basetemp "$TEMP/sws-pytest-tmp"` (Git Bash) completed with **126 passed** and two third-party deprecation warnings.
