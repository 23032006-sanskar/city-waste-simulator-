"""Benchmark runs for testing external decision apps. Records facts only; no scores or ranking."""
import threading
from datetime import datetime, timezone
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from adapters.base import AdapterError
from adapters.generic_rest import GenericRestAdapter
from api.routers import scenarios_router
from benchmark.auto_runner import relay_rounds
from benchmark.facts import all_bins_collected, run_metrics
from scenarios.scenario_loader import ScenarioValidationError

router = APIRouter()


class PlanEventRequest(BaseModel):
    tick: int = Field(ge=1, le=1_000_000)
    action: str = Field(min_length=1, max_length=80)
    params: dict[str, Any] = Field(default_factory=dict)


class RunStartRequest(BaseModel):
    system_name: str = Field(max_length=60)
    scenario_name: str | None = Field(default=None, max_length=40)
    scenario_names: list[str] | None = Field(default=None, max_length=30)
    events: list[PlanEventRequest] | None = Field(default=None, max_length=500)


class AutoRunRequest(BaseModel):
    system_name: str = Field(max_length=60)
    decision_url: str = Field(max_length=2048)
    scenario_name: str | None = Field(default=None, max_length=40)
    scenario_names: list[str] | None = Field(default=None, max_length=30)
    events: list[PlanEventRequest] | None = Field(default=None, max_length=500)
    max_rounds: int = Field(default=30, ge=1, le=500)
    round_delay_ms: int = Field(default=0, ge=0, le=10000)
    stop_when_all_collected: bool = True


class AutoStartRequest(BaseModel):
    system_name: str = Field(max_length=60)
    decision_url: str = Field(max_length=2048)
    scenario_name: str | None = Field(default=None, max_length=40)
    scenario_names: list[str] | None = Field(default=None, max_length=30)
    events: list[PlanEventRequest] | None = Field(default=None, max_length=500)
    max_rounds: int = Field(default=300, ge=1, le=2000)
    round_delay_ms: int = Field(default=0, ge=0, le=10000)
    stop_when_all_collected: bool = True


class LiveScenarioRequest(BaseModel):
    scenario_name: str = Field(max_length=40)


class LiveEventRequest(BaseModel):
    action: str = Field(min_length=1, max_length=80)
    params: dict[str, Any] = Field(default_factory=dict)
    tick: int | None = Field(default=None, ge=1, le=1_000_000)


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


def _library_definition(name: str) -> dict[str, Any]:
    path = scenarios_router.library_path(name.strip() if isinstance(name, str) else name)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise HTTPException(status_code=422, detail="Scenario file is invalid") from error
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="Scenario definition must be a mapping")
    return data


def _tick_key(action: Any) -> int:
    if isinstance(action, dict) and isinstance(action.get("tick"), int) and not isinstance(action.get("tick"), bool):
        return action["tick"]
    return 0


def _prepare_world(
    app,
    scenario_name: str | None,
    scenario_names: list[str] | None = None,
    events: list[PlanEventRequest] | None = None,
) -> tuple[str | None, list[str], str | None, list[dict[str, Any]]]:
    """Validate the plan, reset the world and load it.

    The plan is any number of library scenarios plus custom events (each with a tick
    and a location). Returns (single scenario name, all names, scenario id, custom events).
    """
    names = list(scenario_names) if scenario_names else ([scenario_name] if scenario_name else [])
    if len(names) > 30:
        raise HTTPException(status_code=422, detail="Add at most 30 scenarios to one test.")
    actions: list[dict[str, Any]] = []
    first_id: str | None = None
    for index, name in enumerate(names):
        definition = _library_definition(name)
        try:
            scenario = app.state.scenario_engine.validate(definition)
        except ScenarioValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        if index == 0:
            first_id = scenario.scenario_id
        actions.extend(definition.get("scripted_events") or [])
    custom = [event.model_dump() for event in (events or [])]
    if not names and not custom:
        app.state.reset_world()
        return None, [], None, []

    actions.extend(custom)
    actions.sort(key=_tick_key)
    if len(names) == 1 and not custom:
        plan_id = first_id
    elif names:
        plan_id = "combined-" + "-".join(names) + ("-plus-events" if custom else "")
    else:
        plan_id = "custom-plan"
    plan_id = (plan_id or "custom-plan")[:120]
    definition = {"scenario": {"id": plan_id}, "scripted_events": actions}
    try:
        app.state.scenario_engine.validate(definition)
    except ScenarioValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    app.state.reset_world()
    app.state.scenario_engine.load(definition)
    label = names[0] if len(names) == 1 else None
    return label, names, app.state.scenario_engine.scenario.scenario_id, custom


def _create_run(
    app,
    store,
    system_name: str,
    scenario: str | None,
    scenario_names: list[str],
    scenario_id: str | None,
    plan_events: list[dict[str, Any]],
) -> dict[str, Any]:
    run = {
        "run_id": store.next_id(),
        "system_name": system_name,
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
    }
    store.add(run)
    return run


def _finish_run(app, store, run: dict[str, Any], stop_reason: str) -> dict[str, Any]:
    with app.state.run_lock:
        fresh = store.get(run["run_id"]) or run
        if fresh.get("status") != "running":
            return fresh
        if run.get("relay_errors"):
            fresh["relay_errors"] = run["relay_errors"]
        now = datetime.now(timezone.utc)
        started = datetime.fromisoformat(fresh["started_at_utc"])
        fresh.update(run_metrics(app, fresh))
        fresh["stop_reason"] = stop_reason
        fresh["finished_at_utc"] = now.isoformat()
        fresh["wall_seconds"] = round((now - started).total_seconds(), 3)
        fresh["status"] = "finished"
        store.add(fresh)
        return fresh


def _auto_worker(
    app, run_id: str, decision_url: str, adapter: GenericRestAdapter, max_rounds: int,
    round_delay_ms: int, stop_when_all_collected: bool,
) -> None:
    store = app.state.run_store
    control = app.state.run_controls[run_id]
    run = store.get(run_id)
    errors: list[str] = []
    reason = "relay_error"
    try:
        errors, reason = relay_rounds(
            app,
            decision_url=decision_url,
            adapter=adapter,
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
                    _finish_run(app, store, current, reason)
        finally:
            app.state.run_controls.pop(run_id, None)


def maybe_finish_manual_run(app) -> None:
    """Auto-stop a manual run when the last trash can is collected."""
    store = getattr(app.state, "run_store", None)
    if store is None:
        return
    run = _active_run(store)
    if run is None or run.get("run_id") in getattr(app.state, "run_controls", {}):
        return
    if all_bins_collected(app, run.get("start_event_index", 0)):
        _finish_run(app, store, run, "all_bins_collected")


@router.post("/runs/start")
def start_run(request: Request, body: RunStartRequest) -> dict[str, Any]:
    app = request.app
    _check_rate(request, "run_limiter")
    with app.state.run_lock:
        store = app.state.run_store
        _require_idle(store)
        system_name = _system_name(body.system_name)
        scenario, names, scenario_id, plan_events = _prepare_world(
            app, body.scenario_name, body.scenario_names, body.events
        )
        return _create_run(app, store, system_name, scenario, names, scenario_id, plan_events)


@router.post("/runs/start-auto")
def start_auto_run(request: Request, body: AutoStartRequest) -> dict[str, Any]:
    """Start the timer and call the decision app in the background. Stop with /finish."""
    app = request.app
    _check_rate(request, "relay_limiter")
    adapter = _make_adapter(body.decision_url)
    with app.state.run_lock:
        _check_rate(request, "run_limiter")
        store = app.state.run_store
        _require_idle(store)
        system_name = _system_name(body.system_name)
        scenario, names, scenario_id, plan_events = _prepare_world(
            app, body.scenario_name, body.scenario_names, body.events
        )
        run = _create_run(app, store, system_name, scenario, names, scenario_id, plan_events)
        stop = threading.Event()
        thread = threading.Thread(
            target=_auto_worker,
            args=(app, run["run_id"], body.decision_url, adapter, body.max_rounds,
                  body.round_delay_ms, body.stop_when_all_collected),
            daemon=True,
        )
        app.state.run_controls[run["run_id"]] = {"stop": stop, "thread": thread}
        thread.start()
        return run


@router.post("/runs/active/scenario")
def add_live_scenario(request: Request, body: LiveScenarioRequest) -> dict[str, Any]:
    """Add a library scenario to the running test. Its actions start from the next step."""
    app = request.app
    with app.state.run_lock:
        store = app.state.run_store
        run = _active_run(store)
        if run is None:
            raise HTTPException(status_code=409, detail="No test is running. Start the timer first.")
        name = body.scenario_name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="scenario_name is required")
        definition = _library_definition(name)
        if len(run.get("scenario_names") or []) >= 30:
            raise HTTPException(status_code=422, detail="Add at most 30 scenarios to one test.")
        current_tick = app.state.clock.tick_number
        try:
            added = app.state.scenario_engine.add_actions(
                definition.get("scripted_events") or [], tick_shift=current_tick, scenario_id=name
            )
        except ScenarioValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        fresh = store.get(run["run_id"]) or run
        names = list(fresh.get("scenario_names") or []) + [name]
        fresh["scenario_names"] = names
        fresh["scenario"] = names[0] if len(names) == 1 else None
        plan = dict(fresh.get("plan") or {"scenarios": [], "events": []})
        plan["scenarios"] = list(plan.get("scenarios") or []) + [name]
        fresh["plan"] = plan
        fresh.setdefault("live_additions", []).append({
            "kind": "scenario", "name": name, "at_tick": current_tick + 1, "actions": added,
        })
        store.add(fresh)
        return fresh


@router.post("/runs/active/event")
def add_live_event(request: Request, body: LiveEventRequest) -> dict[str, Any]:
    """Add one raw event to the running test. It fires at the given step or the next step."""
    app = request.app
    with app.state.run_lock:
        store = app.state.run_store
        run = _active_run(store)
        if run is None:
            raise HTTPException(status_code=409, detail="No test is running. Start the timer first.")
        current_tick = app.state.clock.tick_number
        tick = max(body.tick or (current_tick + 1), current_tick + 1)
        event = {"tick": tick, "action": body.action, "params": dict(body.params)}
        try:
            app.state.scenario_engine.add_actions([event])
        except ScenarioValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        fresh = store.get(run["run_id"]) or run
        plan = dict(fresh.get("plan") or {"scenarios": [], "events": []})
        plan["events"] = list(plan.get("events") or []) + [event]
        fresh["plan"] = plan
        fresh["custom_events"] = len(plan["events"])
        fresh.setdefault("live_additions", []).append({
            "kind": "event", "tick": tick, "action": body.action, "params": dict(body.params),
        })
        store.add(fresh)
        return fresh


@router.post("/runs/{run_id}/finish")
def finish_run(request: Request, run_id: str) -> dict[str, Any]:
    store = request.app.state.run_store
    app = request.app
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
        return _finish_run(app, store, fresh or run, "manual_stop")


@router.get("/runs")
def list_runs(request: Request) -> dict[str, Any]:
    store = request.app.state.run_store
    runs = sorted(store.list(), key=lambda run: run["started_at_utc"])
    return {
        "active_run": _active_run(store),
        "runs": [run for run in reversed(runs) if run.get("status") != "running"],
    }


@router.get("/runs/active/progress")
def active_run_progress(request: Request) -> dict[str, Any]:
    app = request.app
    with app.state.run_lock:
        run = _active_run(app.state.run_store)
        if run is None:
            return {"active": None}
        started = datetime.fromisoformat(run["started_at_utc"])
        elapsed = max(0.0, (datetime.now(timezone.utc) - started).total_seconds())
        return {"active": {**run, **run_metrics(app, run), "elapsed_seconds": round(elapsed, 1)}}


@router.get("/runs/{run_id}")
def get_run(request: Request, run_id: str) -> dict[str, Any]:
    run = request.app.state.run_store.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Unknown run")
    return run


@router.delete("/runs/{run_id}")
def delete_run(request: Request, run_id: str) -> dict[str, Any]:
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


@router.post("/benchmark/auto-run")
def auto_run(request: Request, body: AutoRunRequest) -> dict[str, Any]:
    """Test an external decision app in one call: send facts, apply commands, step, time it."""
    app = request.app
    _check_rate(request, "relay_limiter")
    adapter = _make_adapter(body.decision_url)
    with app.state.run_lock:
        _check_rate(request, "run_limiter")
        store = app.state.run_store
        _require_idle(store)
        system_name = _system_name(body.system_name)
        scenario, names, scenario_id, plan_events = _prepare_world(
            app, body.scenario_name, body.scenario_names, body.events
        )
        run = _create_run(app, store, system_name, scenario, names, scenario_id, plan_events)
    errors, reason = relay_rounds(
        app,
        decision_url=body.decision_url,
        adapter=adapter,
        max_rounds=body.max_rounds,
        round_delay_ms=body.round_delay_ms,
        all_collected=(
            (lambda: all_bins_collected(app, run["start_event_index"]))
            if body.stop_when_all_collected else None
        ),
    )
    if errors:
        run["relay_errors"] = errors[:20]
    return _finish_run(app, store, run, reason)
