"""Evaluation plane snapshot: hidden ground truth and factual post-run metrics.

Only the simulator evaluator reads this module. It is never part of a decision
payload sent to a tested system.
"""

from collections import Counter
from datetime import datetime
from typing import Any

from events.event import EventType
from ground_truth.bin_ground_truth import SensorCondition


def _events(app) -> list:
    return app.state.event_store.list_all()


def evaluator_metrics(app, run: dict[str, Any]) -> dict[str, Any]:
    """Factual metrics computed from hidden ground truth after or during a run."""
    events = _events(app)
    start_index = int(run.get("start_event_index", 0))
    collected = {
        str(event.raw_data.get("bin_id"))
        for event in events[start_index:]
        if event.event_type == EventType.COLLECT_COMPLETED and event.raw_data.get("bin_id")
    }
    start_tick = int(run.get("start_tick", 0))
    store = app.state.ground_truth_store
    total_uncollected_waste_kg = 0.0
    unserved_waste_kg = 0.0
    bins_at_capacity = 0
    bins_at_or_above_90pct = 0
    for bin_public in app.state.bins:
        truth = store.get_bin_ground_truth(bin_public.bin_id)
        total_uncollected_waste_kg += truth.actual_fill_kg
        if bin_public.bin_id not in collected:
            unserved_waste_kg += truth.actual_fill_kg
        if truth.actual_fill_pct >= 100.0:
            bins_at_capacity += 1
        if truth.actual_fill_pct >= 90.0:
            bins_at_or_above_90pct += 1
    run_history = [record for record in store.list_history() if record.tick_number > start_tick]
    capacity_tick_records = sum(1 for record in run_history if record.actual_fill_pct >= 100.0)
    # Define an overflow incident as a new run of full-bin tick records for a bin.
    overflow_incidents = 0
    previous: dict[str, tuple[int, bool]] = {}
    for record in sorted(run_history, key=lambda item: (item.bin_id, item.tick_number)):
        is_full = record.actual_fill_pct >= 100.0
        prev_tick, prev_full = previous.get(record.bin_id, (0, False))
        if is_full and not (prev_full and record.tick_number == prev_tick + 1):
            overflow_incidents += 1
        previous[record.bin_id] = (record.tick_number, is_full)
    unserved_by_type = Counter(
        bin_public.location_type.value
        for bin_public in app.state.bins
        if bin_public.bin_id not in collected
    )
    sensor_fault_total = 0
    sensor_fault_collected = 0
    waiting_minutes = []
    now = app.state.clock.sim_datetime
    sensor_engine = getattr(app.state.simulation_engine, "_sensor_engine", None)
    for bin_public in app.state.bins:
        truth = store.get_bin_ground_truth(bin_public.bin_id)
        if sensor_engine is not None:
            condition = sensor_engine.effective_condition(bin_public.bin_id)
        else:
            condition = truth.actual_sensor_condition
        faulty = condition != SensorCondition.NORMAL
        if faulty:
            sensor_fault_total += 1
            if bin_public.bin_id in collected:
                sensor_fault_collected += 1
        if bin_public.bin_id not in collected:
            try:
                last = datetime.fromisoformat(str(truth.actual_last_collected_time))
                waiting_minutes.append(max(0.0, (now - last).total_seconds() / 60.0))
            except (TypeError, ValueError):
                pass
    return {
        "source": "hidden_ground_truth_evaluator_only",
        "total_uncollected_waste_kg": round(total_uncollected_waste_kg, 3),
        "unserved_waste_kg": round(unserved_waste_kg, 3),
        "bins_at_capacity": bins_at_capacity,
        "bins_at_or_above_90pct": bins_at_or_above_90pct,
        "bin_at_capacity_tick_records": capacity_tick_records,
        "overflow_incidents": overflow_incidents,
        "unserved_bins_average_waiting_time_min": (
            round(sum(waiting_minutes) / len(waiting_minutes), 2) if waiting_minutes else None
        ),
        "sensor_fault_bins_total": sensor_fault_total,
        "sensor_fault_bins_collected": sensor_fault_collected,
        "unserved_bins_by_location_type": dict(sorted(unserved_by_type.items())),
        "unserved_hospital_bins": unserved_by_type.get("HOSPITAL", 0),
        "unserved_market_bins": unserved_by_type.get("MARKET", 0),
    }
