"""Deterministic command validation and execution without path selection or advice."""

from dataclasses import dataclass
from enum import Enum
from typing import Dict, Iterable, List, Optional

from domain.bin import BinPublic
from domain.city_graph import CityGraph, Road
from domain.enums import RoadStatus
from domain.truck import TruckPublic, TruckStatus
from engines.clock import SimClock
from events.event import EventType
from events.event_store import EventStore
from ground_truth.ground_truth_store import GroundTruthStore


class CommandType(str, Enum):
    DISPATCH = "DISPATCH"
    ROUTE = "ROUTE"
    MOVE = "MOVE"
    COLLECT = "COLLECT"
    RETURN_TO_DEPOT = "RETURN_TO_DEPOT"


class CommandReasonCode(str, Enum):
    TRUCK_NOT_FOUND = "TRUCK_NOT_FOUND"
    TRUCK_UNAVAILABLE = "TRUCK_UNAVAILABLE"
    TRUCK_BROKEN = "TRUCK_BROKEN"
    TRUCK_NOT_AT_LOCATION = "TRUCK_NOT_AT_LOCATION"
    BIN_NOT_FOUND = "BIN_NOT_FOUND"
    INVALID_PATH = "INVALID_PATH"
    ROAD_BLOCKED = "ROAD_BLOCKED"
    CAPACITY_EXCEEDED = "CAPACITY_EXCEEDED"


@dataclass
class CommandResult:
    accepted: bool
    command_id: str
    command_type: CommandType
    detail: str
    reason_code: Optional[CommandReasonCode] = None
    path: Optional[List[str]] = None
    collected_weight_kg: Optional[float] = None


@dataclass
class _ActivePath:
    command_id: str
    command_type: CommandType
    path: List[str]
    next_index: int = 1
    invalidated: bool = False


class _CommandRejected(Exception):
    def __init__(self, reason_code: CommandReasonCode, detail: str, facts: dict) -> None:
        self.reason_code = reason_code
        self.detail = detail
        self.facts = facts


class CommandEngine:
    def __init__(
        self,
        *,
        clock: SimClock,
        city_graph: CityGraph,
        trucks: Iterable[TruckPublic],
        bins: Iterable[BinPublic],
        ground_truth_store: GroundTruthStore,
        event_store: EventStore,
    ) -> None:
        self._clock = clock
        self._city_graph = city_graph
        self._trucks: Dict[str, TruckPublic] = {truck.truck_id: truck for truck in trucks}
        self._bins: Dict[str, BinPublic] = {bin_.bin_id: bin_ for bin_ in bins}
        self._ground_truth_store = ground_truth_store
        self._event_store = event_store
        self._next_sequence = 1
        self._active_paths: Dict[str, _ActivePath] = {}
        self._travel_history: Dict[str, List[str]] = {
            truck_id: [truck.current_node_id] for truck_id, truck in self._trucks.items()
        }

    def dispatch(self, truck_id: str, target_node_id: str) -> CommandResult:
        command_id = self._new_command_id()
        try:
            truck = self._available_truck(truck_id)
            if target_node_id not in self._city_graph.nodes:
                self._reject(
                    CommandReasonCode.INVALID_PATH,
                    f"Unknown target node: {target_node_id}",
                    {"target_node_id": target_node_id},
                )
            return self._accepted(
                command_id,
                CommandType.DISPATCH,
                "Dispatch accepted; movement requires a separately supplied route.",
                truck_id,
                {"target_node_id": target_node_id, "truck_current_node": truck.current_node_id},
            )
        except _CommandRejected as rejection:
            return self._failed(command_id, CommandType.DISPATCH, truck_id, rejection)

    def invalidate_paths_for_road(self, road_id: str) -> None:
        road = self._city_graph.get_road(road_id)
        for truck_id, active_path in list(self._active_paths.items()):
            if active_path.invalidated:
                continue
            for start_node, end_node in zip(
                active_path.path[active_path.next_index - 1:],
                active_path.path[active_path.next_index:]
            ):
                if {road.start_node, road.end_node} == {start_node, end_node}:
                    self._invalidate_active_path(
                        self._trucks[truck_id], active_path, road, start_node, end_node
                    )
                    break

    def route(self, truck_id: str, path: List[str]) -> CommandResult:
        return self._commit_path(CommandType.ROUTE, truck_id, path)

    def move(self, truck_id: str) -> CommandResult:
        command_id = self._new_command_id()
        try:
            truck = self._truck(truck_id)
            self._ensure_truck_can_move(truck)
            active_path = self._active_paths.get(truck_id)
            if active_path is None or active_path.invalidated:
                self._reject(
                    CommandReasonCode.INVALID_PATH,
                    "Truck has no executable committed path.",
                    {"truck_current_node": truck.current_node_id},
                )

            current_node = active_path.path[active_path.next_index - 1]
            if truck.current_node_id != current_node:
                self._reject(
                    CommandReasonCode.TRUCK_NOT_AT_LOCATION,
                    "Truck is not at the current node of its committed path.",
                    {
                        "truck_current_node": truck.current_node_id,
                        "expected_node": current_node,
                    },
                )
            next_node = active_path.path[active_path.next_index]
            road = self._road_between(current_node, next_node)
            if road is None:
                self._reject(
                    CommandReasonCode.INVALID_PATH,
                    "Committed path contains an edge that does not exist.",
                    {"edge": [current_node, next_node]},
                )
            if road.road_status == RoadStatus.BLOCKED:
                self._invalidate_active_path(
                    truck, active_path, road, current_node, next_node
                )
                return CommandResult(
                    accepted=False,
                    command_id=command_id,
                    command_type=CommandType.MOVE,
                    reason_code=CommandReasonCode.ROAD_BLOCKED,
                    detail="Committed path was invalidated by a blocked road.",
                )

            truck.current_node_id = next_node
            self._travel_history[truck_id].append(next_node)
            active_path.next_index += 1
            path_complete = active_path.next_index == len(active_path.path)
            if path_complete:
                truck.status = TruckStatus.AVAILABLE
                del self._active_paths[truck_id]

            return self._accepted(
                command_id,
                CommandType.MOVE,
                "Truck moved one supplied path edge.",
                truck_id,
                {
                    "from_node": current_node,
                    "to_node": next_node,
                    "route_command_id": active_path.command_id,
                    "path_complete": path_complete,
                },
            )
        except _CommandRejected as rejection:
            return self._failed(command_id, CommandType.MOVE, truck_id, rejection)

    def collect(self, truck_id: str, bin_id: str) -> CommandResult:
        command_id = self._new_command_id()
        try:
            truck = self._available_truck(truck_id)
            bin_public = self._bins.get(bin_id)
            if bin_public is None:
                self._reject(CommandReasonCode.BIN_NOT_FOUND, f"Unknown bin: {bin_id}", {"bin_id": bin_id})
            if truck.current_node_id != bin_public.node_id:
                self._reject(
                    CommandReasonCode.TRUCK_NOT_AT_LOCATION,
                    "Truck is not physically located at the bin.",
                    {
                        "truck_current_node": truck.current_node_id,
                        "bin_node_id": bin_public.node_id,
                        "bin_id": bin_id,
                    },
                )

            ground_truth = self._ground_truth_store.get_bin_ground_truth(bin_id)
            collected_weight_kg = ground_truth.actual_fill_kg
            remaining_capacity = truck.capacity_kg - truck.current_load_kg
            if collected_weight_kg > remaining_capacity:
                self._reject(
                    CommandReasonCode.CAPACITY_EXCEEDED,
                    "Truck does not have enough remaining physical capacity.",
                    {
                        "bin_id": bin_id,
                        "truck_remaining_capacity_kg": remaining_capacity,
                        "required_capacity_kg": collected_weight_kg,
                    },
                )

            self._ground_truth_store.collect_bin(bin_id, self._timestamp())
            truck.current_load_kg += collected_weight_kg
            self._event_store.emit(
                timestamp=self._timestamp(),
                event_type=EventType.COLLECT_COMPLETED,
                entity_id=bin_id,
                raw_data={
                    "command_id": command_id,
                    "command_type": CommandType.COLLECT.value,
                    "truck_id": truck_id,
                    "bin_id": bin_id,
                    "collected_weight_kg": collected_weight_kg,
                },
            )
            return CommandResult(
                accepted=True,
                command_id=command_id,
                command_type=CommandType.COLLECT,
                detail="Collection completed.",
                collected_weight_kg=collected_weight_kg,
            )
        except _CommandRejected as rejection:
            return self._failed(command_id, CommandType.COLLECT, truck_id, rejection)

    def return_to_depot(
        self, truck_id: str, path: Optional[List[str]] = None
    ) -> CommandResult:
        if path is None:
            truck = self._trucks.get(truck_id)
            path = list(reversed(self._travel_history[truck_id])) if truck is not None else []
        return self._commit_path(CommandType.RETURN_TO_DEPOT, truck_id, path, require_depot=True)

    def _invalidate_active_path(
        self,
        truck: TruckPublic,
        active_path: _ActivePath,
        road: Road,
        start_node: str,
        end_node: str,
    ) -> None:
        active_path.invalidated = True
        truck.status = TruckStatus.BLOCKED_ON_ROUTE
        self._event_store.emit(
            timestamp=self._timestamp(),
            event_type=EventType.COMMAND_INVALIDATED,
            entity_id=truck.truck_id,
            raw_data={
                "command_id": active_path.command_id,
                "command_type": active_path.command_type.value,
                "truck_id": truck.truck_id,
                "reason_code": CommandReasonCode.ROAD_BLOCKED.value,
                "blocked_edge": [start_node, end_node],
                "road_id": road.road_id,
                "truck_current_node": truck.current_node_id,
                "remaining_path": list(active_path.path[active_path.next_index:]),
            },
        )

    def _commit_path(
        self,
        command_type: CommandType,
        truck_id: str,
        path: List[str],
        *,
        require_depot: bool = False,
    ) -> CommandResult:
        command_id = self._new_command_id()
        try:
            truck = self._available_truck(truck_id)
            self._validate_path(truck, path, require_depot=require_depot)
            if len(path) == 1:
                return self._accepted(
                    command_id,
                    command_type,
                    "Truck is already at the supplied path destination.",
                    truck_id,
                    {"path": list(path)},
                    path=list(path),
                )
            truck.status = TruckStatus.RETURNING if require_depot else TruckStatus.MOVING
            self._active_paths[truck_id] = _ActivePath(
                command_id=command_id,
                command_type=command_type,
                path=list(path),
            )
            return self._accepted(
                command_id,
                command_type,
                "Supplied path committed without modification.",
                truck_id,
                {"path": list(path)},
                path=list(path),
            )
        except _CommandRejected as rejection:
            return self._failed(command_id, command_type, truck_id, rejection)

    def _validate_path(
        self, truck: TruckPublic, path: List[str], *, require_depot: bool
    ) -> None:
        if len(path) == 0:
            self._reject(CommandReasonCode.INVALID_PATH, "Path must contain at least one node.", {})
        if path[0] != truck.current_node_id:
            self._reject(
                CommandReasonCode.TRUCK_NOT_AT_LOCATION,
                "Supplied path must begin at the truck's current node.",
                {"truck_current_node": truck.current_node_id, "path_start_node": path[0]},
            )
        if require_depot and path[-1] != "N10":
            self._reject(
                CommandReasonCode.INVALID_PATH,
                "Return path must end at the configured depot node N10.",
                {"path_end_node": path[-1]},
            )
        for node_id in path:
            if node_id not in self._city_graph.nodes:
                self._reject(
                    CommandReasonCode.INVALID_PATH,
                    f"Path references unknown node: {node_id}",
                    {"node_id": node_id},
                )
        for start_node, end_node in zip(path, path[1:]):
            road = self._road_between(start_node, end_node)
            if road is None:
                self._reject(
                    CommandReasonCode.INVALID_PATH,
                    "Supplied path contains an edge that does not exist.",
                    {"edge": [start_node, end_node]},
                )
            if road.road_status == RoadStatus.BLOCKED:
                self._reject(
                    CommandReasonCode.ROAD_BLOCKED,
                    "Supplied path contains a blocked road.",
                    {"road_id": road.road_id, "blocked_edge": [start_node, end_node]},
                )

    def _available_truck(self, truck_id: str) -> TruckPublic:
        truck = self._truck(truck_id)
        if truck.status == TruckStatus.BROKEN:
            self._reject(CommandReasonCode.TRUCK_BROKEN, "Truck is broken.", {"truck_status": truck.status.value})
        if truck.status != TruckStatus.AVAILABLE:
            self._reject(
                CommandReasonCode.TRUCK_UNAVAILABLE,
                "Truck is not available for a new command.",
                {"truck_status": truck.status.value},
            )
        return truck

    def _ensure_truck_can_move(self, truck: TruckPublic) -> None:
        if truck.status == TruckStatus.BROKEN:
            self._reject(CommandReasonCode.TRUCK_BROKEN, "Truck is broken.", {"truck_status": truck.status.value})
        if truck.status == TruckStatus.BLOCKED_ON_ROUTE:
            self._reject(
                CommandReasonCode.TRUCK_UNAVAILABLE,
                "Truck is blocked on its invalidated path.",
                {"truck_status": truck.status.value},
            )
        if truck.status not in {TruckStatus.MOVING, TruckStatus.RETURNING}:
            self._reject(
                CommandReasonCode.TRUCK_UNAVAILABLE,
                "Truck has no active movement command.",
                {"truck_status": truck.status.value},
            )

    def _truck(self, truck_id: str) -> TruckPublic:
        truck = self._trucks.get(truck_id)
        if truck is None:
            self._reject(CommandReasonCode.TRUCK_NOT_FOUND, f"Unknown truck: {truck_id}", {"truck_id": truck_id})
        return truck

    def _road_between(self, start_node: str, end_node: str) -> Optional[Road]:
        for road in self._city_graph.list_roads():
            if {road.start_node, road.end_node} == {start_node, end_node}:
                return road
        return None

    def _accepted(
        self,
        command_id: str,
        command_type: CommandType,
        detail: str,
        truck_id: str,
        facts: dict,
        *,
        path: Optional[List[str]] = None,
    ) -> CommandResult:
        self._event_store.emit(
            timestamp=self._timestamp(),
            event_type=EventType.COMMAND_EXECUTED,
            entity_id=truck_id,
            raw_data={
                "command_id": command_id,
                "command_type": command_type.value,
                "truck_id": truck_id,
                **facts,
            },
        )
        return CommandResult(
            accepted=True,
            command_id=command_id,
            command_type=command_type,
            detail=detail,
            path=path,
        )

    def _failed(
        self,
        command_id: str,
        command_type: CommandType,
        truck_id: str,
        rejection: _CommandRejected,
    ) -> CommandResult:
        self._event_store.emit(
            timestamp=self._timestamp(),
            event_type=EventType.COMMAND_FAILED,
            entity_id=truck_id,
            raw_data={
                "command_id": command_id,
                "command_type": command_type.value,
                "truck_id": truck_id,
                "reason_code": rejection.reason_code.value,
                **rejection.facts,
            },
        )
        return CommandResult(
            accepted=False,
            command_id=command_id,
            command_type=command_type,
            reason_code=rejection.reason_code,
            detail=rejection.detail,
        )

    @staticmethod
    def _reject(reason_code: CommandReasonCode, detail: str, facts: dict) -> None:
        raise _CommandRejected(reason_code, detail, facts)

    def _new_command_id(self) -> str:
        command_id = f"CMD-{self._next_sequence:06d}"
        self._next_sequence += 1
        return command_id

    def _timestamp(self) -> str:
        return self._clock.sim_datetime.isoformat()
