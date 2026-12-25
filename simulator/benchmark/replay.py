"""Deterministic replay of a saved run plan."""

from pathlib import Path
from typing import Any

import re

import yaml

_LIBRARY = Path(__file__).resolve().parent.parent / "scenarios" / "library"
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


def _tick_key(action: Any) -> int:
    if isinstance(action, dict) and isinstance(action.get("tick"), int) and not isinstance(action.get("tick"), bool):
        return action["tick"]
    return 0


def apply_run_plan(app, run: dict[str, Any]) -> dict[str, Any]:
    """Reset the world and load the saved scenario plan of a run, without decisions."""
    plan = run.get("plan") or {}
    scenario_names = list(plan.get("scenarios") or [])
    if not scenario_names and run.get("scenario"):
        scenario_names = [run["scenario"]]
    actions: list[dict[str, Any]] = []
    for name in scenario_names:
        if not isinstance(name, str) or not _NAME_RE.match(name):
            raise ValueError(f"Saved scenario name is invalid: {name!r}")
        path = _LIBRARY / f"{name}.yaml"
        if not path.is_file() or path.resolve().parent != _LIBRARY.resolve():
            raise ValueError(f"Saved scenario is not in the library: {name}")
        definition = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(definition, dict):
            raise ValueError(f"Saved scenario is invalid: {name}")
        actions.extend(definition.get("scripted_events") or [])
    actions.extend(plan.get("events") or [])
    if not scenario_names and not actions:
        app.state.reset_world()
        return {"scenario_id": None, "scheduled_actions": 0}
    actions.sort(key=_tick_key)
    scenario_id = run.get("scenario_id") or "replay-plan"
    definition = {"scenario": {"id": scenario_id}, "scripted_events": actions}
    app.state.scenario_engine.validate(definition)
    app.state.reset_world()
    app.state.scenario_engine.load(definition)
    return {"scenario_id": scenario_id, "scheduled_actions": len(actions)}
