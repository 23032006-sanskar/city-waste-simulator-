"""Read-only raw event feed; it does not inspect ground truth or make decisions."""

from typing import List, Optional

from fastapi import APIRouter, Query, Request

from api.schemas.event_schemas import EventResponse
from events.event import EventType

router = APIRouter()


@router.get("/events", response_model=List[EventResponse])
def get_events(
    request: Request,
    since: Optional[str] = Query(default=None),
    event_type: Optional[EventType] = Query(default=None, alias="type"),
) -> List[EventResponse]:
    events = request.app.state.event_store.query(
        since=since,
        event_type=event_type,
    )
    return [
        EventResponse(
            event_id=event.event_id,
            timestamp=event.timestamp,
            event_type=event.event_type,
            entity_id=event.entity_id,
            raw_data=event.raw_data,
        )
        for event in events
    ]
