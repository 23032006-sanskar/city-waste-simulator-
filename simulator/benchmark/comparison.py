"""Side-by-side raw metric comparison of stored runs. No composite score."""

from typing import Any

_COMPARED_METRICS = [
    ("simulator_facts", "end_tick"),
    ("simulator_facts", "sim_minutes_elapsed"),
    ("simulator_facts", "bins_collected"),
    ("simulator_facts", "total_bins"),
    ("simulator_facts", "collected_weight_kg"),
    ("simulator_facts", "commands_received"),
    ("simulator_facts", "commands_accepted"),
    ("simulator_facts", "commands_rejected"),
    ("simulator_facts", "commands_executed"),
    ("simulator_facts", "command_invalidations"),
    ("simulator_facts", "route_commits"),
    ("simulator_facts", "decision_rounds"),
    ("simulator_facts", "observations"),
    ("simulator_facts", "moves_executed"),
    ("simulator_facts", "travel_distance_km"),
    ("simulator_facts", "travel_time_min"),
    ("simulator_facts", "estimated_fuel_litres"),
    ("simulator_facts", "estimated_fuel_cost_inr"),
    ("simulator_facts", "unserved_bin_ids"),
    ("evaluator_metrics", "total_uncollected_waste_kg"),
    ("evaluator_metrics", "unserved_waste_kg"),
    ("evaluator_metrics", "bins_at_capacity"),
    ("evaluator_metrics", "overflow_incidents"),
    ("evaluator_metrics", "unserved_bins_average_waiting_time_min"),
    ("evaluator_metrics", "sensor_fault_bins_total"),
    ("evaluator_metrics", "sensor_fault_bins_collected"),
    ("evaluator_metrics", "unserved_hospital_bins"),
    ("evaluator_metrics", "unserved_market_bins"),
]


def compare_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    rows = []
    for group, name in _COMPARED_METRICS:
        values = {}
        for run in runs:
            bucket = run.get(group)
            if isinstance(bucket, dict):
                values[run.get("run_id", "?")] = bucket.get(name)
            else:
                values[run.get("run_id", "?")] = run.get(name)
        rows.append({"group": group, "metric": name, "values": values})
    return {
        "note": "Raw facts only. Runs are shown side by side.",
        "runs": [
            {
                "run_id": run.get("run_id"),
                "system_name": run.get("system_name"),
                "scenario_id": run.get("scenario_id"),
                "random_seed": run.get("random_seed"),
                "city_profile": run.get("city_profile"),
            }
            for run in runs
        ],
        "metrics": rows,
    }
