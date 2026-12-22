"""Scenario domain records; they describe disturbances but never decisions."""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Tuple


class ScenarioActionType(str, Enum):
    BLOCK_ROAD = "block_road"
    TRAFFIC_CHANGE = "traffic_change"
    ACCIDENT = "accident"
    TRUCK_BREAKDOWN = "truck_breakdown"
    WEATHER_CHANGE = "weather_change"
    BIN_WASTE_DUMP = "bin_waste_dump"


@dataclass(frozen=True)
class ScheduledScenarioAction:
    tick: int
    action: ScenarioActionType
    params: Dict[str, Any]


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    scripted_actions: Tuple[ScheduledScenarioAction, ...]
