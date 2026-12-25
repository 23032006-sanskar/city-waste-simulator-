"""Incremental public raw-event reads (sequence cursor)."""

from typing import List, Optional

from fastapi import APIRouter, Query, Request

from api.schemas.v1_schemas import SnapshotEvent
from benchmark.public_snapshot import with_timezone_offset

router = APIRouter()


@router.get("/events", response_model=List[SnapshotEvent])
def get_events(
    request: Request,
    since_sequence: int = Query(default=0, ge=0),
    event_type: Optional[str] = Query(default=None, alias="type"),
) -> list[dict]:
    with request.app.state.run_lock:
        items = request.app.state.event_store.list_since(since_sequence)
        if event_type is not None:
            items = [item for item in items if item.event_type.value == event_type]
    return [
        {
            "sequence": item.sequence,
            "event_id": item.event_id,
            "timestamp": with_timezone_offset(item.timestamp),
            "event_type": item.event_type.value,
            "entity_id": item.entity_id,
            "raw_data": item.raw_data,
        }
        for item in items
    ]
