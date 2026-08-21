"""Public raw-event response schema; intentionally contains no decision fields."""

from typing import Any, Dict

from pydantic import BaseModel

from events.event import EventType


class EventResponse(BaseModel):
    event_id: str
    timestamp: str
    event_type: EventType
    entity_id: str
    raw_data: Dict[str, Any]
