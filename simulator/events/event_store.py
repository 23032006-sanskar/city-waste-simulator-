"""In-memory append-only raw event log."""

from typing import List, Optional

from events.event import Event, EventType


class EventStore:
    def __init__(self) -> None:
        self._events: List[Event] = []
        self._next_sequence = 1

    def emit(
        self,
        *,
        timestamp: str,
        event_type: EventType,
        entity_id: str,
        raw_data: dict,
    ) -> Event:
        event = Event(
            event_id=f"EVT-{self._next_sequence:06d}",
            timestamp=timestamp,
            event_type=event_type,
            entity_id=entity_id,
            raw_data=dict(raw_data),
        )
        self._events.append(event)
        self._next_sequence += 1
        return event

    def list_all(self) -> List[Event]:
        return list(self._events)

    def query(
        self,
        *,
        since: Optional[str] = None,
        event_type: Optional[EventType] = None,
    ) -> List[Event]:
        events = self._events
        if since is not None:
            events = [event for event in events if event.timestamp >= since]
        if event_type is not None:
            events = [event for event in events if event.event_type == event_type]
        return list(events)
