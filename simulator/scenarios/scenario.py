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
    FLOOD_ROAD = "flood_road"
    SET_ROAD_ONE_WAY = "set_road_one_way"
    SENSOR_CONDITION = "sensor_condition"
    WORKER_OBSERVATION = "worker_observation"
    BIN_ACCESSIBILITY = "bin_accessibility"
    TRUCK_STATUS = "truck_status"
    DEPOT_STATUS = "depot_status"
    GENERATION_MULTIPLIER = "generation_multiplier"


@dataclass(frozen=True)
class ScheduledScenarioAction:
    tick: int
    action: ScenarioActionType
    params: Dict[str, Any]


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    scripted_actions: Tuple[ScheduledScenarioAction, ...]
