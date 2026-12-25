# Benchmark Methodology

The simulator records facts. It does not score, rank or pick a winner.

## What a run stores

A v1 run record contains:

- `run_id`, `system_name`, `status`, timestamps (with offset), stop reason.
- Plan: `scenario` / `scenario_names`, `events`, `scenario_id`, start tick.
- Adapter info: `adapter_name`, `adapter_version`, `algorithm_version`,
  `random_seed`.
- `timeline`: public events captured during the run, with sequence numbers.
- `commands`: per-command results (accepted, executed, reason, version).
- `metrics`: grouped facts (see below).
- `relay_errors` when the decision app failed or timed out.
- Legacy compatibility fields for the dashboard (stop reason, bins collected,
  collections, kg).

If the server stops while a run is `running`, the next app start marks it
`interrupted`.

## Metric groups

| Group | Source | Examples |
| --- | --- | --- |
| `simulator_facts` | Simulator records | ticks, steps, collections, kg collected, bins collected, command counts, moves, travel distance, travel time, fuel and cost estimates, stop reason. |
| `system_reported` | Decision app `telemetry` | numbers the app reports about itself. Untrusted; kept separate. |
| `evaluator_metrics` | Offline evaluation (hidden truth) | uncollected/unserved waste, bins at capacity, overflow incidents, unserved-bin average waiting time, sensor-fault bin service counts. Never sent to the decision app. |

Facts are raw counts and sums. There is no composite score, normalized score,
weighted index, rank or winner. `POST /api/v1/runs/compare` returns metric rows
side by side with a note only.

## Auto relay (decision app contract)

`POST /api/v1/benchmark/auto` (sync) and `/auto-start` (background) run rounds:

1. The simulator sends the public snapshot (`GET /api/v1/world/snapshot`
   equivalent) to the decision URL with `run_id`, `decision_id` context.
2. The decision app returns a decision response: `based_on_tick`,
   `based_on_world_version`, `decision_id`, `done`, `commands`, optional
   `explanation` and `telemetry`.
3. The simulator applies each command mechanically through the contract
   service, records results, and advances to the next round.
4. The run stops on `done: true`, all bins collected, max rounds, relay error
   or manual stop (`finish`).

The relay payload never includes hidden truth, evaluator report or the legacy
`report` field. See `examples/contract_decision_app.py` for a working app
(port 9100, `/decide`).

## Export

- `GET /api/v1/runs/{run_id}/export?format=json` — full run bundle as an
  attachment.
- `GET /api/v1/runs/{run_id}/export?format=csv` — event timeline CSV with
  columns `sequence, event_id, timestamp, event_type, entity_id, raw_data`.

## Compare

`POST /api/v1/runs/compare` with `{"run_ids": ["RUN-1", "RUN-2"]}` returns
each run's metric groups and a flat metric table. Missing metrics stay `null`.
The simulator does not compute deltas that imply a winner.

## Replay

`POST /api/v1/runs/{run_id}/replay` resets the world and loads the saved plan
(scenarios and custom events) on a fresh world. It does not replay the
decision commands and does not overwrite stored runs. Use it to rerun the same
plan with a decision app.

Replay is deterministic for the same simulator version, plan, seed and code.
It is not deterministic if the plan references a library scenario that was
edited after the run, or if the app's behavior depends on wall-clock time.

## Security and limits

- Decision URLs: https for remote hosts; loopback http only in `local` mode;
  metadata and link-local hosts always blocked; private addresses and DNS
  rebinding blocked unless the host is in `SIM_ALLOWED_DECISION_HOSTS`.
  Redirects are not followed; requests have a timeout and response size cap.
- Rate limits: relay and run endpoints per minute; 429 with `Retry-After`.
- Legacy `/runs/start-auto` and `/benchmark/auto-run` use the same validated `GenericRestAdapter` as v1; there is no raw-startswith URL bypass.
- Optional bearer token: `SIM_API_TOKEN`.

## Known limitations

- Replay loads the plan only; it does not re-execute recorded commands.
- One relay round is one synchronous request. The simulator does not retry a
  failed decision app call; the error ends the run with `relay_error`.
- Compare keeps runs in one local JSON file (`benchmark/runs.json`) behind a thread lock with atomic replace and corrupt-file backup (`.corrupt`). There is no database and no multi-user isolation; one active run is allowed at a time.
- CSV export covers the event timeline only; command results are in the JSON
  bundle.
- The evaluator metrics group reflects the legacy offline report and is not
  shown to decision apps or used for ranking.

## Metric definitions

All metrics are factual sums/counts from run events and hidden evaluator state. They are not a composite score.

| Metric | Definition |
| --- | --- |
| `simulator_facts.moves_executed` | Count of accepted `MOVE` / `MOVE_ONE_STEP` command events in this run. |
| `simulator_facts.travel_distance_km` | Sum of `distance_km` road facts attached to those accepted move events. |
| `simulator_facts.travel_time_min` | Sum of the road's `current_travel_time_min` at each accepted move event. |
| `simulator_facts.estimated_fuel_litres` | Travel distance multiplied by per-vehicle-type litres/km assumptions: COMPACTOR 0.35, MINI_TRUCK 0.18, TIPPER 0.30, default 0.30. |
| `simulator_facts.estimated_fuel_cost_inr` | Estimated fuel litres multiplied by an assumed 100 INR/litre. Both assumptions are returned in `estimate_assumptions`; they are rough planning estimates, not calibrated fleet values. |
| `simulator_facts.unserved_bin_ids` | Public bin IDs with no `COLLECT_COMPLETED` event in this run. |
| `evaluator_metrics.bins_at_capacity` | Current bins with hidden fill at or above 100%. |
| `evaluator_metrics.bin_at_capacity_tick_records` | Hidden history records at or above 100% after the run start tick. |
| `evaluator_metrics.overflow_incidents` | Number of new contiguous runs of full-bin tick records per bin after run start. |
| `evaluator_metrics.unserved_bins_average_waiting_time_min` | Average simulated minutes from hidden `actual_last_collected_time` to current simulation time for unserved bins. |
| `evaluator_metrics.sensor_fault_bins_total` / `sensor_fault_bins_collected` | Bins whose effective sensor condition is faulty (hidden condition or configured faulty/noisy default) and how many of them were served in this run. |

`sim_minutes_elapsed` uses the active world's tick length, not a global default. Runs store `random_seed`, `algorithm_version`, city profile id/version and the complete plan so identical setups can be compared and replayed. The sensor engine is deterministic; no wall-clock randomness enters simulation state.

## Reproducing a comparison

1. Use the same simulator version, city profile and plan (`scenario_names` / `events`).
2. Keep `random_seed` the same (default `deterministic-sha256`).
3. Run each algorithm against a fresh reset and finish the run.
4. Use `POST /api/v1/runs/compare` with the run IDs; compare raw metric rows, not a hidden score.
5. Re-run with `POST /api/v1/runs/{id}/replay` to reload the same plan on a fresh world.

## Persistence

`benchmark/runs.json` is suitable for this local single-user simulator. `RunStore` uses a process-level lock, temporary file plus `fsync` and atomic replace, deep-copy reads, and moves an unreadable file to `runs.json.corrupt` instead of silently overwriting it. The store is not a multi-process database.
