"""Mechanical relay for testing an external decision app. It never decides anything itself."""
import time
from typing import Any

import httpx

from api.schemas.command_schemas import (
    CollectRequest,
    DispatchRequest,
    MoveRequest,
    ReturnToDepotRequest,
    RouteRequest,
)
from benchmark.facts import public_facts

COMMAND_PATHS = {"/dispatch", "/route", "/move", "/collect", "/return-to-depot"}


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


def relay_run(app, *, decision_url: str, max_rounds: int, round_delay_ms: int) -> list[str]:
    """Send public facts, apply the returned commands, step forward. Returns relay errors.

    Each round: POST facts to the decision app -> apply its commands -> step one tick,
    unless the app answers with {"done": true}.
    """
    errors: list[str] = []
    with httpx.Client(timeout=10.0) as client:
        for _ in range(max_rounds):
            facts = public_facts(app)
            try:
                response = client.post(decision_url, json=facts)
                response.raise_for_status()
                answer = response.json()
            except (httpx.HTTPError, ValueError) as error:
                errors.append(f"decision app call failed: {error}")
                return errors
            if not isinstance(answer, dict):
                errors.append("decision app response must be a JSON object")
                return errors
            commands = answer.get("commands") or []
            if not isinstance(commands, list):
                errors.append("decision app 'commands' must be a list")
                return errors
            for item in commands:
                problem = _apply_command(app.state.command_engine, item)
                if problem:
                    errors.append(problem)
            if answer.get("done") is True:
                return errors
            app.state.simulation_engine.tick()
            if round_delay_ms > 0:
                time.sleep(round_delay_ms / 1000.0)
    return errors
