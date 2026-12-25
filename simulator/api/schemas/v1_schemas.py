"""Versioned integration contract schemas (contract version 1.0).

These Pydantic models are the single source of truth for the JSON Schema
files under ``contracts/``. Run ``scripts/export_contract_schemas.py`` after
a change.
"""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

CONTRACT_VERSION = "1.0"

ALLOWED_COMMAND_TYPES = [
    "DISPATCH_TRUCK",
    "SET_ROUTE",
    "MOVE_ONE_STEP",
    "COLLECT_BIN",
    "RETURN_TO_DEPOT",
    "CANCEL_UNSTARTED_TASK",
]


class RouteSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stop_ids: List[str] = Field(default_factory=list, max_length=200)
    road_node_path: List[str] = Field(min_length=1, max_length=500)


class ContractCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: str = Field(min_length=1, max_length=80)
    type: Literal[
        "DISPATCH_TRUCK",
        "SET_ROUTE",
        "MOVE_ONE_STEP",
        "COLLECT_BIN",
        "RETURN_TO_DEPOT",
        "CANCEL_UNSTARTED_TASK",
    ]
    run_id: str = Field(min_length=1, max_length=80)
    decision_id: str = Field(min_length=1, max_length=80)
    truck_id: Optional[str] = Field(default=None, max_length=80)
    bin_id: Optional[str] = Field(default=None, max_length=80)
    target_node_id: Optional[str] = Field(default=None, max_length=80)
    route: Optional[RouteSpec] = None
    expected_route_version: int = Field(ge=0)
    issued_at_sim_time: str = Field(min_length=1, max_length=64)
    idempotency_key: str = Field(min_length=1, max_length=120)
    reason_code: Optional[str] = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def _required_fields_for_type(self) -> "ContractCommand":
        if self.type in {
            "DISPATCH_TRUCK", "SET_ROUTE", "MOVE_ONE_STEP",
            "COLLECT_BIN", "RETURN_TO_DEPOT", "CANCEL_UNSTARTED_TASK",
        } and not self.truck_id:
            raise ValueError(f"{self.type} requires truck_id")
        if self.type == "DISPATCH_TRUCK" and not self.target_node_id:
            raise ValueError("DISPATCH_TRUCK requires target_node_id")
        if self.type == "SET_ROUTE" and self.route is None:
            raise ValueError("SET_ROUTE requires route.road_node_path")
        if self.type == "RETURN_TO_DEPOT" and self.route is not None and not self.route.road_node_path:
            raise ValueError("RETURN_TO_DEPOT route.road_node_path must not be empty")
        if self.type == "COLLECT_BIN" and not self.bin_id:
            raise ValueError("COLLECT_BIN requires bin_id")
        return self


class DecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contract_version: str = Field(min_length=1, max_length=20)
    run_id: str = Field(min_length=1, max_length=80)
    scenario_id: Optional[str] = Field(default=None, max_length=200)
    based_on_tick: int = Field(ge=0)
    based_on_world_version: int = Field(ge=0)
    decision_id: str = Field(min_length=1, max_length=80)
    done: bool = False
    commands: List[ContractCommand] = Field(default_factory=list, max_length=500)
    explanation: Optional[Dict[str, Any]] = None
    telemetry: Optional[Dict[str, Any]] = None


class LocationModel(BaseModel):
    node_id: str
    lat: float
    lng: float


class SnapshotCityNode(BaseModel):
    node_id: str
    name: str
    location_type: str
    lat: float
    lng: float


class SnapshotCityRoad(BaseModel):
    road_id: str
    start_node: str
    end_node: str
    distance_km: float
    road_type: str
    lane_count: int
    speed_limit_kmph: int
    normal_travel_time_min: float
    current_travel_time_min: float
    traffic_state: str
    road_status: str
    one_way: bool
    geometry: Optional[List[List[List[float]]]] = None
    distance_source: str = "configured"


class SnapshotCity(BaseModel):
    nodes: List[SnapshotCityNode]
    roads: List[SnapshotCityRoad]
    weather: str


class SnapshotBin(BaseModel):
    bin_id: str
    location: LocationModel
    capacity_kg: float
    location_type: str
    iot_available: bool
    sensor_id: Optional[str] = None
    last_observation_time: Optional[str] = None
    waste_type: str
    access_status: str


class SnapshotTruck(BaseModel):
    truck_id: str
    capacity_kg: float
    current_load_kg: float
    current_location: LocationModel
    vehicle_type: str
    status: str
    speed_kmph: float
    route_version: int
    remaining_route: List[str]


class SnapshotObservation(BaseModel):
    sequence: int
    observation_id: str
    timestamp: str
    bin_id: str
    sensor_reading_pct: float
    source: str


class SnapshotEvent(BaseModel):
    sequence: int
    event_id: str
    timestamp: str
    event_type: str
    entity_id: str
    raw_data: Dict[str, Any]


class SnapshotDepot(BaseModel):
    node_id: str
    name: str
    lat: float
    lng: float
    status: str


class SnapshotConstraints(BaseModel):
    tick_length_minutes: int
    timezone_offset: str
    allowed_command_types: List[str]
    cursor_field: str
    horizon: str


class PublicWorldSnapshot(BaseModel):
    contract_version: str
    run_id: str
    scenario_id: Optional[str] = None
    tick: int
    sim_time: str
    world_version: int
    simulator_version: str
    city: SnapshotCity
    bins: List[SnapshotBin]
    trucks: List[SnapshotTruck]
    depots: List[SnapshotDepot]
    observations: List[SnapshotObservation]
    events: List[SnapshotEvent]
    constraints: SnapshotConstraints


class CommandResultRecord(BaseModel):
    command_id: str
    type: str
    accepted: bool
    executed: bool
    reason_code: Optional[str] = None
    detail: str
    resulting_truck_state: Optional[Dict[str, Any]] = None
    resulting_route_version: Optional[int] = None
    event_sequence: Optional[int] = None
    sim_time: str
    idempotent_replay: bool = False


class DecisionOutcomeSummary(BaseModel):
    received: int
    accepted: int
    rejected: int
    executed: int
    replayed: int


class DecisionResultEnvelope(BaseModel):
    contract_version: str
    run_id: str
    scenario_id: Optional[str] = None
    decision_id: str
    tick: int
    sim_time: str
    world_version: int
    results: List[CommandResultRecord]
    summary: DecisionOutcomeSummary


class ScenarioEventDocument(BaseModel):
    tick: int = Field(ge=1, le=1_000_000)
    action: Literal[
        "block_road",
        "traffic_change",
        "accident",
        "truck_breakdown",
        "weather_change",
        "bin_waste_dump",
        "flood_road",
        "set_road_one_way",
        "sensor_condition",
        "worker_observation",
        "bin_accessibility",
        "truck_status",
        "depot_status",
        "generation_multiplier",
    ]
    params: Dict[str, Any]


class ScenarioDocument(BaseModel):
    scenario: Dict[str, str]
    scripted_events: List[ScenarioEventDocument] = Field(max_length=1000)
