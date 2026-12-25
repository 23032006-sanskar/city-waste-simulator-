"""
Simulation control endpoints.

ISOLATION GUARANTEE: this file contains no import of the ground_truth
package. It only calls request.app.state.simulation_engine.tick() (which
internally touches ground truth, but that engine is simulator-internal,
not part of the API layer) and reads request.app.state.clock's existing
public properties to build the response. No hidden ground-truth field is
ever read or returned here.

DETERMINISM: each call advances exactly one simulation tick. Nothing here
is driven by real-world elapsed time, background timers, or random
scheduling -- the same sequence of calls always produces the same
resulting simulation state (see tests/test_phase3.py,
test_deterministic_tick_sequence).

This endpoint makes NO decisions: it does not decide whether a tick
should happen (the caller decides that, by choosing to call it), does not
decide what should happen to any bin, and does not decide when
collection, dispatch, or any other action should occur.
"""

from fastapi import APIRouter, HTTPException, Request

from api.schemas.simulation_schemas import SimulationTickResponse

router = APIRouter()


@router.post("/simulation/tick", response_model=SimulationTickResponse)
def post_simulation_tick(request: Request) -> SimulationTickResponse:
    app = request.app
    with app.state.run_lock:
        app.state.simulation_engine.tick()
        clock = app.state.clock
        return SimulationTickResponse(
            tick_number=clock.tick_number,
            sim_datetime=clock.sim_datetime.isoformat(),
        )


@router.post("/simulation/reset")
def post_simulation_reset(request: Request) -> dict[str, str]:
    """Reset the world to a clean start (same as a fresh server). Blocked while a test is running."""
    app = request.app
    with app.state.run_lock:
        store = getattr(app.state, "run_store", None)
        if store is not None and any(run.get("status") == "running" for run in store.list()):
            raise HTTPException(status_code=409, detail="A test is running. Stop the timer first.")
        app.state.reset_world()
        return {"status": "reset"}
