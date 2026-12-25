"""
Observation read endpoint.

ISOLATION GUARANTEE: this file contains no import of the ground_truth
package. It only reads request.app.state.observation_store (which holds
Observation objects -- the reported, not-necessarily-true readings) and
serializes them. Observations are meant to cross the API by design (see
observations/__init__.py) -- the isolation that matters here is that no
ground-truth field ever enters an Observation object in the first place,
which is enforced in engines/sensor_engine.py and observations/observation.py,
not in this router.

Supports the two filters required by the Phase 4 API contract:
  ?bin_id=<id>  -- exact match
  ?since=<iso timestamp>  -- inclusive lower bound

Neither filter ranks, prioritizes, or judges observations -- see
observations/observation_store.py's docstring for why.
"""

from typing import List, Optional

from fastapi import APIRouter, Query, Request

from api.schemas.observation_schemas import ObservationResponse

router = APIRouter()


@router.get("/observations", response_model=List[ObservationResponse])
def get_observations(
    request: Request,
    bin_id: Optional[str] = Query(default=None),
    since: Optional[str] = Query(default=None),
) -> List[ObservationResponse]:
    store = request.app.state.observation_store
    with request.app.state.run_lock:
        observations = store.query(bin_id=bin_id, since=since)

    return [
        ObservationResponse(
            observation_id=o.observation_id,
            timestamp=o.timestamp,
            bin_id=o.bin_id,
            sensor_reading_pct=o.sensor_reading_pct,
        )
        for o in observations
    ]
