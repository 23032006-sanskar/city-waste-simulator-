"""Evaluation plane snapshot: hidden ground truth and factual post-run metrics.

Only the simulator evaluator reads this module. It is never part of a decision
payload sent to a tested system.
"""

from collections import Counter
from typing import Any

from events.event import EventType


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
    capacity_tick_records = sum(
        1
        for record in store.list_history()
        if record.tick_number > start_tick and record.actual_fill_pct >= 100.0
    )
    unserved_by_type = Counter(
        bin_public.location_type.value
        for bin_public in app.state.bins
        if bin_public.bin_id not in collected
    )
    return {
        "source": "hidden_ground_truth_evaluator_only",
        "total_uncollected_waste_kg": round(total_uncollected_waste_kg, 3),
        "unserved_waste_kg": round(unserved_waste_kg, 3),
        "bins_at_capacity": bins_at_capacity,
        "bins_at_or_above_90pct": bins_at_or_above_90pct,
        "bin_at_capacity_tick_records": capacity_tick_records,
        "unserved_bins_by_location_type": dict(sorted(unserved_by_type.items())),
        "unserved_hospital_bins": unserved_by_type.get("HOSPITAL", 0),
        "unserved_market_bins": unserved_by_type.get("MARKET", 0),
    }
