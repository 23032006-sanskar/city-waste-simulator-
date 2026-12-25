"""Canonical public-world snapshot and incremental changes endpoints."""

from fastapi import APIRouter, Query, Request

from api.schemas.v1_schemas import PublicWorldSnapshot
from benchmark.public_snapshot import build_public_snapshot, build_world_changes, with_timezone_offset

router = APIRouter()


@router.post("/simulation/tick")
def post_v1_tick(request: Request) -> dict:
    """Mechanical single tick. Never decides anything; the caller chooses to tick."""
    app = request.app
    with app.state.run_lock:
        app.state.simulation_engine.tick()
        return {
            "tick": app.state.clock.tick_number,
            "sim_time": with_timezone_offset(app.state.clock.sim_datetime.isoformat()),
            "world_version": app.state.world_version.value,
        }


@router.get("/world/snapshot", response_model=PublicWorldSnapshot)
def get_world_snapshot(request: Request) -> dict:
    with request.app.state.run_lock:
        return build_public_snapshot(request.app)


@router.get("/world/changes")
def get_world_changes(
    request: Request,
    since_sequence: int = Query(default=0, ge=0),
) -> dict:
    with request.app.state.run_lock:
        return build_world_changes(request.app, since_sequence)

