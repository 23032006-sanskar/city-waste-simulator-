"""Auto relay for the v1 contract. Sends only the public snapshot, applies
returned decision responses mechanically, steps time, and times each call."""

import threading
import time
from typing import Any, Callable, Optional

from pydantic import ValidationError

from adapters.base import AdapterError, DecisionAdapter
from api.schemas.v1_schemas import CONTRACT_VERSION, DecisionResponse
from benchmark.public_snapshot import build_public_snapshot


def new_contract_stats() -> dict[str, Any]:
    return {
        "decision_rounds": 0,
        "decision_latencies_ms": [],
        "commands_received": 0,
        "commands_accepted": 0,
        "commands_rejected": 0,
        "commands_executed": 0,
        "commands_replayed": 0,
        "system_reported_optimization_calls": 0,
    }


def run_contract_rounds(
    app,
    *,
    adapter: DecisionAdapter,
    run_id: str,
    scenario_id: Optional[str],
    max_rounds: int,
    round_delay_ms: int = 0,
    stop_event: Optional[threading.Event] = None,
    all_collected: Optional[Callable[[], bool]] = None,
) -> tuple[list[str], str, dict[str, Any]]:
    errors: list[str] = []
    stop = stop_event or threading.Event()
    stats = new_contract_stats()
    service = app.state.contract_service

    for _ in range(max_rounds):
        if stop.is_set():
            return errors, "manual_stop", stats
        with app.state.run_lock:
            snapshot = build_public_snapshot(app, run_id=run_id, scenario_id=scenario_id)
        started = time.perf_counter()
        try:
            raw = adapter.decide(snapshot)
        except AdapterError as error:
            errors.append(str(error))
            return errors, "relay_error", stats
        stats["decision_latencies_ms"].append(round((time.perf_counter() - started) * 1000.0, 3))
        if stop.is_set():
            return errors, "manual_stop", stats
        if not isinstance(raw, dict):
            errors.append("decision app response must be a JSON object")
            return errors, "relay_error", stats
        try:
            decision = DecisionResponse.model_validate(raw)
        except ValidationError as error:
            errors.append(f"invalid decision response: {error.errors()[0].get('msg', 'validation error')}")
            return errors, "relay_error", stats
        if decision.contract_version != CONTRACT_VERSION:
            errors.append(f"unsupported contract_version: {decision.contract_version}")
            return errors, "relay_error", stats
        stats["decision_rounds"] += 1

        status, payload = service.execute_decision(decision)
        if status != 200:
            errors.append(
                f"decision rejected ({payload.get('reason_code')}): {payload.get('detail')}"
            )
            return errors, "relay_error", stats

        stats["commands_received"] += payload["summary"]["received"]
        stats["commands_accepted"] += payload["summary"]["accepted"]
        stats["commands_rejected"] += payload["summary"]["rejected"]
        stats["commands_executed"] += payload["summary"]["executed"]
        stats["commands_replayed"] += payload["summary"]["replayed"]
        for result in payload["results"]:
            if not result["accepted"]:
                errors.append(
                    f"command {result['command_id']} rejected ({result['reason_code']}): {result['detail']}"
                )
        telemetry = decision.telemetry or {}
        calls = telemetry.get("optimization_calls")
        if isinstance(calls, int) and not isinstance(calls, bool) and calls >= 0:
            stats["system_reported_optimization_calls"] += calls
            with app.state.run_lock:
                run = app.state.run_store.get(run_id)
                if run is not None:
                    reported = run.setdefault("system_reported_telemetry", {})
                    reported["optimization_calls"] = stats["system_reported_optimization_calls"]
                    reported["decision_rounds_reported"] = int(telemetry.get("decision_rounds", 0) or 0)
                    app.state.run_store.add(run)

        if all_collected is not None:
            with app.state.run_lock:
                collected = all_collected()
            if collected:
                return errors, "all_bins_collected", stats
        if decision.done is True:
            return errors, "decision_app_done", stats
        if stop.is_set():
            return errors, "manual_stop", stats
        with app.state.run_lock:
            app.state.simulation_engine.tick()
        if round_delay_ms > 0 and stop.wait(round_delay_ms / 1000.0):
            return errors, "manual_stop", stats
    return errors, "max_rounds", stats
