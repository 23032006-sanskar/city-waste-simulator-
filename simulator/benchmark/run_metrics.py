"""Post-run factual metrics for v1 runs.

Three separate groups (never one opaque score):
  - simulator_facts: authoritative facts measured by the simulator
  - system_reported: untrusted self-reported telemetry from the tested system
  - evaluator_metrics: hidden-ground-truth facts for the evaluator only
"""

import math
from collections import Counter
from typing import Any, Optional

from benchmark.evaluation_snapshot import evaluator_metrics
from benchmark.public_snapshot import with_timezone_offset
from events.event import EventType

# Rough planning estimates, not calibrated to a specific fleet or fuel contract.
FUEL_LITRES_PER_KM = {"COMPACTOR": 0.35, "MINI_TRUCK": 0.18, "TIPPER": 0.30}
DEFAULT_FUEL_LITRES_PER_KM = 0.30
FUEL_PRICE_INR_PER_LITRE = 100.0


def movement_estimates(app, events) -> dict[str, Any]:
    """Sum factual one-edge moves and apply clearly-labelled fuel/cost assumptions."""
    vehicle_by_truck = {truck.truck_id: truck.vehicle_type.value for truck in app.state.trucks}
    distance_km = 0.0
    travel_time_min = 0.0
    fuel_litres = 0.0
    move_count = 0
    for event in events:
        if event.event_type != EventType.COMMAND_EXECUTED:
            continue
        if str(event.raw_data.get("command_type", "")) not in {"MOVE", "MOVE_ONE_STEP"}:
            continue
        move_count += 1
        raw_distance = event.raw_data.get("distance_km")
        raw_time = event.raw_data.get("travel_time_min")
        if isinstance(raw_distance, (int, float)) and not isinstance(raw_distance, bool) and math.isfinite(raw_distance):
            distance_km += float(raw_distance)
            vehicle_type = vehicle_by_truck.get(str(event.raw_data.get("truck_id")), "DEFAULT")
            rate = FUEL_LITRES_PER_KM.get(vehicle_type, DEFAULT_FUEL_LITRES_PER_KM)
            fuel_litres += float(raw_distance) * rate
        if isinstance(raw_time, (int, float)) and not isinstance(raw_time, bool) and math.isfinite(raw_time):
            travel_time_min += float(raw_time)
    estimated_fuel = round(fuel_litres, 3)
    return {
        "moves_executed": move_count,
        "travel_distance_km": round(distance_km, 3),
        "travel_time_min": round(travel_time_min, 2),
        "estimated_fuel_litres": estimated_fuel,
        "estimated_fuel_cost_inr": round(estimated_fuel * FUEL_PRICE_INR_PER_LITRE, 2),
        "estimate_assumptions": {
            "fuel_litres_per_km": {**FUEL_LITRES_PER_KM, "DEFAULT": DEFAULT_FUEL_LITRES_PER_KM},
            "fuel_price_inr_per_litre": FUEL_PRICE_INR_PER_LITRE,
            "note": "Rough planning estimate only; not calibrated to a real fleet.",
        },
    }


def _collected_bin_ids(app, since_index: int) -> set[str]:
    events = app.state.event_store.list_all()[since_index:]
    return {
        str(event.raw_data.get("bin_id"))
        for event in events
        if event.event_type == EventType.COLLECT_COMPLETED and event.raw_data.get("bin_id")
    }


def _collected_weight_kg(app, since_index: int) -> float:
    total = 0.0
    for event in app.state.event_store.list_all()[since_index:]:
        if event.event_type == EventType.COLLECT_COMPLETED:
            total += float(event.raw_data.get("collected_weight_kg") or 0)
    return round(total, 2)


def build_simulator_facts(app, run: dict[str, Any], stats: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    stats = stats or {}
    events = app.state.event_store.list_all()
    start_index = int(run.get("start_event_index", 0))
    run_events = events[start_index:]
    counts = Counter(event.event_type.value for event in run_events)
    start_tick = int(run.get("start_tick", 0))
    end_tick = app.state.clock.tick_number
    command_events = [
        event for event in run_events
        if event.event_type in {
            EventType.COMMAND_EXECUTED, EventType.COMMAND_FAILED, EventType.COLLECT_COMPLETED,
        }
    ]
    accepted = sum(
        event.event_type in {EventType.COMMAND_EXECUTED, EventType.COLLECT_COMPLETED}
        for event in command_events
    )
    rejected = sum(event.event_type == EventType.COMMAND_FAILED for event in command_events)
    executed = sum(
        event.event_type in {EventType.COMMAND_EXECUTED, EventType.COLLECT_COMPLETED}
        for event in command_events
    )
    route_commits = sum(
        1
        for event in run_events
        if event.event_type in {EventType.COMMAND_EXECUTED, EventType.COLLECT_COMPLETED}
        and str(event.raw_data.get("command_type", "")) in {"ROUTE", "SET_ROUTE", "RETURN_TO_DEPOT"}
    )
    collected_ids = _collected_bin_ids(app, start_index)
    unserved_bins = sorted(
        bin_public.bin_id for bin_public in app.state.bins if bin_public.bin_id not in collected_ids
    )
    start_observation_sequence = int(run.get("start_observation_sequence", 0))
    run_observations = [
        item for item in app.state.observation_store.list_all()
        if int(getattr(item, "sequence", 0)) > start_observation_sequence
    ]
    latencies = list(stats.get("decision_latencies_ms") or run.get("decision_latencies_ms") or [])
    latency_summary = {
        "count": len(latencies),
        "mean_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
        "max_ms": round(max(latencies), 2) if latencies else None,
    }
    tick_length = int(getattr(app.state, "tick_length_minutes", 5))
    estimates = movement_estimates(app, run_events)
    return {
        **estimates,
        "start_tick": start_tick,
        "end_tick": end_tick,
        "sim_ticks_advanced": end_tick - start_tick,
        "sim_minutes_elapsed": (end_tick - start_tick) * tick_length,
        "sim_start_time": with_timezone_offset(str(run.get("sim_start_time", ""))),
        "sim_end_time": with_timezone_offset(app.state.clock.sim_datetime.isoformat()),
        "observations": len(run_observations),
        "worker_observations": sum(
            1 for item in run_observations if getattr(item, "source", "SENSOR") == "WORKER"
        ),
        "events_by_type": dict(sorted(counts.items())),
        "commands_received": int(stats.get("commands_received", len(command_events))),
        "commands_accepted": int(stats.get("commands_accepted", accepted)),
        "commands_rejected": int(stats.get("commands_rejected", rejected)),
        "commands_executed": int(stats.get("commands_executed", executed)),
        "commands_replayed": int(stats.get("commands_replayed", 0)),
        "command_invalidations": counts[EventType.COMMAND_INVALIDATED.value],
        "successful_collections": counts[EventType.COLLECT_COMPLETED.value],
        "route_commits": route_commits,
        "bins_collected": len(collected_ids),
        "total_bins": len(app.state.bins),
        "unserved_bin_ids": unserved_bins,
        "collected_weight_kg": _collected_weight_kg(app, start_index),
        "roads_blocked": sum(
            1 for road in app.state.city_graph.list_roads()
            if road.road_status.value in {"BLOCKED", "WATERLOGGED"}
        ),
        "trucks_not_available": sum(
            1 for truck in app.state.trucks if truck.status.value != "AVAILABLE"
        ),
        "decision_rounds": int(stats.get("decision_rounds", run.get("decision_rounds", 0))),
        "decision_latency_ms": latency_summary,
        "relay_errors": len(run.get("relay_errors") or []),
    }


def build_system_reported(run: dict[str, Any], stats: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    stats = stats or {}
    reported = dict(run.get("system_reported_telemetry") or {})
    if "system_reported_optimization_calls" in stats:
        reported["optimization_calls"] = stats["system_reported_optimization_calls"]
    return {
        "trust": "untrusted_self_reported",
        "system_declared_version": run.get("algorithm_version"),
        **reported,
    }


def build_run_metrics(app, run: dict[str, Any], stats: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    return {
        "simulator_facts": build_simulator_facts(app, run, stats),
        "system_reported": build_system_reported(run, stats),
        "evaluator_metrics": evaluator_metrics(app, run),
    }

