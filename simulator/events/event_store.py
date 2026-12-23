"""In-memory append-only raw event log with monotonic sequence numbers."""

from typing import List, Optional

from events.event import Event, EventType


class EventStore:
    def __init__(self, world_version=None) -> None:
        self._events: List[Event] = []
        self._next_sequence = 1
        self._world_version = world_version

    def emit(
        self,
        *,
        timestamp: str,
        event_type: EventType,
        entity_id: str,
        raw_data: dict,
    ) -> Event:
        sequence = self._next_sequence
        event = Event(
            event_id=f"EVT-{sequence:06d}",
            timestamp=timestamp,
            event_type=event_type,
            entity_id=entity_id,
            raw_data=dict(raw_data),
            sequence=sequence,
        )
        self._events.append(event)
        self._next_sequence += 1
        if self._world_version is not None:
            self._world_version.bump()
        return event

    def list_all(self) -> List[Event]:
        return list(self._events)

    def list_since(self, sequence: int) -> List[Event]:
        """Events with a sequence number greater than the given cursor."""
        return [event for event in self._events if event.sequence > sequence]

    @property
    def last_sequence(self) -> int:
        return self._next_sequence - 1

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
