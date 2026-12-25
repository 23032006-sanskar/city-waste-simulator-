"""v1 run management, contract auto relay, export, comparison and replay."""

import csv
import io
import json
import threading
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from adapters.base import AdapterError
from adapters.generic_rest import GenericRestAdapter
from api.routers import benchmark_router as legacy_runs
from benchmark.comparison import compare_runs
from benchmark.contract_runner import new_contract_stats, run_contract_rounds
from benchmark.facts import all_bins_collected
from benchmark.public_snapshot import with_timezone_offset
from benchmark.replay import apply_run_plan
from benchmark.run_manager import create_v1_run, finish_v1_run, require_idle

router = APIRouter()


class PlanEventRequest(BaseModel):
    tick: int = Field(ge=1, le=1_000_000)
    action: str = Field(min_length=1, max_length=80)
    params: dict[str, Any] = Field(default_factory=dict)


class V1RunStartRequest(BaseModel):
    system_name: str = Field(max_length=60)
    scenario_name: Optional[str] = Field(default=None, max_length=40)
    scenario_names: Optional[list[str]] = Field(default=None, max_length=30)
    events: Optional[list[PlanEventRequest]] = Field(default=None, max_length=500)
    algorithm_version: Optional[str] = Field(default=None, max_length=80)
    random_seed: Optional[str] = Field(default="deterministic-sha256", max_length=80)


class V1AutoRunRequest(V1RunStartRequest):
    decision_url: str = Field(max_length=2048)
    max_rounds: int = Field(default=30, ge=1, le=500)
    round_delay_ms: int = Field(default=0, ge=0, le=10000)
    stop_when_all_collected: bool = True


class V1AutoStartRequest(V1RunStartRequest):
    decision_url: str = Field(max_length=2048)
    max_rounds: int = Field(default=300, ge=1, le=2000)
    round_delay_ms: int = Field(default=0, ge=0, le=10000)
    stop_when_all_collected: bool = True


class CompareRequest(BaseModel):
    run_ids: list[str] = Field(min_length=1, max_length=20)


def _system_name(raw: str) -> str:
    name = raw.strip()
    if not name or len(name) > 60:
        raise HTTPException(status_code=422, detail="System name must be 1 to 60 characters.")
    return name


def _check_rate(request: Request, limiter_name: str) -> None:
    limiter = getattr(request.app.state, limiter_name)
    if not limiter.allow():
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Try again later.",
            headers={"Retry-After": "60"},
        )


def _make_adapter(decision_url: str) -> GenericRestAdapter:
    try:
        return GenericRestAdapter(decision_url)
    except AdapterError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def _adapter_info(adapter: GenericRestAdapter) -> dict[str, str]:
    return {"name": adapter.name, "version": adapter.version}


@router.post("/runs")
def start_v1_run(request: Request, body: V1RunStartRequest) -> dict[str, Any]:
    app = request.app
    _check_rate(request, "run_limiter")
    with app.state.run_lock:
        store = app.state.run_store
        require_idle(store)
        system_name = _system_name(body.system_name)
        scenario, names, scenario_id, plan_events = legacy_runs._prepare_world(
            app, body.scenario_name, body.scenario_names, body.events
        )
        return create_v1_run(
            app, store,
            system_name=system_name,
            scenario=scenario, scenario_names=names, scenario_id=scenario_id,
            plan_events=plan_events,
            algorithm_version=body.algorithm_version,
            random_seed=body.random_seed,
        )


@router.post("/runs/compare")
def compare_stored_runs(request: Request, body: CompareRequest) -> dict[str, Any]:
    store = request.app.state.run_store
    runs = []
    for run_id in body.run_ids:
        run = store.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"Unknown run: {run_id}")
        runs.append(run)
    return compare_runs(runs)


@router.get("/runs")
def list_v1_runs(request: Request) -> dict[str, Any]:
    store = request.app.state.run_store
    runs = sorted(store.list(), key=lambda run: run["started_at_utc"])
    active = next((run for run in runs if run.get("status") == "running"), None)
    return {
        "active_run": active,
        "runs": [run for run in reversed(runs) if run.get("status") != "running"],
    }


@router.get("/runs/{run_id}")
def get_v1_run(request: Request, run_id: str) -> dict[str, Any]:
    run = request.app.state.run_store.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Unknown run")
    return run


@router.delete("/runs/{run_id}")
def delete_v1_run(request: Request, run_id: str) -> dict[str, Any]:
    app = request.app
    store = app.state.run_store
    with app.state.run_lock:
        run = store.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Unknown run")
        if run.get("status") == "running":
            raise HTTPException(status_code=409, detail="Finish the run before deleting it.")
        store.delete(run_id)
    return {"deleted": run_id}


@router.post("/runs/{run_id}/finish")
def finish_v1(request: Request, run_id: str) -> dict[str, Any]:
    app = request.app
    store = app.state.run_store
    run = store.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Unknown run")
    if run.get("status") != "running":
        raise HTTPException(status_code=409, detail="Run is already finished.")
    control = app.state.run_controls.get(run_id)
    if control is not None:
        control["stop"].set()
        control["thread"].join(timeout=2.0)
    with app.state.run_lock:
        fresh = store.get(run_id)
        if fresh and fresh.get("status") != "running":
            return fresh
        return finish_v1_run(app, store, fresh or run, "manual_stop")


@router.post("/benchmark/auto")
def contract_auto_run(request: Request, body: V1AutoRunRequest) -> dict[str, Any]:
    app = request.app
    _check_rate(request, "relay_limiter")
    adapter = _make_adapter(body.decision_url)
    with app.state.run_lock:
        _check_rate(request, "run_limiter")
        store = app.state.run_store
        require_idle(store)
        system_name = _system_name(body.system_name)
        scenario, names, scenario_id, plan_events = legacy_runs._prepare_world(
            app, body.scenario_name, body.scenario_names, body.events
        )
        run = create_v1_run(
            app, store,
            system_name=system_name,
            scenario=scenario, scenario_names=names, scenario_id=scenario_id,
            plan_events=plan_events,
            adapter_name=adapter.name, adapter_version=adapter.version,
            algorithm_version=body.algorithm_version,
            random_seed=body.random_seed,
        )
    errors, reason, stats = run_contract_rounds(
        app,
        adapter=adapter,
        run_id=run["run_id"],
        scenario_id=scenario_id,
        max_rounds=body.max_rounds,
        round_delay_ms=body.round_delay_ms,
        all_collected=(
            (lambda: all_bins_collected(app, run["start_event_index"]))
            if body.stop_when_all_collected else None
        ),
    )
    fresh = store.get(run["run_id"]) or run
    if errors:
        fresh["relay_errors"] = errors[:20]
    return finish_v1_run(app, store, fresh, reason, stats)


def _contract_auto_worker(
    app, run_id: str, scenario_id: Optional[str], adapter: GenericRestAdapter,
    max_rounds: int, round_delay_ms: int, stop_when_all_collected: bool,
) -> None:
    store = app.state.run_store
    control = app.state.run_controls.get(run_id) or {"stop": threading.Event()}
    run = store.get(run_id)
    errors: list[str] = []
    reason = "relay_error"
    stats = new_contract_stats()
    try:
        errors, reason, stats = run_contract_rounds(
            app,
            adapter=adapter,
            run_id=run_id,
            scenario_id=scenario_id,
            max_rounds=max_rounds,
            round_delay_ms=round_delay_ms,
            stop_event=control["stop"],
            all_collected=(
                (lambda: all_bins_collected(app, run["start_event_index"]))
                if stop_when_all_collected else None
            ),
        )
    except Exception as error:  # never leave a run stuck in "running"
        errors.append(f"auto test stopped on an internal error: {error}")
        reason = "relay_error"
    finally:
        try:
            with app.state.run_lock:
                current = store.get(run_id)
                if current is not None and current.get("status") == "running":
                    if errors:
                        current["relay_errors"] = errors[:20]
                    if control["stop"].is_set():
                        reason = "manual_stop"
                    finish_v1_run(app, store, current, reason, stats)
        finally:
            app.state.run_controls.pop(run_id, None)


@router.post("/benchmark/auto-start")
def contract_auto_start(request: Request, body: V1AutoStartRequest) -> dict[str, Any]:
    app = request.app
    _check_rate(request, "relay_limiter")
    adapter = _make_adapter(body.decision_url)
    with app.state.run_lock:
        _check_rate(request, "run_limiter")
        store = app.state.run_store
        require_idle(store)
        system_name = _system_name(body.system_name)
        scenario, names, scenario_id, plan_events = legacy_runs._prepare_world(
            app, body.scenario_name, body.scenario_names, body.events
        )
        run = create_v1_run(
            app, store,
            system_name=system_name,
            scenario=scenario, scenario_names=names, scenario_id=scenario_id,
            plan_events=plan_events,
            adapter_name=adapter.name, adapter_version=adapter.version,
            algorithm_version=body.algorithm_version,
            random_seed=body.random_seed,
        )
        stop = threading.Event()
        thread = threading.Thread(
            target=_contract_auto_worker,
            args=(app, run["run_id"], scenario_id, adapter, body.max_rounds,
                  body.round_delay_ms, body.stop_when_all_collected),
            daemon=True,
        )
        app.state.run_controls[run["run_id"]] = {"stop": stop, "thread": thread}
        thread.start()
        return run


@router.get("/runs/{run_id}/export")
def export_v1_run(
    request: Request,
    run_id: str,
    format: str = Query(default="json", pattern="^(json|csv)$"),
):
    run = request.app.state.run_store.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Unknown run")
    if format == "json":
        return JSONResponse(
            content=run,
            headers={"Content-Disposition": f'attachment; filename="{run_id}-bundle.json"'},
        )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["sequence", "event_id", "timestamp", "event_type", "entity_id", "raw_data"])
    for event in run.get("timeline") or []:
        writer.writerow([
            event.get("sequence"), event.get("event_id"), event.get("timestamp"),
            event.get("event_type"), event.get("entity_id"),
            json.dumps(event.get("raw_data") or {}, sort_keys=True),
        ])
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{run_id}-timeline.csv"'},
    )


@router.post("/runs/{run_id}/replay")
def replay_v1_run(request: Request, run_id: str) -> dict[str, Any]:
    app = request.app
    run = app.state.run_store.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Unknown run")
    with app.state.run_lock:
        require_idle(app.state.run_store)
        try:
            result = apply_run_plan(app, run)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {
            "run_id": run_id,
            **result,
            "note": "World reset and saved plan loaded. No decision commands are replayed.",
        }
