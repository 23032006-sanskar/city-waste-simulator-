"""Scenario loading and custom scenario saving for reproducible simulator demonstrations."""
from enum import Enum
from pathlib import Path
import re
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from scenarios.scenario import Scenario
from scenarios.scenario_loader import ScenarioValidationError

router = APIRouter()
_LIBRARY = Path(__file__).resolve().parents[2] / "scenarios" / "library"
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


class ScenarioLibrarySaveRequest(BaseModel):
    name: str = Field(max_length=40)
    definition: dict[str, Any]
    overwrite: bool = False


def library_path(scenario_name: str) -> Path:
    """Return a safe path for a scenario library name, or raise 404."""
    if not isinstance(scenario_name, str) or not _NAME_RE.match(scenario_name):
        raise HTTPException(status_code=404, detail="Unknown scenario")
    path = _LIBRARY / f"{scenario_name}.yaml"
    if not path.is_file() or path.resolve().parent != _LIBRARY.resolve():
        raise HTTPException(status_code=404, detail="Unknown scenario")
    return path


def _scenario_document(scenario: Scenario) -> dict[str, Any]:
    return {
        "scenario": {"id": scenario.scenario_id},
        "scripted_events": [
            {
                "tick": action.tick,
                "action": action.action.value,
                "params": {
                    key: value.value if isinstance(value, Enum) else value
                    for key, value in action.params.items()
                },
            }
            for action in scenario.scripted_actions
        ],
    }


@router.get("/scenarios/current")
def get_current_scenario(request: Request) -> dict[str, Any]:
    with request.app.state.run_lock:
        scenario = request.app.state.scenario_engine.scenario
        if scenario is None:
            return {"scenario": None}
        return {"scenario": {"id": scenario.scenario_id, "scripted_events": [
            {"tick": item.tick, "action": item.action.value, "params": item.params}
            for item in scenario.scripted_actions
        ]}}


@router.post("/scenarios/load")
def load_scenario(request: Request, definition: dict[str, Any]) -> dict[str, Any]:
    try:
        with request.app.state.run_lock:
            scenario = request.app.state.scenario_engine.load(definition)
    except ScenarioValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"scenario_id": scenario.scenario_id, "scheduled_actions": len(scenario.scripted_actions)}


@router.get("/scenarios/library")
def list_scenarios() -> dict[str, list[str]]:
    return {"scenarios": sorted(path.stem for path in _LIBRARY.glob("*.yaml"))}


@router.post("/scenarios/library")
def save_library_scenario(request: Request, body: ScenarioLibrarySaveRequest) -> dict[str, Any]:
    """Save a validated raw-disturbance scenario as a library YAML file."""
    if not _NAME_RE.match(body.name):
        raise HTTPException(
            status_code=422,
            detail="Scenario name must use lowercase letters, digits, '_' or '-' (max 40 characters).",
        )
    try:
        scenario = request.app.state.scenario_engine.validate(body.definition)
    except ScenarioValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    path = _LIBRARY / f"{body.name}.yaml"
    with request.app.state.run_lock:
        if path.exists() and not body.overwrite:
            raise HTTPException(
                status_code=409,
                detail="Scenario name already exists. Set overwrite to true to replace it.",
            )
        _LIBRARY.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as scenario_file:
            yaml.safe_dump(_scenario_document(scenario), scenario_file, sort_keys=False)
    return {
        "name": body.name,
        "scenario_id": scenario.scenario_id,
        "scheduled_actions": len(scenario.scripted_actions),
    }


@router.post("/scenarios/library/{scenario_name}")
def load_library_scenario(request: Request, scenario_name: str) -> dict[str, Any]:
    with request.app.state.run_lock:
        path = library_path(scenario_name)
        try:
            definition = yaml.safe_load(path.read_text(encoding="utf-8"))
            scenario = request.app.state.scenario_engine.load(definition)
        except (OSError, ValueError, yaml.YAMLError) as error:
            raise HTTPException(status_code=422, detail=f"Scenario file is invalid: {error}") from error
        except ScenarioValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
    return {"scenario_id": scenario.scenario_id, "scheduled_actions": len(scenario.scripted_actions)}
