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

## Verification

`python -m pytest -q --basetemp "$env:TEMP/sws-pytest-tmp"` (PowerShell) or `--basetemp "$TEMP/sws-pytest-tmp"` (Git Bash) completed with **117 passed** and two third-party deprecation warnings.
