"""Benchmark runs for testing external decision apps. Records facts only; no scores or ranking."""
from datetime import datetime, timezone
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from api.routers import scenarios_router
from benchmark.auto_runner import relay_run
from benchmark.facts import run_metrics
from scenarios.scenario_loader import ScenarioValidationError

router = APIRouter()


class RunStartRequest(BaseModel):
    system_name: str
    scenario_name: str | None = None


class AutoRunRequest(BaseModel):
    system_name: str
    decision_url: str
    scenario_name: str | None = None
    max_rounds: int = Field(default=30, ge=1, le=500)
    round_delay_ms: int = Field(default=0, ge=0, le=10000)


def _system_name(raw: str) -> str:
    name = raw.strip()
    if not name or len(name) > 60:
        raise HTTPException(status_code=422, detail="System name must be 1 to 60 characters.")
    return name


def _active_run(store):
    return next((run for run in store.list() if run.get("status") == "running"), None)


def _require_idle(store) -> None:
    if _active_run(store):
        raise HTTPException(status_code=409, detail="A run is already active. Finish it first.")


def _prepare_world(app, scenario_name: str | None) -> tuple[str | None, str | None]:
    """Check the scenario, reset the world, and load it. Returns (library name, scenario id)."""
    definition = None
    if scenario_name:
        path = scenarios_router._LIBRARY / f"{scenario_name}.yaml"
        if not path.is_file() or path.parent != scenarios_router._LIBRARY:
            raise HTTPException(status_code=404, detail="Unknown scenario")
        try:
            definition = yaml.safe_load(path.read_text(encoding="utf-8"))
            app.state.scenario_engine.validate(definition)
        except ScenarioValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
    app.state.reset_world()
    if definition is not None:
        app.state.scenario_engine.load(definition)
        return scenario_name, app.state.scenario_engine.scenario.scenario_id
    return None, None


def _create_run(
    app, store, system_name: str, scenario_name: str | None, scenario_id: str | None
) -> dict[str, Any]:
    run = {
        "run_id": store.next_id(),
        "system_name": system_name,
        "scenario": scenario_name,
        "scenario_id": scenario_id,
        "status": "running",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "start_tick": app.state.clock.tick_number,
        "sim_start_time": app.state.clock.sim_datetime.isoformat(),
    }
    store.add(run)
    return run


def _finish_run(app, store, run: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    started = datetime.fromisoformat(run["started_at_utc"])
    run.update(run_metrics(app, run))
    run["finished_at_utc"] = now.isoformat()
    run["wall_seconds"] = round((now - started).total_seconds(), 3)
    run["status"] = "finished"
    store.add(run)
    return run


@router.post("/runs/start")
def start_run(request: Request, body: RunStartRequest) -> dict[str, Any]:
    store = request.app.state.run_store
    _require_idle(store)
    system_name = _system_name(body.system_name)
    scenario_name, scenario_id = _prepare_world(request.app, body.scenario_name)
    return _create_run(request.app, store, system_name, scenario_name, scenario_id)


@router.post("/runs/{run_id}/finish")
def finish_run(request: Request, run_id: str) -> dict[str, Any]:
    store = request.app.state.run_store
    run = store.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Unknown run")
    if run.get("status") != "running":
        raise HTTPException(status_code=409, detail="Run is already finished.")
    return _finish_run(request.app, store, run)


@router.get("/runs")
def list_runs(request: Request) -> dict[str, Any]:
    store = request.app.state.run_store
    runs = sorted(store.list(), key=lambda run: run["started_at_utc"])
    return {
        "active_run": _active_run(store),
        "runs": [run for run in reversed(runs) if run.get("status") != "running"],
    }


@router.get("/runs/{run_id}")
def get_run(request: Request, run_id: str) -> dict[str, Any]:
    run = request.app.state.run_store.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Unknown run")
    return run


@router.delete("/runs/{run_id}")
def delete_run(request: Request, run_id: str) -> dict[str, Any]:
    store = request.app.state.run_store
    run = store.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Unknown run")
    if run.get("status") == "running":
        raise HTTPException(status_code=409, detail="Finish the run before deleting it.")
    store.delete(run_id)
    return {"deleted": run_id}


@router.post("/benchmark/auto-run")
def auto_run(request: Request, body: AutoRunRequest) -> dict[str, Any]:
    """Test an external decision app: send facts, apply its commands, step, time it."""
    if not body.decision_url.startswith(("http://", "https://")):
        raise HTTPException(status_code=422, detail="decision_url must start with http:// or https://")
    store = request.app.state.run_store
    _require_idle(store)
    system_name = _system_name(body.system_name)
    scenario_name, scenario_id = _prepare_world(request.app, body.scenario_name)
    run = _create_run(request.app, store, system_name, scenario_name, scenario_id)
    errors = relay_run(
        request.app,
        decision_url=body.decision_url,
        max_rounds=body.max_rounds,
        round_delay_ms=body.round_delay_ms,
    )
    if errors:
        run["relay_errors"] = errors[:20]
    return _finish_run(request.app, store, run)
