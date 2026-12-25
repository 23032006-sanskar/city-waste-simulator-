"""Mechanical relay for testing an external decision app. It never decides anything itself.

Uses the same validated outbound adapter as the v1 contract relay: SSRF checks,
DNS revalidation, no redirects, timeout, response size cap and JSON depth cap.
"""
import threading
from typing import Any, Callable, Optional

from adapters.base import AdapterError
from adapters.generic_rest import GenericRestAdapter
from api.schemas.command_schemas import (
    CollectRequest,
    DispatchRequest,
    MoveRequest,
    ReturnToDepotRequest,
    RouteRequest,
)
from benchmark.facts import public_facts

COMMAND_PATHS = {"/dispatch", "/route", "/move", "/collect", "/return-to-depot"}
_MAX_COMMANDS_PER_ROUND = 500


def _apply_command(engine, item: Any) -> str | None:
    """Run one command returned by the external app. Returns an error text or None."""
    if not isinstance(item, dict):
        return "command must be an object"
    path = item.get("path")
    body = item.get("body") or {}
    if path not in COMMAND_PATHS:
        return f"unsupported command path: {path!r}"
    try:
        if path == "/dispatch":
            req = DispatchRequest(**body)
            engine.dispatch(req.truck_id, req.target_node_id)
        elif path == "/route":
            req = RouteRequest(**body)
            engine.route(req.truck_id, req.path)
        elif path == "/move":
            req = MoveRequest(**body)
            engine.move(req.truck_id)
        elif path == "/collect":
            req = CollectRequest(**body)
            engine.collect(req.truck_id, req.bin_id)
        else:
            req = ReturnToDepotRequest(**body)
            engine.return_to_depot(req.truck_id, req.path)
    except Exception as error:  # body returned by the external app is invalid
        return f"invalid {path} body: {error}"
    return None


def relay_rounds(
    app,
    *,
    decision_url: str,
    max_rounds: int,
    round_delay_ms: int,
    stop_event: Optional[threading.Event] = None,
    all_collected: Optional[Callable[[], bool]] = None,
    adapter: Optional[GenericRestAdapter] = None,
) -> tuple[list[str], str]:
    """Send public facts, apply returned commands, step forward.

    Returns (relay errors, stop reason). Stop reasons are facts:
    manual_stop, all_bins_collected, decision_app_done, max_rounds, relay_error.
    """
    errors: list[str] = []
    stop = stop_event or threading.Event()
    if adapter is None:
        try:
            adapter = GenericRestAdapter(decision_url)
        except AdapterError as error:
            return [str(error)], "relay_error"
    for _ in range(max_rounds):
        if stop.is_set():
            return errors, "manual_stop"
        lock = getattr(app.state, "run_lock", None)
        if lock is not None:
            with lock:
                facts = public_facts(app)
        else:
            facts = public_facts(app)
        try:
            answer = adapter.decide(facts)
        except AdapterError as error:
            errors.append(str(error))
            return errors, "relay_error"
        if stop.is_set():
            return errors, "manual_stop"
        if not isinstance(answer, dict):
            errors.append("decision app response must be a JSON object")
            return errors, "relay_error"
        commands = answer.get("commands") or []
        if not isinstance(commands, list):
            errors.append("decision app 'commands' must be a list")
            return errors, "relay_error"
        if len(commands) > _MAX_COMMANDS_PER_ROUND:
            errors.append(f"decision app returned more than {_MAX_COMMANDS_PER_ROUND} commands in one round")
            return errors, "relay_error"
        # Apply one round's commands as a batch so another tick or request
        # cannot interleave between commands.
        if lock is not None:
            lock.acquire()
        try:
            for item in commands:
                if stop.is_set():
                    return errors, "manual_stop"
                problem = _apply_command(app.state.command_engine, item)
                if problem:
                    errors.append(problem)
        finally:
            if lock is not None:
                lock.release()
        if all_collected is not None:
            if lock is not None:
                with lock:
                    collected = all_collected()
            else:
                collected = all_collected()
            if collected:
                return errors, "all_bins_collected"
        if answer.get("done") is True:
            return errors, "decision_app_done"
        if stop.is_set():
            return errors, "manual_stop"
        if lock is not None:
            with lock:
                app.state.simulation_engine.tick()
        else:
            app.state.simulation_engine.tick()
        if round_delay_ms > 0 and stop.wait(round_delay_ms / 1000.0):
            return errors, "manual_stop"
    return errors, "max_rounds"


def relay_run(app, *, decision_url: str, max_rounds: int, round_delay_ms: int) -> list[str]:
    """Blocking relay used by the one-call auto test. Returns relay errors."""
    errors, _ = relay_rounds(
        app,
        decision_url=decision_url,
        max_rounds=max_rounds,
        round_delay_ms=round_delay_ms,
    )
    return errors
