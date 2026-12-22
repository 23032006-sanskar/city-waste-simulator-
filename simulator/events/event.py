"""Append-only raw event record exposed to external consumers."""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict


class EventType(str, Enum):
    ROAD_BLOCKED = "ROAD_BLOCKED"
    TRAFFIC_CHANGED = "TRAFFIC_CHANGED"
    ACCIDENT = "ACCIDENT"
    TRUCK_BREAKDOWN = "TRUCK_BREAKDOWN"
    WEATHER_CHANGED = "WEATHER_CHANGED"
    COMMAND_EXECUTED = "COMMAND_EXECUTED"
    COMMAND_FAILED = "COMMAND_FAILED"
    COMMAND_INVALIDATED = "COMMAND_INVALIDATED"
    COLLECT_COMPLETED = "COLLECT_COMPLETED"
    BIN_WASTE_DUMPED = "BIN_WASTE_DUMPED"


@dataclass(frozen=True)
class Event:
    event_id: str
    timestamp: str
    event_type: EventType
    entity_id: str
    raw_data: Dict[str, Any]
