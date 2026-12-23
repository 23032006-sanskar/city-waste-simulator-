"""City profile model, dataset parsing (GeoJSON/CSV/JSON/YAML), validation and activation data."""

import csv
import hashlib
import io
import json
import math
import random
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from domain.enums import LocationType
from domain.truck import TruckStatus, VehicleType

PROFILE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
KNOWN_WASTE_TYPES = {"MIXED", "ORGANIC", "RECYCLABLE", "GENERAL", "HAZARDOUS", "CONSTRUCTION"}
_DEFAULT_RATE_BY_TYPE = {
    "RESIDENTIAL": 0.05,
    "MARKET": 0.13,
    "COMMERCIAL": 0.10,
    "HOSPITAL": 0.08,
    "SCHOOL": 0.03,
    "PUBLIC_AREA": 0.02,
    "INTERSECTION": 0.03,
    "DEPOT": 0.0,
}


class ProfileError(ValueError):
    def __init__(self, message: str, report: Optional[dict] = None) -> None:
        super().__init__(message)
        self.report = report or {}


@dataclass
class ValidationIssue:
    code: str
    entity: str
    message: str

    def to_dict(self) -> dict:
        return {"code": self.code, "entity": self.entity, "message": self.message}


@dataclass
class CityProfile:
    profile_id: str = ""
    name: str = ""
    version: str = "1.0.0"
    crs: str = "EPSG:4326"
    snap_threshold_km: float = 0.25
    tick_length_minutes: int = 5
    nodes: List[dict] = field(default_factory=list)
    roads: List[dict] = field(default_factory=list)
    bins: List[dict] = field(default_factory=list)
    trucks: List[dict] = field(default_factory=list)
    depots: List[dict] = field(default_factory=list)
    ground_truth_bins: List[dict] = field(default_factory=list)
    ground_truth_source: str = "provided"
    scenarios: List[dict] = field(default_factory=list)
    source_format: str = "json"


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _boolean(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "yes", "1"}:
            return True
        if lowered in {"false", "no", "0", ""}:
            return False
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    return None


def _as_features(raw: Any) -> Optional[list]:
    if isinstance(raw, dict) and raw.get("type") == "FeatureCollection":
        features = raw.get("features")
        return features if isinstance(features, list) else []
    if isinstance(raw, dict) and raw.get("type") == "Feature":
        return [raw]
    return None


def parse_nodes(raw: Any) -> List[dict]:
    features = _as_features(raw)
    if features is not None:
        nodes = []
        for index, feature in enumerate(features):
            props = feature.get("properties") or {}
            geom = feature.get("geometry") or {}
            coords = geom.get("coordinates") or []
            lat = coords[1] if isinstance(coords, list) and len(coords) >= 2 else props.get("lat")
            lng = coords[0] if isinstance(coords, list) and len(coords) >= 2 else props.get("lng")
            nodes.append({
                "node_id": str(props.get("node_id") or feature.get("id") or f"NODE{index + 1}"),
                "name": str(props.get("name") or props.get("node_id") or f"Node {index + 1}"),
                "location_type": props.get("location_type"),
                "lat": _number(lat),
                "lng": _number(lng),
            })
        return nodes
    if isinstance(raw, list):
        nodes = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            nodes.append({
                "node_id": str(item.get("node_id")) if item.get("node_id") is not None else "",
                "name": str(item.get("name") or item.get("node_id") or ""),
                "location_type": item.get("location_type"),
                "lat": _number(item.get("lat")),
                "lng": _number(item.get("lng")),
            })
        return nodes
    return []


def parse_roads(raw: Any) -> List[dict]:
    features = _as_features(raw)
    if features is not None:
        roads = []
        for index, feature in enumerate(features):
            props = dict(feature.get("properties") or {})
            geom = feature.get("geometry") or {}
            coords = geom.get("coordinates") if isinstance(geom.get("coordinates"), list) else None
            if geom.get("type") == "MultiLineString" and coords:
                coords = coords[0]
            roads.append({
                "road_id": str(props.get("road_id") or feature.get("id") or f"ROAD{index + 1}"),
                "start_node": props.get("start_node"),
                "end_node": props.get("end_node"),
                "distance_km": _number(props.get("distance_km")),
                "road_type": props.get("road_type") or "LOCAL",
                "lane_count": props.get("lane_count", 2),
                "speed_limit_kmph": props.get("speed_limit_kmph", 30),
                "normal_travel_time_min": props.get("normal_travel_time_min"),
                "one_way": bool(_boolean(props.get("one_way")) or False),
                "geometry": coords if isinstance(coords, list) else None,
            })
        return roads
    if isinstance(raw, list):
        roads = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            roads.append({
                "road_id": str(item.get("road_id")) if item.get("road_id") is not None else "",
                "start_node": item.get("start_node"),
                "end_node": item.get("end_node"),
                "distance_km": _number(item.get("distance_km")),
                "road_type": item.get("road_type") or "LOCAL",
                "lane_count": item.get("lane_count", 2),
                "speed_limit_kmph": item.get("speed_limit_kmph", 30),
                "normal_travel_time_min": _number(item.get("normal_travel_time_min")),
                "one_way": bool(_boolean(item.get("one_way")) or False),
                "geometry": item.get("geometry") if isinstance(item.get("geometry"), list) else None,
            })
        return roads
    return []


def parse_depots(raw: Any) -> List[dict]:
    features = _as_features(raw)
    if features is not None:
        depots = []
        for index, feature in enumerate(features):
            props = feature.get("properties") or {}
            geom = feature.get("geometry") or {}
            coords = geom.get("coordinates") or []
            depots.append({
                "node_id": str(props.get("node_id") or feature.get("id") or f"DEPOT{index + 1}"),
                "name": str(props.get("name") or "Depot"),
                "lat": _number(coords[1] if len(coords) >= 2 else props.get("lat")),
                "lng": _number(coords[0] if len(coords) >= 2 else props.get("lng")),
            })
        return depots
    if isinstance(raw, list):
        depots = []
        for index, item in enumerate(raw):
            if isinstance(item, str):
                depots.append({"node_id": item})
            elif isinstance(item, dict):
                depots.append({
                    "node_id": str(item.get("node_id") or ""),
                    "name": str(item.get("name") or "Depot"),
                    "lat": _number(item.get("lat")),
                    "lng": _number(item.get("lng")),
                })
        return depots
    return []


def _parse_csv_rows(text: str) -> List[dict]:
    reader = csv.DictReader(io.StringIO(text))
    return [{key.strip(): (value.strip() if isinstance(value, str) else value) for key, value in row.items()} for row in reader]


def parse_bins(raw: Any) -> List[dict]:
    if isinstance(raw, str):
        raw = _parse_csv_rows(raw)
    if not isinstance(raw, list):
        return []
    bins = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        iot = _boolean(item.get("iot_available"))
        sensor_id = item.get("sensor_id") or None
        if isinstance(sensor_id, str) and not sensor_id.strip():
            sensor_id = None
        bins.append({
            "bin_id": str(item.get("bin_id")) if item.get("bin_id") is not None else "",
            "node_id": (str(item.get("node_id")) if item.get("node_id") else None),
            "capacity_kg": _number(item.get("capacity_kg")),
            "location_type": item.get("location_type"),
            "iot_available": iot,
            "sensor_id": sensor_id,
            "last_observation_time": item.get("last_observation_time") or None,
            "waste_type": (str(item.get("waste_type")) if item.get("waste_type") else "MIXED"),
            "access_status": str(item.get("access_status") or "ACCESSIBLE"),
            "lat": _number(item.get("lat")),
            "lng": _number(item.get("lng")),
        })
    return bins


def parse_trucks(raw: Any) -> List[dict]:
    if isinstance(raw, str):
        raw = _parse_csv_rows(raw)
    if not isinstance(raw, list):
        return []
    trucks = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        allowed = item.get("allowed_waste_types")
        if isinstance(allowed, str):
            allowed = [part.strip() for part in re.split(r"[|;]", allowed) if part.strip()]
        elif isinstance(allowed, list):
            allowed = [str(part).strip() for part in allowed if str(part).strip()]
        else:
            allowed = None
        trucks.append({
            "truck_id": str(item.get("truck_id")) if item.get("truck_id") is not None else "",
            "capacity_kg": _number(item.get("capacity_kg")),
            "current_load_kg": _number(item.get("current_load_kg", 0)),
            "current_node_id": (str(item.get("current_node_id")) if item.get("current_node_id") else None),
            "vehicle_type": item.get("vehicle_type"),
            "status": item.get("status") or "AVAILABLE",
            "speed_kmph": _number(item.get("speed_kmph")),
            "allowed_waste_types": allowed,
            "lat": _number(item.get("lat")),
            "lng": _number(item.get("lng")),
        })
    return trucks


def parse_ground_truth(raw: Any) -> List[dict]:
    if isinstance(raw, dict):
        raw = raw.get("bins") or []
    if not isinstance(raw, list):
        return []
    entries = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        entries.append({
            "bin_id": str(item.get("bin_id")) if item.get("bin_id") is not None else "",
            "actual_fill_pct": _number(item.get("actual_fill_pct")),
            "actual_fill_kg": _number(item.get("actual_fill_kg")),
            "actual_fill_rate_pct_per_min": _number(item.get("actual_fill_rate_pct_per_min")),
            "actual_sensor_condition": item.get("actual_sensor_condition") or "NORMAL",
            "actual_last_collected_time": item.get("actual_last_collected_time") or "2026-08-16T18:30:00",
        })
    return entries


def parse_bundle(data: dict, source_format: str = "json") -> CityProfile:
    """Turn a JSON bundle (profile + lists or GeoJSON) into a CityProfile."""
    meta = data.get("profile") or data.get("city") or {}
    if not isinstance(meta, dict):
        meta = {}
    profile_id = str(meta.get("id") or meta.get("profile_id") or data.get("profile_id") or "")
    ground_truth_source = str(
        data.get("ground_truth_source")
        or meta.get("ground_truth_source")
        or ("provided" if data.get("ground_truth") else "synthetic_seed")
    )
    profile = CityProfile(
        profile_id=profile_id,
        name=str(meta.get("name") or profile_id),
        version=str(meta.get("version") or "1.0.0"),
        crs=str(meta.get("crs") or "EPSG:4326"),
        snap_threshold_km=_number(meta.get("snap_threshold_km")) or 0.25,
        tick_length_minutes=int(_number(meta.get("tick_length_minutes")) or 5),
        nodes=parse_nodes(data.get("nodes") or []),
        roads=parse_roads(data.get("roads") or []),
        bins=parse_bins(data.get("bins") or []),
        trucks=parse_trucks(data.get("trucks") or []),
        depots=parse_depots(data.get("depots") or []),
        ground_truth_bins=parse_ground_truth(data.get("ground_truth")),
        ground_truth_source=ground_truth_source,
        scenarios=list(data.get("scenarios") or []),
        source_format=source_format,
    )
    return profile


def profile_from_dir(path: Path) -> CityProfile:
    path = Path(path)
    meta_file = path / "profile.yaml"
    if not meta_file.is_file():
        raise ProfileError(f"Profile {path.name} has no profile.yaml")
    meta_doc = yaml.safe_load(meta_file.read_text(encoding="utf-8")) or {}
    meta = meta_doc.get("profile") if isinstance(meta_doc, dict) else {}
    data: Dict[str, Any] = {"profile": dict(meta or {})}
    if not data["profile"].get("id"):
        data["profile"]["id"] = path.name
    try:
        nodes_file = path / "nodes.geojson"
        if nodes_file.is_file():
            data["nodes"] = json.loads(nodes_file.read_text(encoding="utf-8"))
        roads_file = path / "roads.geojson"
        if roads_file.is_file():
            data["roads"] = json.loads(roads_file.read_text(encoding="utf-8"))
        bins_file = path / "bins.csv"
        if bins_file.is_file():
            data["bins"] = bins_file.read_text(encoding="utf-8")
        trucks_file = path / "trucks.csv"
        if trucks_file.is_file():
            data["trucks"] = trucks_file.read_text(encoding="utf-8")
        depots_file = path / "depots.geojson"
        if depots_file.is_file():
            data["depots"] = json.loads(depots_file.read_text(encoding="utf-8"))
        elif isinstance(meta_doc, dict) and meta_doc.get("depots"):
            data["depots"] = meta_doc["depots"]
        if isinstance(meta, dict) and meta.get("ground_truth_source"):
            data["ground_truth_source"] = meta["ground_truth_source"]
        gt_file = path / "ground_truth.json"
        if gt_file.is_file():
            data["ground_truth"] = json.loads(gt_file.read_text(encoding="utf-8"))
        bundle_file = path / "bundle.json"
        if bundle_file.is_file():
            bundle = json.loads(bundle_file.read_text(encoding="utf-8"))
            if isinstance(bundle, dict):
                for key, value in bundle.items():
                    data.setdefault(key, value)
        if isinstance(meta_doc, dict) and meta_doc.get("scenarios"):
            data["scenarios"] = meta_doc["scenarios"]
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise ProfileError(f"Cannot read profile {path.name}: {error}") from error
    return parse_bundle(data, source_format="directory")


def _node_index(profile: CityProfile) -> Dict[str, dict]:
    return {node["node_id"]: node for node in profile.nodes if node.get("node_id")}


def _nearest_node(nodes: List[dict], lat: float, lng: float) -> Optional[tuple]:
    best = None
    for node in nodes:
        if node.get("lat") is None or node.get("lng") is None:
            continue
        distance = haversine_km(lat, lng, node["lat"], node["lng"])
        if best is None or distance < best[0]:
            best = (distance, node["node_id"])
    return best


def validate_profile(profile: CityProfile) -> dict:
    errors: List[ValidationIssue] = []
    warnings: List[ValidationIssue] = []
    add_error = lambda code, entity, msg: errors.append(ValidationIssue(code, str(entity), msg))
    add_warning = lambda code, entity, msg: warnings.append(ValidationIssue(code, str(entity), msg))

    if not profile.profile_id or not PROFILE_NAME_RE.match(profile.profile_id):
        add_error("INVALID_PROFILE_ID", profile.profile_id, "profile id must use lowercase letters, digits, '_' or '-' (max 40).")
    if profile.crs.upper() != "EPSG:4326":
        add_error("UNSUPPORTED_CRS", profile.crs, "Only EPSG:4326 (WGS84) is supported.")
    if profile.tick_length_minutes <= 0:
        add_error("INVALID_TICK_LENGTH", "profile", "tick_length_minutes must be positive.")
    if profile.snap_threshold_km <= 0:
        add_error("INVALID_SNAP_THRESHOLD", "profile", "snap_threshold_km must be positive.")

    location_types = {item.value for item in LocationType}
    if not profile.nodes:
        add_error("MISSING_NODES", "nodes", "At least one node is required.")
    node_ids = set()
    for node in profile.nodes:
        node_id = node.get("node_id") or "(missing)"
        if not node.get("node_id"):
            add_error("MISSING_NODE_ID", node_id, "Every node needs a node_id.")
        if node_id in node_ids:
            add_error("DUPLICATE_NODE_ID", node_id, f"Duplicate node_id {node_id}.")
        node_ids.add(node_id)
        lat, lng = node.get("lat"), node.get("lng")
        if lat is None or lng is None or not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
            add_error("INVALID_COORDINATES", node_id, f"Node {node_id} has invalid latitude/longitude.")
        if node.get("location_type") not in location_types:
            add_error("INVALID_LOCATION_TYPE", node_id, f"Node {node_id} has unknown location_type {node.get('location_type')!r}.")

    if not profile.roads:
        add_warning("NO_ROADS", "roads", "The profile has no roads.")
    road_ids = set()
    for road in profile.roads:
        road_id = road.get("road_id") or "(missing)"
        if not road.get("road_id"):
            add_error("MISSING_ROAD_ID", road_id, "Every road needs a road_id.")
        if road_id in road_ids:
            add_error("DUPLICATE_ROAD_ID", road_id, f"Duplicate road_id {road_id}.")
        road_ids.add(road_id)
        for end in ("start_node", "end_node"):
            if road.get(end) not in node_ids:
                add_error("UNKNOWN_ROAD_NODE", road_id, f"Road {road_id} {end} {road.get(end)!r} is not a node.")
        distance_value = _number(road.get("distance_km"))
        if distance_value is not None and distance_value <= 0:
            add_error("INVALID_ROAD_VALUES", road_id, f"Road {road_id} distance_km must be positive.")
        if road.get("road_type") not in {"ARTERIAL", "COLLECTOR", "LOCAL"}:
            add_error("INVALID_ROAD_TYPE", road_id, f"Road {road_id} has unknown road_type {road.get('road_type')!r}.")
        lane_count = _number(road.get("lane_count"))
        if lane_count is None or lane_count < 1 or lane_count != int(lane_count):
            add_error("INVALID_ROAD_VALUES", road_id, f"Road {road_id} lane_count must be an integer >= 1.")
        speed = _number(road.get("speed_limit_kmph"))
        if speed is None or speed <= 0:
            add_error("INVALID_ROAD_VALUES", road_id, f"Road {road_id} speed_limit_kmph must be positive.")
        travel = _number(road.get("normal_travel_time_min"))
        if travel is not None and travel < 0:
            add_error("INVALID_ROAD_VALUES", road_id, f"Road {road_id} normal_travel_time_min must be non-negative.")
        geometry = road.get("geometry")
        start_node = _node_index(profile).get(road.get("start_node"))
        end_node = _node_index(profile).get(road.get("end_node"))
        if isinstance(geometry, list) and geometry and start_node and end_node:
            try:
                first, last = geometry[0], geometry[-1]
                start_gap = haversine_km(first[1], first[0], start_node["lat"], start_node["lng"])
                end_gap = haversine_km(last[1], last[0], end_node["lat"], end_node["lng"])
                if start_gap > profile.snap_threshold_km or end_gap > profile.snap_threshold_km:
                    add_error("GEOMETRY_TOPOLOGY_MISMATCH", road_id, f"Road {road_id} geometry endpoints do not match its nodes.")
            except (TypeError, IndexError, KeyError):
                add_warning("GEOMETRY_UNREADABLE", road_id, f"Road {road_id} geometry could not be checked.")
        if road.get("distance_km") is None and start_node and end_node and start_node.get("lat") is not None and end_node.get("lat") is not None:
            add_warning("DISTANCE_DERIVED", road_id, f"Road {road_id} distance_km is missing; it is derived from node coordinates.")

    depot_node_ids = {depot.get("node_id") for depot in profile.depots}
    actual_depot_nodes = {
        node["node_id"] for node in profile.nodes if node.get("location_type") == "DEPOT"
    }
    if not depot_node_ids and not actual_depot_nodes:
        add_error("MISSING_DEPOT", "depots", "At least one depot node is required.")
    for depot_id in depot_node_ids:
        if depot_id not in node_ids:
            add_error("UNKNOWN_DEPOT", depot_id, f"Depot references unknown node {depot_id!r}.")
        elif depot_id not in actual_depot_nodes:
            add_error("DEPOT_NOT_DEPOT_NODE", depot_id, f"Depot node {depot_id} must have location_type DEPOT.")

    nodes = profile.nodes
    bin_ids = set()
    for bin_ in profile.bins:
        bin_id = bin_.get("bin_id") or "(missing)"
        if not bin_.get("bin_id"):
            add_error("MISSING_BIN_ID", bin_id, "Every bin needs a bin_id.")
        if bin_id in bin_ids:
            add_error("DUPLICATE_BIN_ID", bin_id, f"Duplicate bin_id {bin_id}.")
        bin_ids.add(bin_id)
        capacity = _number(bin_.get("capacity_kg"))
        if capacity is None or capacity <= 0:
            add_error("INVALID_CAPACITY", bin_id, f"Bin {bin_id} capacity_kg must be positive.")
        if bin_.get("location_type") not in location_types:
            add_error("INVALID_LOCATION_TYPE", bin_id, f"Bin {bin_id} has unknown location_type {bin_.get('location_type')!r}.")
        if bin_.get("node_id") is None or bin_.get("node_id") == "":
            if bin_.get("lat") is not None and bin_.get("lng") is not None:
                nearest = _nearest_node(nodes, bin_["lat"], bin_["lng"])
                if nearest is None or nearest[0] > profile.snap_threshold_km:
                    distance_text = "no nodes" if nearest is None else f"{nearest[0]:.3f} km"
                    add_error("BIN_SNAP_OUT_OF_RANGE", bin_id, f"Bin {bin_id} is farther than {profile.snap_threshold_km} km from the nearest node ({distance_text}).")
                else:
                    add_warning("BIN_SNAPPED", bin_id, f"Bin {bin_id} has no node_id; it will be attached to the nearest node {nearest[1]} ({nearest[0]:.3f} km).")
            else:
                add_error("UNKNOWN_BIN_NODE", bin_id, f"Bin {bin_id} needs a node_id or lat/lng near a node.")
        elif bin_.get("node_id") not in node_ids:
            add_error("UNKNOWN_BIN_NODE", bin_id, f"Bin {bin_id} references unknown node {bin_.get('node_id')!r}.")
        elif bin_.get("lat") is not None and bin_.get("lng") is not None:
            node = _node_index(profile)[bin_["node_id"]]
            if node.get("lat") is not None:
                gap = haversine_km(bin_["lat"], bin_["lng"], node["lat"], node["lng"])
                if gap > profile.snap_threshold_km:
                    add_error("BIN_SNAP_OUT_OF_RANGE", bin_id, f"Bin {bin_id} coordinates are {gap:.3f} km from node {node['node_id']}.")
        if bin_.get("waste_type") not in KNOWN_WASTE_TYPES:
            add_error("INVALID_WASTE_TYPE", bin_id, f"Bin {bin_id} has unknown waste_type {bin_.get('waste_type')!r}.")
        if bin_.get("access_status") not in {"ACCESSIBLE", "INACCESSIBLE", "REMOVED"}:
            add_error("INVALID_ACCESS_STATUS", bin_id, f"Bin {bin_id} has unknown access_status.")
        if bin_.get("iot_available") is None:
            add_error("INVALID_IOT_FLAG", bin_id, f"Bin {bin_id} iot_available must be true or false.")
        if bin_.get("iot_available") is True and not bin_.get("sensor_id"):
            add_warning("MISSING_SENSOR_ID", bin_id, f"Bin {bin_id} is IoT-enabled but has no sensor_id.")

    truck_ids = set()
    vehicle_types = {item.value for item in VehicleType}
    truck_statuses = {item.value for item in TruckStatus}
    for truck in profile.trucks:
        truck_id = truck.get("truck_id") or "(missing)"
        if not truck.get("truck_id"):
            add_error("MISSING_TRUCK_ID", truck_id, "Every truck needs a truck_id.")
        if truck_id in truck_ids:
            add_error("DUPLICATE_TRUCK_ID", truck_id, f"Duplicate truck_id {truck_id}.")
        truck_ids.add(truck_id)
        capacity = _number(truck.get("capacity_kg"))
        if capacity is None or capacity <= 0:
            add_error("INVALID_CAPACITY", truck_id, f"Truck {truck_id} capacity_kg must be positive.")
        load = _number(truck.get("current_load_kg"))
        if load is None or load < 0 or (capacity is not None and load > capacity):
            add_error("INVALID_LOAD", truck_id, f"Truck {truck_id} current_load_kg must be between 0 and capacity_kg.")
        speed = _number(truck.get("speed_kmph"))
        if speed is None or speed <= 0:
            add_error("INVALID_TRUCK_VALUES", truck_id, f"Truck {truck_id} speed_kmph must be positive.")
        if truck.get("vehicle_type") not in vehicle_types:
            add_error("INVALID_VEHICLE_TYPE", truck_id, f"Truck {truck_id} has unknown vehicle_type {truck.get('vehicle_type')!r}.")
        if truck.get("status") not in truck_statuses:
            add_error("INVALID_TRUCK_STATUS", truck_id, f"Truck {truck_id} has unknown status {truck.get('status')!r}.")
        allowed = truck.get("allowed_waste_types")
        if allowed is not None:
            for waste_type in allowed:
                if waste_type not in KNOWN_WASTE_TYPES:
                    add_error("INVALID_ALLOWED_WASTE_TYPE", truck_id, f"Truck {truck_id} lists unknown waste type {waste_type!r}.")
        if truck.get("current_node_id") is None or truck.get("current_node_id") == "":
            if truck.get("lat") is not None and truck.get("lng") is not None:
                nearest = _nearest_node(nodes, truck["lat"], truck["lng"])
                if nearest is None or nearest[0] > profile.snap_threshold_km:
                    add_error("TRUCK_SNAP_OUT_OF_RANGE", truck_id, f"Truck {truck_id} is farther than the snap threshold from the nearest node.")
            else:
                add_error("UNKNOWN_TRUCK_NODE", truck_id, f"Truck {truck_id} needs a current_node_id.")
        elif truck.get("current_node_id") not in node_ids:
            add_error("UNKNOWN_TRUCK_NODE", truck_id, f"Truck {truck_id} references unknown node {truck.get('current_node_id')!r}.")

    if profile.ground_truth_bins:
        gt_ids = [entry.get("bin_id") for entry in profile.ground_truth_bins]
        if len(gt_ids) != len(set(gt_ids)):
            add_error("DUPLICATE_GROUND_TRUTH_BIN", "ground_truth", "Ground truth has duplicate bin ids.")
        for bin_id in sorted(bin_ids):
            if bin_id not in gt_ids:
                add_error("GROUND_TRUTH_MISSING_BIN", bin_id, f"Ground truth has no entry for bin {bin_id}.")
        for entry in profile.ground_truth_bins:
            gt_bin_id = entry.get("bin_id") or "(missing)"
            if gt_bin_id not in bin_ids:
                add_error("UNKNOWN_GROUND_TRUTH_BIN", gt_bin_id, f"Ground truth references unknown bin {gt_bin_id}.")
            if entry.get("actual_fill_pct") is None or entry.get("actual_fill_kg") is None or entry.get("actual_fill_rate_pct_per_min") is None:
                add_error("INVALID_GROUND_TRUTH_VALUE", gt_bin_id, f"Ground truth for {gt_bin_id} needs numeric fill and rate values.")
    elif profile.bins:
        add_warning("GROUND_TRUTH_SYNTHETIC", "ground_truth", "No hidden seed supplied; a deterministic synthetic hidden seed will be generated.")

    seen_scenarios = set()
    for index, scenario in enumerate(profile.scenarios):
        scenario_id = scenario.get("scenario", {}).get("id") if isinstance(scenario, dict) else None
        if not scenario_id:
            add_error("INVALID_SCENARIO", f"scenarios[{index}]", "Scenario needs scenario.id.")
        elif scenario_id in seen_scenarios:
            add_error("DUPLICATE_SCENARIO_ID", scenario_id, f"Duplicate scenario id {scenario_id}.")
        else:
            seen_scenarios.add(scenario_id)

    bounds = None
    if profile.nodes:
        lats = [n["lat"] for n in profile.nodes if n.get("lat") is not None]
        lngs = [n["lng"] for n in profile.nodes if n.get("lng") is not None]
        if lats and lngs:
            bounds = {"min_lat": min(lats), "min_lng": min(lngs), "max_lat": max(lats), "max_lng": max(lngs)}
    return {
        "valid": not errors,
        "profile_id": profile.profile_id,
        "errors": [issue.to_dict() for issue in errors],
        "warnings": [issue.to_dict() for issue in warnings],
        "summary": {
            "nodes": len(profile.nodes),
            "roads": len(profile.roads),
            "bins": len(profile.bins),
            "trucks": len(profile.trucks),
            "depots": len(profile.depots) or sum(1 for n in profile.nodes if n.get("location_type") == "DEPOT"),
            "bounds": bounds,
            "crs": profile.crs,
        },
        "preview": {
            "nodes": profile.nodes[:5],
            "bins": [{k: v for k, v in b.items() if k not in {"lat", "lng"}} for b in profile.bins[:10]],
            "trucks": [{k: v for k, v in t.items() if k not in {"lat", "lng"}} for t in profile.trucks[:10]],
        },
    }


def _synthetic_ground_truth(profile: CityProfile) -> List[dict]:
    entries = []
    for bin_ in profile.bins:
        material = f"{profile.profile_id}:{bin_['bin_id']}".encode("utf-8")
        seed = int(hashlib.sha256(material).hexdigest(), 16) % (2**32)
        rng = random.Random(seed)
        fill_pct = round(rng.uniform(10.0, 60.0), 1)
        base_rate = _DEFAULT_RATE_BY_TYPE.get(str(bin_.get("location_type")), 0.05)
        rate = round(base_rate * rng.uniform(0.8, 1.2), 4)
        capacity = float(bin_["capacity_kg"])
        entries.append({
            "bin_id": bin_["bin_id"],
            "actual_fill_pct": fill_pct,
            "actual_fill_kg": round(capacity * fill_pct / 100.0, 3),
            "actual_fill_rate_pct_per_min": rate,
            "actual_sensor_condition": "NORMAL",
            "actual_last_collected_time": "2026-08-16T18:30:00",
        })
    return entries


def resolve_profile(profile: CityProfile) -> CityProfile:
    """Fill derived fields after a valid validation: snapping, distances, hidden seed."""
    node_index = {node["node_id"]: node for node in profile.nodes}
    for bin_ in profile.bins:
        if not bin_.get("node_id") and bin_.get("lat") is not None and bin_.get("lng") is not None:
            nearest = _nearest_node(profile.nodes, bin_["lat"], bin_["lng"])
            if nearest is not None:
                bin_["node_id"] = nearest[1]
    for truck in profile.trucks:
        if not truck.get("current_node_id") and truck.get("lat") is not None and truck.get("lng") is not None:
            nearest = _nearest_node(profile.nodes, truck["lat"], truck["lng"])
            if nearest is not None:
                truck["current_node_id"] = nearest[1]
    for road in profile.roads:
        if road.get("distance_km") is None:
            start = node_index.get(road.get("start_node"))
            end = node_index.get(road.get("end_node"))
            if start and end and start.get("lat") is not None and end.get("lat") is not None:
                road["distance_km"] = round(
                    haversine_km(start["lat"], start["lng"], end["lat"], end["lng"]), 3
                ) or 0.1
        if road.get("normal_travel_time_min") is None:
            speed = float(road.get("speed_limit_kmph") or 30)
            road["normal_travel_time_min"] = round(max(0.5, float(road["distance_km"]) / speed * 60.0), 2)
    if not profile.ground_truth_bins:
        profile.ground_truth_bins = _synthetic_ground_truth(profile)
        profile.ground_truth_source = "synthetic_seed"
    return profile


def world_data_from_profile(profile: CityProfile) -> dict:
    area = {
        "nodes": [
            {
                "node_id": node["node_id"], "name": node["name"],
                "location_type": node["location_type"], "lat": node["lat"], "lng": node["lng"],
            }
            for node in profile.nodes
        ],
        "roads": [
            {
                "road_id": road["road_id"], "start_node": road["start_node"], "end_node": road["end_node"],
                "distance_km": road["distance_km"], "road_type": road["road_type"],
                "lane_count": int(road["lane_count"]), "speed_limit_kmph": int(road["speed_limit_kmph"]),
                "normal_travel_time_min": road["normal_travel_time_min"],
                "one_way": bool(road.get("one_way", False)),
            }
            for road in profile.roads
        ],
    }
    bins = [
        {
            "bin_id": bin_["bin_id"], "node_id": bin_["node_id"],
            "capacity_kg": bin_["capacity_kg"], "location_type": bin_["location_type"],
            "iot_available": bool(bin_["iot_available"]), "sensor_id": bin_.get("sensor_id"),
            "last_observation_time": bin_.get("last_observation_time"),
            "waste_type": bin_.get("waste_type", "MIXED"),
            "access_status": bin_.get("access_status", "ACCESSIBLE"),
        }
        for bin_ in profile.bins
    ]
    trucks = [
        {
            "truck_id": truck["truck_id"], "capacity_kg": truck["capacity_kg"],
            "current_load_kg": truck["current_load_kg"], "current_node_id": truck["current_node_id"],
            "vehicle_type": truck["vehicle_type"], "status": truck["status"],
            "speed_kmph": truck["speed_kmph"],
            "allowed_waste_types": truck.get("allowed_waste_types"),
        }
        for truck in profile.trucks
    ]
    bins_trucks = {"bins": bins, "trucks": trucks, "ground_truth": {"bins": profile.ground_truth_bins}}
    return {
        "area": area,
        "bins_trucks": bins_trucks,
        "tick_length_minutes": profile.tick_length_minutes,
        "profile_info": {
            "profile_id": profile.profile_id,
            "name": profile.name,
            "version": profile.version,
            "crs": profile.crs,
            "source_format": profile.source_format,
            "ground_truth_source": profile.ground_truth_source,
        },
    }


def bundle_from_profile(profile: CityProfile) -> dict:
    return {
        "profile": {
            "id": profile.profile_id, "name": profile.name, "version": profile.version,
            "crs": profile.crs, "snap_threshold_km": profile.snap_threshold_km,
            "tick_length_minutes": profile.tick_length_minutes,
            "ground_truth_source": profile.ground_truth_source,
        },
        "nodes": profile.nodes,
        "roads": profile.roads,
        "bins": profile.bins,
        "trucks": profile.trucks,
        "depots": profile.depots,
        "ground_truth": {"bins": profile.ground_truth_bins},
        "scenarios": profile.scenarios,
    }


def _csv(text: str, columns: List[str], rows: List[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: ("" if row.get(key) is None else row.get(key)) for key in columns})
    return buffer.getvalue()


def write_profile_dir(profile: CityProfile, path: Path) -> None:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    meta = {
        "profile": {
            "id": profile.profile_id, "name": profile.name, "version": profile.version,
            "crs": profile.crs, "snap_threshold_km": profile.snap_threshold_km,
            "tick_length_minutes": profile.tick_length_minutes,
            "ground_truth_source": profile.ground_truth_source,
        }
    }
    (path / "profile.yaml").write_text(yaml.safe_dump(meta, sort_keys=False), encoding="utf-8")
    nodes_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": node["node_id"],
                "properties": {"node_id": node["node_id"], "name": node["name"], "location_type": node["location_type"]},
                "geometry": {"type": "Point", "coordinates": [node["lng"], node["lat"]]},
            }
            for node in profile.nodes
        ],
    }
    (path / "nodes.geojson").write_text(json.dumps(nodes_fc, indent=2), encoding="utf-8")
    node_index = {node["node_id"]: node for node in profile.nodes}
    road_features = []
    for road in profile.roads:
        geometry = road.get("geometry")
        if not isinstance(geometry, list) or len(geometry) < 2:
            start = node_index.get(road["start_node"])
            end = node_index.get(road["end_node"])
            geometry = (
                [[start["lng"], start["lat"]], [end["lng"], end["lat"]]]
                if start and end else []
            )
        road_features.append({
            "type": "Feature",
            "id": road["road_id"],
            "properties": {
                "road_id": road["road_id"], "start_node": road["start_node"], "end_node": road["end_node"],
                "road_type": road["road_type"], "lane_count": road["lane_count"],
                "speed_limit_kmph": road["speed_limit_kmph"],
                "normal_travel_time_min": road["normal_travel_time_min"],
                "distance_km": road["distance_km"], "one_way": bool(road.get("one_way", False)),
            },
            "geometry": {"type": "LineString", "coordinates": geometry},
        })
    (path / "roads.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": road_features}, indent=2), encoding="utf-8"
    )
    depot_nodes = [
        node for node in profile.nodes
        if node["node_id"] in {depot["node_id"] for depot in profile.depots} or node["location_type"] == "DEPOT"
    ]
    (path / "depots.geojson").write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature", "id": node["node_id"],
                "properties": {"node_id": node["node_id"], "name": node["name"]},
                "geometry": {"type": "Point", "coordinates": [node["lng"], node["lat"]]},
            }
            for node in depot_nodes
        ],
    }, indent=2), encoding="utf-8")
    (path / "bins.csv").write_text(_csv("", [
        "bin_id", "node_id", "capacity_kg", "location_type", "iot_available", "sensor_id",
        "waste_type", "access_status",
    ], profile.bins), encoding="utf-8")
    (path / "trucks.csv").write_text(_csv("", [
        "truck_id", "capacity_kg", "current_load_kg", "current_node_id", "vehicle_type",
        "status", "speed_kmph", "allowed_waste_types",
    ], [{**truck, "allowed_waste_types": "|".join(truck.get("allowed_waste_types") or [])} for truck in profile.trucks]), encoding="utf-8")
    (path / "ground_truth.json").write_text(
        json.dumps({"bins": profile.ground_truth_bins}, indent=2), encoding="utf-8"
    )


def list_profiles(profiles_dir: Path) -> List[dict]:
    profiles_dir = Path(profiles_dir)
    if not profiles_dir.is_dir():
        return []
    items = []
    for child in sorted(profiles_dir.iterdir()):
        if not child.is_dir() or child.name.startswith("_") or child.name.startswith("."):
            continue
        if (child / "profile.yaml").is_file():
            items.append({"name": child.name, "path": str(child)})
    return items


def load_profile_by_name(name: str, profiles_dir: Path) -> CityProfile:
    if name in {"default", "legacy"}:
        raise ProfileError("default is the built-in legacy config, not a profile folder")
    if not PROFILE_NAME_RE.match(name or ""):
        raise ProfileError("Invalid profile name.")
    path = Path(profiles_dir) / name
    if not path.is_dir() or (Path(profiles_dir) / name).resolve().parent != Path(profiles_dir).resolve():
        raise ProfileError(f"Unknown city profile: {name}")
    profile = profile_from_dir(path)
    report = validate_profile(profile)
    if not report["valid"]:
        raise ProfileError(f"City profile {name} is invalid.", report)
    return resolve_profile(profile)
