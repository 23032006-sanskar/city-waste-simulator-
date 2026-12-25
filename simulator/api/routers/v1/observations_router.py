"""Incremental public observation reads (sequence cursor)."""

from typing import List, Optional

from fastapi import APIRouter, Query, Request

from api.schemas.v1_schemas import SnapshotObservation
from benchmark.public_snapshot import with_timezone_offset

router = APIRouter()


@router.get("/observations", response_model=List[SnapshotObservation])
def get_observations(
    request: Request,
    since_sequence: int = Query(default=0, ge=0),
    bin_id: Optional[str] = Query(default=None),
    source: Optional[str] = Query(default=None),
) -> list[dict]:
    with request.app.state.run_lock:
        items = request.app.state.observation_store.list_since(since_sequence)
        if bin_id is not None:
            items = [item for item in items if item.bin_id == bin_id]
        if source is not None:
            items = [item for item in items if item.source == source]
    return [
        {
            "sequence": item.sequence,
            "observation_id": item.observation_id,
            "timestamp": with_timezone_offset(item.timestamp),
            "bin_id": item.bin_id,
            "sensor_reading_pct": item.sensor_reading_pct,
            "source": item.source,
        }
        for item in items
    ]
