"""Separate read-only evaluation endpoint; it is not part of live control."""
from fastapi import APIRouter, Request
from evaluation.reporting import build_report

router = APIRouter()


@router.get("/evaluation/report")
def get_evaluation_report(request: Request) -> dict:
    with request.app.state.run_lock:
        return build_report(
            clock=request.app.state.clock,
            city_graph=request.app.state.city_graph,
            trucks=request.app.state.trucks,
            event_store=request.app.state.event_store,
            observation_store=request.app.state.observation_store,
            scenario_engine=request.app.state.scenario_engine,
        )
