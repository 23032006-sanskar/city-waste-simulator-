from typing import List

from pydantic import BaseModel

from domain.enums import (
    DayOfWeek,
    LocationType,
    RoadStatus,
    RoadType,
    Season,
    TrafficState,
)


class NodeResponse(BaseModel):
    node_id: str
    name: str
    location_type: LocationType
    lat: float
    lng: float


class RoadResponse(BaseModel):
    road_id: str
    start_node: str
    end_node: str
    distance_km: float
    road_type: RoadType
    lane_count: int
    speed_limit_kmph: int
    normal_travel_time_min: float
    current_travel_time_min: float
    traffic_state: TrafficState
    road_status: RoadStatus


class ClockResponse(BaseModel):
    sim_datetime: str
    day_of_week: DayOfWeek
    month: str
    season: Season
    tick_number: int


class CityStateResponse(BaseModel):
    nodes: List[NodeResponse]
    roads: List[RoadResponse]
    clock: ClockResponse
    weather: str


class HealthResponse(BaseModel):
    status: str
    service: str
    timestamp: str
