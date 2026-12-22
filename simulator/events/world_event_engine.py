"""Explicit world-state disturbances that emit raw events without making decisions."""

from typing import Callable, Iterable, List, Optional

from domain.bin import BinPublic
from domain.city_graph import CityGraph
from domain.enums import RoadStatus, TrafficState
from domain.truck import TruckPublic, TruckStatus
from engines.clock import SimClock
from events.event import Event, EventType
from events.event_store import EventStore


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
    ) -> None:
        self._clock = clock
        self._city_graph = city_graph
        self._trucks = {truck.truck_id: truck for truck in trucks}
        self._bins = {bin_public.bin_id: bin_public for bin_public in bins}
        self._bin_waste_adder = bin_waste_adder
        self._event_store = event_store
        self._weather = "CLEAR"
        self._road_block_listeners: List[Callable[[str], None]] = []

    @property
    def weather(self) -> str:
        return self._weather

    def register_road_block_listener(self, listener: Callable[[str], None]) -> None:
        self._road_block_listeners.append(listener)

    def block_road(self, road_id: str, reason: str) -> Event:
        road = self._city_graph.get_road(road_id)
        road.road_status = RoadStatus.BLOCKED
        event = self._emit(
            EventType.ROAD_BLOCKED,
            road_id,
            {"road_id": road_id, "reason": reason},
        )
        for listener in list(self._road_block_listeners):
            listener(road_id)
        return event

    def change_traffic(
        self,
        road_id: str,
        traffic_state: TrafficState,
        current_travel_time_min: float,
    ) -> Event:
        road = self._city_graph.get_road(road_id)
        road.traffic_state = traffic_state
        road.current_travel_time_min = current_travel_time_min
        return self._emit(
            EventType.TRAFFIC_CHANGED,
            road_id,
            {
                "road_id": road_id,
                "traffic_state": traffic_state.value,
                "current_travel_time_min": current_travel_time_min,
            },
        )

    def record_accident(self, road_id: str, description: str) -> Event:
        self._city_graph.get_road(road_id)
        return self._emit(
            EventType.ACCIDENT,
            road_id,
            {"road_id": road_id, "description": description},
        )

    def break_truck(self, truck_id: str, reason: str) -> Event:
        truck = self._trucks[truck_id]
        truck.status = TruckStatus.BROKEN
        return self._emit(
            EventType.TRUCK_BREAKDOWN,
            truck_id,
            {"truck_id": truck_id, "reason": reason},
        )

    def dump_waste_on_bin(self, bin_id: str, added_kg: float, reason: str = "SCENARIO") -> Event:
        if bin_id not in self._bins:
            raise KeyError(f"unknown bin_id: {bin_id}")
        amount = float(added_kg)
        if not amount > 0:
            raise ValueError("added_kg must be greater than 0")
        if self._bin_waste_adder is not None:
            self._bin_waste_adder(bin_id, amount, self._bins[bin_id].capacity_kg)
        return self._emit(
            EventType.BIN_WASTE_DUMPED,
            bin_id,
            {"bin_id": bin_id, "added_kg": amount, "reason": reason},
        )

    def change_weather(self, weather: str) -> Event:
        self._weather = weather
        return self._emit(
            EventType.WEATHER_CHANGED,
            "CITY",
            {"weather": weather},
        )

    def _emit(self, event_type: EventType, entity_id: str, raw_data: dict) -> Event:
        return self._event_store.emit(
            timestamp=self._clock.sim_datetime.isoformat(),
            event_type=event_type,
            entity_id=entity_id,
            raw_data=raw_data,
        )
