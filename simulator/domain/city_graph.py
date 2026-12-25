from dataclasses import dataclass, field
from typing import Dict, List, Optional

from domain.enums import LocationType, RoadType, RoadStatus, TrafficState


@dataclass
class Node:
    node_id: str
    name: str
    location_type: LocationType
    lat: float
    lng: float


@dataclass
class Road:
    road_id: str
    start_node: str
    end_node: str
    distance_km: float
    road_type: RoadType
    lane_count: int
    speed_limit_kmph: int
    normal_travel_time_min: float
    current_travel_time_min: float = field(init=False, default=0.0)
    traffic_state: TrafficState = TrafficState.LOW
    road_status: RoadStatus = RoadStatus.OPEN
    one_way: bool = False
    # List of geometry lines; each line is a list of [lng, lat] points.
    geometry: Optional[List[List[List[float]]]] = None
    distance_source: str = "configured"

    def __post_init__(self) -> None:
        self.current_travel_time_min = self.normal_travel_time_min


class CityGraph:
    def __init__(self) -> None:
        self.nodes: Dict[str, Node] = {}
        self.roads: Dict[str, Road] = {}

    def add_node(self, node: Node) -> None:
        if node.node_id in self.nodes:
            raise ValueError(f"Duplicate node_id: {node.node_id}")
        self.nodes[node.node_id] = node

    def add_road(self, road: Road) -> None:
        if road.road_id in self.roads:
            raise ValueError(f"Duplicate road_id: {road.road_id}")
        if road.start_node not in self.nodes:
            raise ValueError(
                f"Road {road.road_id} references unknown start_node {road.start_node}"
            )
        if road.end_node not in self.nodes:
            raise ValueError(
                f"Road {road.road_id} references unknown end_node {road.end_node}"
            )
        self.roads[road.road_id] = road

    def get_node(self, node_id: str) -> Node:
        return self.nodes[node_id]

    def get_road(self, road_id: str) -> Road:
        return self.roads[road_id]

    def list_nodes(self) -> List[Node]:
        return list(self.nodes.values())

    def list_roads(self) -> List[Road]:
        return list(self.roads.values())

    @staticmethod
    def _normalise_geometry(raw) -> Optional[List[List[List[float]]]]:
        if not isinstance(raw, list) or not raw:
            return None
        first = raw[0]
        if isinstance(first, list) and len(first) >= 2 and isinstance(first[0], (int, float)):
            return [raw]
        if isinstance(first, list) and first and isinstance(first[0], list):
            return raw
        return None

    @classmethod
    def from_config(cls, config: dict) -> "CityGraph":
        graph = cls()

        for n in config.get("nodes", []):
            graph.add_node(
                Node(
                    node_id=n["node_id"],
                    name=n["name"],
                    location_type=LocationType(n["location_type"]),
                    lat=n["lat"],
                    lng=n["lng"],
                )
            )

        for r in config.get("roads", []):
            graph.add_road(
                Road(
                    road_id=r["road_id"],
                    start_node=r["start_node"],
                    end_node=r["end_node"],
                    distance_km=r["distance_km"],
                    road_type=RoadType(r["road_type"]),
                    lane_count=r["lane_count"],
                    speed_limit_kmph=r["speed_limit_kmph"],
                    normal_travel_time_min=r["normal_travel_time_min"],
                    one_way=bool(r.get("one_way", False)),
                    geometry=cls._normalise_geometry(r.get("geometry")),
                    distance_source=str(r.get("distance_source") or "configured"),
                )
            )

        return graph
