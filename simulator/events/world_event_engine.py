"""Explicit world-state disturbances that emit raw events without making decisions."""

import math
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from domain.bin import BinPublic
from domain.city_graph import CityGraph
from domain.enums import LocationType, RoadStatus, TrafficState
from domain.truck import TruckPublic, TruckStatus
from engines.clock import SimClock
from events.event import Event, EventType
from events.event_store import EventStore
from observations.observation import Observation

_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_ -]{0,39}$")


def _text(value: Any, field: str, max_len: int = 120, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    cleaned = value.strip()
    if (not cleaned and not allow_empty) or len(cleaned) > max_len:
        raise ValueError(f"{field} must be 1 to {max_len} characters")
    if any(ord(ch) < 32 for ch in cleaned):
        raise ValueError(f"{field} contains control characters")
    return cleaned


def _finite(value: Any, field: str, minimum: float, maximum: float, *, inclusive_min: bool = True) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field} must be a number") from error
    if not math.isfinite(number):
        raise ValueError(f"{field} must be a finite number")
    if (number < minimum if inclusive_min else number <= minimum) or number > maximum:
        bound = ">=" if inclusive_min else ">"
        raise ValueError(f"{field} must be {bound} {minimum} and <= {maximum}")
    return number


class WorldEventEngine:
    def __init__(
        self,
        *,
        clock: SimClock,
        city_graph: CityGraph,
        trucks: Iterable[TruckPublic],
        event_store: EventStore,
        bins: Iterable[BinPublic] = (),
        bin_waste_adder: Optional[Callable[[str, float, float], None]] = None,
        ground_truth_store=None,
        observation_store=None,
        world_version=None,
    ) -> None:
        self._clock = clock
        self._city_graph = city_graph
        self._trucks = {truck.truck_id: truck for truck in trucks}
        self._bins = {bin_public.bin_id: bin_public for bin_public in bins}
        self._bin_waste_adder = bin_waste_adder
        self._event_store = event_store
        self._ground_truth_store = ground_truth_store
        self._observation_store = observation_store
        self._world_version = world_version
        self._weather = "CLEAR"
        self._depot_open = True
        self._generation_rules: List[Tuple[Optional[str], float]] = []
        self._road_block_listeners: List[Callable[[str], None]] = []
        self._truck_status_listeners: List[Callable[[str], None]] = []

    @property
    def weather(self) -> str:
        return self._weather

    @property
    def depot_open(self) -> bool:
        return self._depot_open

    def register_road_block_listener(self, listener: Callable[[str], None]) -> None:
        self._road_block_listeners.append(listener)

    def _notify_road_changed(self, road_id: str) -> None:
        for listener in list(self._road_block_listeners):
            listener(road_id)

    def register_truck_status_listener(self, listener: Callable[[str], None]) -> None:
        self._truck_status_listeners.append(listener)

    def _notify_truck_status_changed(self, truck_id: str) -> None:
        for listener in list(self._truck_status_listeners):
            listener(truck_id)

    def block_road(self, road_id: str, reason: str) -> Event:
        road = self._city_graph.get_road(road_id)
        reason = _text(reason, "reason")
        road.road_status = RoadStatus.BLOCKED
        event = self._emit(
            EventType.ROAD_BLOCKED,
            road_id,
            {"road_id": road_id, "reason": reason},
        )
        self._notify_road_changed(road_id)
        return event

    def flood_road(self, road_id: str, reason: str = "FLOODING") -> Event:
        road = self._city_graph.get_road(road_id)
        reason = _text(reason, "reason")
        road.road_status = RoadStatus.WATERLOGGED
        event = self._emit(
            EventType.ROAD_FLOODED,
            road_id,
            {"road_id": road_id, "reason": reason, "road_status": RoadStatus.WATERLOGGED.value},
        )
        self._notify_road_changed(road_id)
        return event

    def set_road_one_way(self, road_id: str, one_way: bool = True, reason: str = "SCENARIO") -> Event:
        road = self._city_graph.get_road(road_id)
        reason = _text(reason, "reason")
        road.one_way = bool(one_way)
        event = self._emit(
            EventType.ROAD_DIRECTION_CHANGED,
            road_id,
            {"road_id": road_id, "one_way": road.one_way, "reason": reason},
        )
        self._notify_road_changed(road_id)
        return event

    def change_traffic(
        self,
        road_id: str,
        traffic_state: TrafficState,
        current_travel_time_min: float,
    ) -> Event:
        road = self._city_graph.get_road(road_id)
        travel_time = _finite(current_travel_time_min, "current_travel_time_min", 0.0, 1440.0)
        road.traffic_state = traffic_state
        road.current_travel_time_min = travel_time
        return self._emit(
            EventType.TRAFFIC_CHANGED,
            road_id,
            {
                "road_id": road_id,
                "traffic_state": traffic_state.value,
                "current_travel_time_min": travel_time,
            },
        )

    def record_accident(self, road_id: str, description: str) -> Event:
        self._city_graph.get_road(road_id)
        description = _text(description, "description", 300)
        return self._emit(
            EventType.ACCIDENT,
            road_id,
            {"road_id": road_id, "description": description},
        )

    def break_truck(self, truck_id: str, reason: str) -> Event:
        truck = self._trucks[truck_id]
        reason = _text(reason, "reason")
        truck.status = TruckStatus.BROKEN
        event = self._emit(
            EventType.TRUCK_BREAKDOWN,
            truck_id,
            {"truck_id": truck_id, "reason": reason},
        )
        self._notify_truck_status_changed(truck_id)
        return event

    def set_truck_status(self, truck_id: str, status: str, reason: str = "SCENARIO") -> Event:
        if truck_id not in self._trucks:
            raise KeyError(f"unknown truck_id: {truck_id}")
        new_status = TruckStatus(status)
        reason = _text(reason, "reason")
        truck = self._trucks[truck_id]
        truck.status = new_status
        event = self._emit(
            EventType.TRUCK_STATUS_CHANGED,
            truck_id,
            {"truck_id": truck_id, "status": new_status.value, "reason": reason},
        )
        self._notify_truck_status_changed(truck_id)
        return event

    def dump_waste_on_bin(self, bin_id: str, added_kg: float, reason: str = "SCENARIO") -> Event:
        if bin_id not in self._bins:
            raise KeyError(f"unknown bin_id: {bin_id}")
        amount = _finite(added_kg, "added_kg", 0.0, 100000.0, inclusive_min=False)
        reason = _text(reason, "reason")
        if self._bin_waste_adder is not None:
            self._bin_waste_adder(bin_id, amount, self._bins[bin_id].capacity_kg)
        return self._emit(
            EventType.BIN_WASTE_DUMPED,
            bin_id,
            {"bin_id": bin_id, "added_kg": amount, "reason": reason},
        )

    def change_weather(self, weather: str) -> Event:
        weather = _text(weather, "weather", 40)
        if not _TOKEN_RE.match(weather):
            raise ValueError("weather contains unsupported characters")
        self._weather = weather
        return self._emit(
            EventType.WEATHER_CHANGED,
            "CITY",
            {"weather": weather},
        )

    def set_sensor_condition(self, bin_id: str, condition: str) -> Optional[Event]:
        """Change hidden sensor condition silently. No public event shows the truth."""
        if bin_id not in self._bins:
            raise KeyError(f"unknown bin_id: {bin_id}")
        if self._ground_truth_store is None:
            raise RuntimeError("ground truth store is not attached")
        from ground_truth.bin_ground_truth import SensorCondition

        ground_truth = self._ground_truth_store.get_bin_ground_truth(bin_id)
        ground_truth.actual_sensor_condition = SensorCondition(condition)
        if self._world_version is not None:
            self._world_version.bump()
        return None

    def record_worker_observation(
        self, bin_id: str, reported_fill_pct: float, note: str = ""
    ) -> Event:
        """A manual worker reading is a public observation with source WORKER."""
        if bin_id not in self._bins:
            raise KeyError(f"unknown bin_id: {bin_id}")
        reading = _finite(reported_fill_pct, "reported_fill_pct", 0.0, 100.0)
        note = _text(note, "note", 500, allow_empty=True)
        if self._observation_store is None:
            raise RuntimeError("observation store is not attached")
        timestamp = self._clock.sim_datetime.isoformat()
        observation_id = f"OBS-WORKER-{bin_id}-{self._clock.tick_number}-{self._observation_store.last_sequence + 1}"
        observation = Observation(
            observation_id=observation_id,
            timestamp=timestamp,
            bin_id=bin_id,
            sensor_reading_pct=reading,
            source="WORKER",
        )
        self._observation_store.add(observation)
        return self._emit(
            EventType.WORKER_OBSERVATION_RECORDED,
            bin_id,
            {
                "bin_id": bin_id,
                "observation_id": observation_id,
                "reported_fill_pct": reading,
                "note": note,
            },
        )

    def set_bin_accessibility(
        self, bin_id: str, access_status: str, reason: str = "SCENARIO"
    ) -> Event:
        if bin_id not in self._bins:
            raise KeyError(f"unknown bin_id: {bin_id}")
        if access_status not in {"ACCESSIBLE", "INACCESSIBLE", "REMOVED"}:
            raise ValueError("access_status must be ACCESSIBLE, INACCESSIBLE or REMOVED")
        reason = _text(reason, "reason")
        self._bins[bin_id].access_status = access_status
        return self._emit(
            EventType.BIN_ACCESS_CHANGED,
            bin_id,
            {"bin_id": bin_id, "access_status": access_status, "reason": reason},
        )

    def set_depot_status(self, status: str, reason: str = "SCENARIO") -> Event:
        if status not in {"OPEN", "CLOSED"}:
            raise ValueError("status must be OPEN or CLOSED")
        reason = _text(reason, "reason")
        self._depot_open = status == "OPEN"
        return self._emit(
            EventType.DEPOT_STATUS_CHANGED,
            "DEPOT",
            {"status": status, "reason": reason},
        )

    def set_generation_multiplier(
        self, multiplier: float, location_type: Optional[str] = None, reason: str = "SCENARIO"
    ) -> Event:
        value = _finite(multiplier, "multiplier", 0.0, 50.0, inclusive_min=False)
        reason = _text(reason, "reason")
        if location_type is not None and location_type not in {item.value for item in LocationType}:
            raise ValueError("location_type is invalid")
        self._generation_rules.append((location_type, value))
        return self._emit(
            EventType.GENERATION_CHANGED,
            location_type or "CITY",
            {
                "multiplier": value,
                "location_type": location_type,
                "reason": reason,
            },
        )

    def get_generation_multiplier(self, location_type: Optional[str]) -> float:
        result = 1.0
        for rule_location, multiplier in self._generation_rules:
            if rule_location is None or rule_location == location_type:
                result *= multiplier
        return result

    def _emit(self, event_type: EventType, entity_id: str, raw_data: Dict[str, Any]) -> Event:
        return self._event_store.emit(
            timestamp=self._clock.sim_datetime.isoformat(),
            event_type=event_type,
            entity_id=entity_id,
            raw_data=raw_data,
        )
