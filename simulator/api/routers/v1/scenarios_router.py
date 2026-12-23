"""v1 scenario discovery and validation helpers."""

from typing import Any

import yaml
from fastapi import APIRouter, HTTPException, Request

from api.routers import scenarios_router as legacy_scenarios_router
from scenarios.scenario import ScenarioActionType
from scenarios.scenario_loader import ScenarioValidationError

router = APIRouter()


@router.get("/scenarios/actions")
def list_scenario_actions() -> dict[str, list[str]]:
    return {"actions": [item.value for item in ScenarioActionType]}


@router.get("/scenarios/library")
def list_library_scenarios() -> dict[str, list[dict[str, Any]]]:
    library = legacy_scenarios_router._LIBRARY
    items = []
    for path in sorted(library.glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        actions = data.get("scripted_events") if isinstance(data, dict) else []
        items.append({
            "name": path.stem,
            "scenario_id": (data.get("scenario") or {}).get("id") if isinstance(data, dict) else None,
            "scheduled_actions": len(actions) if isinstance(actions, list) else 0,
        })
    return {"scenarios": items}


@router.post("/scenarios/validate")
def validate_scenario(request: Request, definition: dict[str, Any]) -> dict[str, Any]:
    try:
        scenario = request.app.state.scenario_engine.validate(definition)
    except ScenarioValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {
        "valid": True,
        "scenario_id": scenario.scenario_id,
        "scheduled_actions": len(scenario.scripted_actions),
    }
