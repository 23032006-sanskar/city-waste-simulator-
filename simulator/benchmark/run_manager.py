"""v1 run records: creation, finish, timeline capture and recovery."""

import threading
from datetime import datetime, timezone
from typing import Any, Optional

from api.schemas.v1_schemas import CONTRACT_VERSION
from benchmark.public_snapshot import with_timezone_offset
from benchmark.run_metrics import build_run_metrics
from config.settings import settings


def active_run(store) -> Optional[dict]:
    return next((run for run in store.list() if run.get("status") == "running"), None)


def require_idle(store) -> None:
    if active_run(store) is not None:
        from fastapi import HTTPException

        raise HTTPException(status_code=409, detail="A run is already active. Finish it first.")


def create_v1_run(
    app,
    store,
    *,
    system_name: str,
    scenario: Optional[str],
    scenario_names: list[str],
    scenario_id: Optional[str],
    plan_events: list[dict[str, Any]],
    adapter_name: str = "manual",
    adapter_version: str = "1.0",
    algorithm_version: Optional[str] = None,
    random_seed: Optional[str] = "deterministic-sha256",
) -> dict[str, Any]:
    profile = getattr(app.state, "profile_info", None) or {}
    run = {
        "run_id": store.next_id(),
        "contract_version": CONTRACT_VERSION,
        "simulator_version": settings.simulator_version,
        "system_name": system_name,
        "adapter": {"name": adapter_name, "version": adapter_version},
        "algorithm_version": algorithm_version,
        "random_seed": random_seed,
        "city_profile": {
            "profile_id": profile.get("profile_id"),
            "version": profile.get("version"),
        },
        "scenario": scenario,
        "scenario_names": scenario_names,
        "scenario_id": scenario_id,
        "custom_events": len(plan_events),
        "plan": {"scenarios": list(scenario_names), "events": list(plan_events)},
        "live_additions": [],
        "status": "running",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "start_tick": app.state.clock.tick_number,
        "sim_start_time": app.state.clock.sim_datetime.isoformat(),
        "start_event_index": len(app.state.event_store.list_all()),
        "start_event_sequence": app.state.event_store.last_sequence,
        "start_observation_sequence": app.state.observation_store.last_sequence,
        "decision_rounds": 0,
        "decision_latencies_ms": [],
        "system_reported_telemetry": {},
        "relay_errors": [],
    }
    store.add(run)
    return run


def capture_timeline(app, run: dict[str, Any]) -> list[dict[str, Any]]:
    start_sequence = int(run.get("start_event_sequence", 0))
    return [
        {
            "sequence": event.sequence,
            "event_id": event.event_id,
            "timestamp": with_timezone_offset(event.timestamp),
            "event_type": event.event_type.value,
            "entity_id": event.entity_id,
            "raw_data": event.raw_data,
        }
        for event in app.state.event_store.list_all()
        if event.sequence > start_sequence
    ]


def finish_v1_run(
    app,
    store,
    run: dict[str, Any],
    stop_reason: str,
    stats: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    with app.state.run_lock:
        fresh = store.get(run["run_id"]) or run
        if fresh.get("status") != "running":
            return fresh
        if run.get("relay_errors") and not fresh.get("relay_errors"):
            fresh["relay_errors"] = run["relay_errors"]
        now = datetime.now(timezone.utc)
        started = datetime.fromisoformat(fresh["started_at_utc"])
        metrics = build_run_metrics(app, fresh, stats)
        fresh.update(metrics)
        fresh["stop_reason"] = stop_reason
        fresh["finished_at_utc"] = now.isoformat()
        fresh["wall_seconds"] = round((now - started).total_seconds(), 3)
        fresh["timeline"] = capture_timeline(app, fresh)
        fresh["status"] = "finished"
        store.add(fresh)
        return fresh


def recover_interrupted_runs(store) -> int:
    """Mark runs left 'running' by a previous process as interrupted."""
    recovered = 0
    now = datetime.now(timezone.utc).isoformat()
    for run in store.list():
        if run.get("status") == "running":
            run["status"] = "interrupted"
            run["stop_reason"] = "interrupted_by_restart"
            run["finished_at_utc"] = now
            store.add(run)
            recovered += 1
    return recovered


def worker_thread_alive(control: dict[str, Any]) -> bool:
    thread = control.get("thread")
    return isinstance(thread, threading.Thread) and thread.is_alive()
