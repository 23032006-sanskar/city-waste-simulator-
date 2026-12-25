"""Deterministic command validation and execution without path selection or advice."""

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Dict, Iterable, List, Optional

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
    CANCEL_UNSTARTED_TASK = "CANCEL_UNSTARTED_TASK"


CONTRACT_TYPE_NAMES = {
    CommandType.DISPATCH: "DISPATCH_TRUCK",
    CommandType.ROUTE: "SET_ROUTE",
    CommandType.MOVE: "MOVE_ONE_STEP",
    CommandType.COLLECT: "COLLECT_BIN",
    CommandType.RETURN_TO_DEPOT: "RETURN_TO_DEPOT",
    CommandType.CANCEL_UNSTARTED_TASK: "CANCEL_UNSTARTED_TASK",
}


class CommandReasonCode(str, Enum):
    TRUCK_NOT_FOUND = "TRUCK_NOT_FOUND"
    TRUCK_UNAVAILABLE = "TRUCK_UNAVAILABLE"
    TRUCK_BROKEN = "TRUCK_BROKEN"
    TRUCK_NOT_AT_LOCATION = "TRUCK_NOT_AT_LOCATION"
    BIN_NOT_FOUND = "BIN_NOT_FOUND"
    INVALID_PATH = "INVALID_PATH"
    ROAD_BLOCKED = "ROAD_BLOCKED"
    ROAD_IMPASSABLE = "ROAD_IMPASSABLE"
    WRONG_WAY = "WRONG_WAY"
    CAPACITY_EXCEEDED = "CAPACITY_EXCEEDED"
    STALE_ROUTE_VERSION = "STALE_ROUTE_VERSION"
    BIN_INACCESSIBLE = "BIN_INACCESSIBLE"
    INCOMPATIBLE_VEHICLE = "INCOMPATIBLE_VEHICLE"
    DEPOT_CLOSED = "DEPOT_CLOSED"
    NO_ACTIVE_TASK = "NO_ACTIVE_TASK"
    TASK_ALREADY_STARTED = "TASK_ALREADY_STARTED"


@dataclass
class CommandResult:
    accepted: bool
    command_id: str
    command_type: CommandType
    detail: str
    reason_code: Optional[CommandReasonCode] = None
    path: Optional[List[str]] = None
    collected_weight_kg: Optional[float] = None
    executed: bool = False
    resulting_truck_state: Optional[dict] = None
    resulting_route_version: Optional[int] = None
    event_sequence: Optional[int] = None
    sim_time: Optional[str] = None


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
        depot_node_id: str = "N10",
        depot_open_check: Optional[Callable[[], bool]] = None,
    ) -> None:
        self._clock = clock
        self._city_graph = city_graph
        self._trucks: Dict[str, TruckPublic] = {truck.truck_id: truck for truck in trucks}
        self._bins: Dict[str, BinPublic] = {bin_.bin_id: bin_ for bin_ in bins}
        self._ground_truth_store = ground_truth_store
        self._event_store = event_store
        self._depot_node_id = depot_node_id
        self._depot_open_check = depot_open_check
        self._next_sequence = 1
        self._active_paths: Dict[str, _ActivePath] = {}
        self._route_versions: Dict[str, int] = {truck_id: 0 for truck_id in self._trucks}
        self._travel_history: Dict[str, List[str]] = {
            truck_id: [truck.current_node_id] for truck_id, truck in self._trucks.items()
        }

    # ------------------------------------------------------------------
    # Public read helpers (used by the v1 snapshot builder)
    # ------------------------------------------------------------------
    def route_version(self, truck_id: str) -> int:
        return self._route_versions.get(truck_id, 0)

    def remaining_route(self, truck_id: str) -> List[str]:
        active = self._active_paths.get(truck_id)
        if active is None or active.invalidated:
            return []
        return list(active.path[active.next_index - 1:])

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    def dispatch(
        self,
        truck_id: str,
        target_node_id: str,
        *,
        command_id: Optional[str] = None,
        expected_route_version: Optional[int] = None,
        contract: bool = False,
    ) -> CommandResult:
        command_id = command_id or self._new_command_id()
        try:
            truck = self._available_truck(truck_id)
            self._check_expected_version(truck_id, expected_route_version)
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
                truck=truck,
                contract=contract,
            )
        except _CommandRejected as rejection:
            return self._failed(command_id, CommandType.DISPATCH, truck_id, rejection, contract=contract)

    def invalidate_paths_for_road(self, road_id: str) -> None:
        road = self._city_graph.get_road(road_id)
        impassable = road.road_status in {RoadStatus.BLOCKED, RoadStatus.WATERLOGGED}
        for truck_id, active_path in list(self._active_paths.items()):
            if active_path.invalidated:
                continue
            for start_node, end_node in zip(
                active_path.path[active_path.next_index - 1:],
                active_path.path[active_path.next_index:]
            ):
                same_edge = {road.start_node, road.end_node} == {start_node, end_node}
                wrong_way = (
                    road.one_way
                    and start_node == road.end_node
                    and end_node == road.start_node
                )
                if (impassable and same_edge) or wrong_way:
                    if impassable and road.road_status == RoadStatus.WATERLOGGED:
                        reason = CommandReasonCode.ROAD_IMPASSABLE
                    elif impassable:
                        reason = CommandReasonCode.ROAD_BLOCKED
                    else:
                        reason = CommandReasonCode.WRONG_WAY
                    self._invalidate_active_path(
                        self._trucks[truck_id], active_path, road, start_node, end_node,
                        reason_code=reason,
                    )
                    break

    def invalidate_paths_for_truck_status(self, truck_id: str) -> None:
        """Clear an active path when a disturbance changes the truck to a non-moving status."""
        truck = self._trucks.get(truck_id)
        active_path = self._active_paths.get(truck_id)
        if truck is None or active_path is None or active_path.invalidated:
            return
        if truck.status in {TruckStatus.MOVING, TruckStatus.RETURNING}:
            return
        active_path.invalidated = True
        del self._active_paths[truck_id]
        self._bump_route_version(truck_id)
        self._event_store.emit(
            timestamp=self._timestamp(),
            event_type=EventType.COMMAND_INVALIDATED,
            entity_id=truck_id,
            raw_data={
                "command_id": active_path.command_id,
                "command_type": active_path.command_type.value,
                "truck_id": truck_id,
                "reason_code": CommandReasonCode.TRUCK_UNAVAILABLE.value,
                "truck_status": truck.status.value,
                "truck_current_node": truck.current_node_id,
                "remaining_path": list(active_path.path[active_path.next_index:]),
                "route_version": self.route_version(truck_id),
            },
        )

    def route(
        self,
        truck_id: str,
        path: List[str],
        *,
        command_id: Optional[str] = None,
        expected_route_version: Optional[int] = None,
        contract: bool = False,
    ) -> CommandResult:
        return self._commit_path(
            CommandType.ROUTE, truck_id, path,
            command_id=command_id,
            expected_route_version=expected_route_version,
            contract=contract,
        )

    def move(
        self,
        truck_id: str,
        *,
        command_id: Optional[str] = None,
        expected_route_version: Optional[int] = None,
        contract: bool = False,
    ) -> CommandResult:
        command_id = command_id or self._new_command_id()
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
            self._check_expected_version(truck_id, expected_route_version)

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
            if road.one_way and road.start_node != current_node:
                self._reject(
                    CommandReasonCode.WRONG_WAY,
                    "Committed path uses a one-way road in the wrong direction.",
                    {"road_id": road.road_id, "edge": [current_node, next_node]},
                )
            if road.road_status in {RoadStatus.BLOCKED, RoadStatus.WATERLOGGED}:
                reason = (
                    CommandReasonCode.ROAD_IMPASSABLE
                    if road.road_status == RoadStatus.WATERLOGGED
                    else CommandReasonCode.ROAD_BLOCKED
                )
                self._invalidate_active_path(
                    truck, active_path, road, current_node, next_node, reason_code=reason
                )
                return self._failed(
                    command_id,
                    CommandType.MOVE,
                    truck_id,
                    _CommandRejected(
                        reason,
                        "Committed path was invalidated by an impassable road.",
                        {"road_id": road.road_id, "edge": [current_node, next_node]},
                    ),
                    contract=contract,
                )

            truck.current_node_id = next_node
            self._travel_history[truck_id].append(next_node)
            active_path.next_index += 1
            path_complete = active_path.next_index == len(active_path.path)
            if path_complete:
                truck.status = TruckStatus.AVAILABLE
                del self._active_paths[truck_id]
                self._bump_route_version(truck_id)

            return self._accepted(
                command_id,
                CommandType.MOVE,
                "Truck moved one supplied path edge.",
                truck_id,
                {
                    "from_node": current_node,
                    "to_node": next_node,
                    "road_id": road.road_id,
                    "distance_km": road.distance_km,
                    "travel_time_min": road.current_travel_time_min,
                    "route_command_id": active_path.command_id,
                    "path_complete": path_complete,
                },
                truck=truck,
                contract=contract,
            )
        except _CommandRejected as rejection:
            return self._failed(command_id, CommandType.MOVE, truck_id, rejection, contract=contract)

    def collect(
        self,
        truck_id: str,
        bin_id: str,
        *,
        command_id: Optional[str] = None,
        expected_route_version: Optional[int] = None,
        contract: bool = False,
    ) -> CommandResult:
        command_id = command_id or self._new_command_id()
        try:
            truck = self._available_truck(truck_id)
            self._check_expected_version(truck_id, expected_route_version)
            bin_public = self._bins.get(bin_id)
            if bin_public is None:
                self._reject(CommandReasonCode.BIN_NOT_FOUND, f"Unknown bin: {bin_id}", {"bin_id": bin_id})
            if bin_public.access_status != "ACCESSIBLE":
                self._reject(
                    CommandReasonCode.BIN_INACCESSIBLE,
                    "Bin is not accessible for collection.",
                    {"bin_id": bin_id, "access_status": bin_public.access_status},
                )
            if (
                truck.allowed_waste_types is not None
                and bin_public.waste_type not in truck.allowed_waste_types
            ):
                self._reject(
                    CommandReasonCode.INCOMPATIBLE_VEHICLE,
                    "Truck cannot collect this waste type.",
                    {
                        "bin_id": bin_id,
                        "bin_waste_type": bin_public.waste_type,
                        "truck_allowed_waste_types": list(truck.allowed_waste_types),
                    },
                )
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
            event = self._event_store.emit(
                timestamp=self._timestamp(),
                event_type=EventType.COLLECT_COMPLETED,
                entity_id=bin_id,
                raw_data={
                    "command_id": command_id,
                    "command_type": CONTRACT_TYPE_NAMES[CommandType.COLLECT] if contract else CommandType.COLLECT.value,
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
                executed=True,
                resulting_truck_state=self._truck_state(truck),
                resulting_route_version=self.route_version(truck_id),
                event_sequence=event.sequence,
                sim_time=self._timestamp(),
            )
        except _CommandRejected as rejection:
            return self._failed(command_id, CommandType.COLLECT, truck_id, rejection, contract=contract)

    def return_to_depot(
        self,
        truck_id: str,
        path: Optional[List[str]] = None,
        *,
        command_id: Optional[str] = None,
        expected_route_version: Optional[int] = None,
        contract: bool = False,
    ) -> CommandResult:
        command_id = command_id or self._new_command_id()
        try:
            if self._depot_open_check is not None and not self._depot_open_check():
                self._reject(
                    CommandReasonCode.DEPOT_CLOSED,
                    "Depot is closed. Return-to-depot is not available.",
                    {"depot_node_id": self._depot_node_id},
                )
            if path is None:
                truck = self._trucks.get(truck_id)
                path = list(reversed(self._travel_history[truck_id])) if truck is not None else []
            return self._commit_path(
                CommandType.RETURN_TO_DEPOT, truck_id, path,
                require_depot=True,
                command_id=command_id,
                expected_route_version=expected_route_version,
                contract=contract,
            )
        except _CommandRejected as rejection:
            return self._failed(
                command_id, CommandType.RETURN_TO_DEPOT, truck_id, rejection, contract=contract
            )

    def cancel_unstarted_task(
        self,
        truck_id: str,
        *,
        command_id: Optional[str] = None,
        expected_route_version: Optional[int] = None,
        contract: bool = False,
    ) -> CommandResult:
        command_id = command_id or self._new_command_id()
        try:
            truck = self._truck(truck_id)
            self._check_expected_version(truck_id, expected_route_version)
            active_path = self._active_paths.get(truck_id)
            if active_path is None or active_path.invalidated:
                self._reject(
                    CommandReasonCode.NO_ACTIVE_TASK,
                    "Truck has no active unstarted task to cancel.",
                    {"truck_status": truck.status.value},
                )
            if active_path.next_index > 1 or truck.current_node_id != active_path.path[0]:
                self._reject(
                    CommandReasonCode.TASK_ALREADY_STARTED,
                    "Task has already started moving; completed work is never erased.",
                    {"truck_current_node": truck.current_node_id},
                )
            del self._active_paths[truck_id]
            truck.status = TruckStatus.AVAILABLE
            self._bump_route_version(truck_id)
            return self._accepted(
                command_id,
                CommandType.CANCEL_UNSTARTED_TASK,
                "Unstarted route task cancelled. The truck stays at its current node.",
                truck_id,
                {"cancelled_path": list(active_path.path)},
                truck=truck,
                contract=contract,
            )
        except _CommandRejected as rejection:
            return self._failed(
                command_id, CommandType.CANCEL_UNSTARTED_TASK, truck_id, rejection, contract=contract
            )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _invalidate_active_path(
        self,
        truck: TruckPublic,
        active_path: _ActivePath,
        road: Road,
        start_node: str,
        end_node: str,
        *,
        reason_code: CommandReasonCode = CommandReasonCode.ROAD_BLOCKED,
    ) -> None:
        active_path.invalidated = True
        truck.status = TruckStatus.BLOCKED_ON_ROUTE
        self._bump_route_version(truck.truck_id)
        self._event_store.emit(
            timestamp=self._timestamp(),
            event_type=EventType.COMMAND_INVALIDATED,
            entity_id=truck.truck_id,
            raw_data={
                "command_id": active_path.command_id,
                "command_type": active_path.command_type.value,
                "truck_id": truck.truck_id,
                "reason_code": reason_code.value,
                "blocked_edge": [start_node, end_node],
                "road_id": road.road_id,
                "truck_current_node": truck.current_node_id,
                "remaining_path": list(active_path.path[active_path.next_index:]),
                "route_version": self.route_version(truck.truck_id),
            },
        )

    def _commit_path(
        self,
        command_type: CommandType,
        truck_id: str,
        path: List[str],
        *,
        require_depot: bool = False,
        command_id: Optional[str] = None,
        expected_route_version: Optional[int] = None,
        contract: bool = False,
    ) -> CommandResult:
        command_id = command_id or self._new_command_id()
        try:
            truck = self._available_truck(truck_id)
            self._check_expected_version(truck_id, expected_route_version)
            self._validate_path(truck, path, require_depot=require_depot)
            self._bump_route_version(truck_id)
            if len(path) == 1:
                return self._accepted(
                    command_id,
                    command_type,
                    "Truck is already at the supplied path destination.",
                    truck_id,
                    {"path": list(path)},
                    path=list(path),
                    truck=truck,
                    contract=contract,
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
                truck=truck,
                contract=contract,
            )
        except _CommandRejected as rejection:
            return self._failed(command_id, command_type, truck_id, rejection, contract=contract)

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
        if require_depot and path[-1] != self._depot_node_id:
            self._reject(
                CommandReasonCode.INVALID_PATH,
                f"Return path must end at the configured depot node {self._depot_node_id}.",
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
            road, wrong_way = self._road_between(
                start_node, end_node, report_wrong_way=True
            )
            if road is None and wrong_way is not None:
                self._reject(
                    CommandReasonCode.WRONG_WAY,
                    "Supplied path uses a one-way road in the wrong direction.",
                    {"road_id": wrong_way.road_id, "edge": [start_node, end_node]},
                )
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
            if road.road_status == RoadStatus.WATERLOGGED:
                self._reject(
                    CommandReasonCode.ROAD_IMPASSABLE,
                    "Supplied path contains a flooded, impassable road.",
                    {"road_id": road.road_id, "blocked_edge": [start_node, end_node]},
                )

    def _check_expected_version(
        self, truck_id: str, expected_route_version: Optional[int]
    ) -> None:
        if expected_route_version is None:
            return
        current = self.route_version(truck_id)
        if expected_route_version != current:
            self._reject(
                CommandReasonCode.STALE_ROUTE_VERSION,
                "Command was built for an older or unknown route version.",
                {
                    "expected_route_version": expected_route_version,
                    "current_route_version": current,
                },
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

    def _road_between(
        self, start_node: str, end_node: str, *, report_wrong_way: bool = False
    ):
        wrong_way: Optional[Road] = None
        for road in self._city_graph.list_roads():
            if {road.start_node, road.end_node} != {start_node, end_node}:
                continue
            if road.one_way and road.start_node != start_node:
                wrong_way = wrong_way or road
                continue
            return (road, None) if report_wrong_way else road
        if report_wrong_way:
            return None, wrong_way
        return None

    def _truck_state(self, truck: TruckPublic) -> dict:
        return {
            "truck_id": truck.truck_id,
            "status": truck.status.value,
            "current_node_id": truck.current_node_id,
            "current_load_kg": truck.current_load_kg,
            "capacity_kg": truck.capacity_kg,
            "vehicle_type": truck.vehicle_type.value,
            "speed_kmph": truck.speed_kmph,
            "route_version": self.route_version(truck.truck_id),
            "remaining_route": self.remaining_route(truck.truck_id),
        }

    def _bump_route_version(self, truck_id: str) -> int:
        value = self._route_versions.get(truck_id, 0) + 1
        self._route_versions[truck_id] = value
        return value

    def _accepted(
        self,
        command_id: str,
        command_type: CommandType,
        detail: str,
        truck_id: str,
        facts: dict,
        *,
        path: Optional[List[str]] = None,
        truck: Optional[TruckPublic] = None,
        contract: bool = False,
    ) -> CommandResult:
        type_name = CONTRACT_TYPE_NAMES[command_type] if contract else command_type.value
        event = self._event_store.emit(
            timestamp=self._timestamp(),
            event_type=EventType.COMMAND_EXECUTED,
            entity_id=truck_id,
            raw_data={
                "command_id": command_id,
                "command_type": type_name,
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
            executed=True,
            resulting_truck_state=self._truck_state(truck) if truck is not None else None,
            resulting_route_version=self.route_version(truck_id),
            event_sequence=event.sequence,
            sim_time=self._timestamp(),
        )

    def _failed(
        self,
        command_id: str,
        command_type: CommandType,
        truck_id: str,
        rejection: _CommandRejected,
        *,
        contract: bool = False,
    ) -> CommandResult:
        type_name = CONTRACT_TYPE_NAMES[command_type] if contract else command_type.value
        event = self._event_store.emit(
            timestamp=self._timestamp(),
            event_type=EventType.COMMAND_FAILED,
            entity_id=truck_id,
            raw_data={
                "command_id": command_id,
                "command_type": type_name,
                "truck_id": truck_id,
                "reason_code": rejection.reason_code.value,
                **rejection.facts,
            },
        )
        truck = self._trucks.get(truck_id)
        return CommandResult(
            accepted=False,
            command_id=command_id,
            command_type=command_type,
            reason_code=rejection.reason_code,
            detail=rejection.detail,
            executed=False,
            resulting_truck_state=self._truck_state(truck) if truck is not None else None,
            resulting_route_version=self.route_version(truck_id) if truck is not None else None,
            event_sequence=event.sequence,
            sim_time=self._timestamp(),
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
