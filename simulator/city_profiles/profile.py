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
_DISTANCE_SOURCES = {"configured", "explicit", "geometry_estimate", "straight_line_estimate"}
_SENSOR_CONDITIONS = {
    "NORMAL", "NOISY", "STUCK", "SPIKE", "DRIFT", "WRONG_READING", "OFFLINE", "DELAYED",
}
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
        parsed = float(value)
    elif isinstance(value, str):
        try:
            parsed = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return parsed if math.isfinite(parsed) else None


def _geometry_lines(geometry: Any) -> Optional[List[list]]:
    """Normalize a GeoJSON LineString (point list) or MultiLineString (line list)."""
    if not isinstance(geometry, list) or not geometry:
        return None
    first = geometry[0]
    if (
        isinstance(first, list)
        and len(first) >= 2
        and isinstance(first[0], (int, float))
        and not isinstance(first[0], bool)
    ):
        return [geometry]
    if isinstance(first, list) and first and isinstance(first[0], list):
        return geometry
    return None


def _distance_source(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and value in _DISTANCE_SOURCES else None


def _valid_geometry_point(point: Any) -> bool:
    if not isinstance(point, list) or len(point) < 2:
        return False
    lng, lat = _number(point[0]), _number(point[1])
    return lng is not None and lat is not None and -180 <= lng <= 180 and -90 <= lat <= 90


def _geometry_length_km(geometry: Any) -> Optional[float]:
    lines = _geometry_lines(geometry)
    if lines is None:
        return None
    total = 0.0
    for line in lines:
        if not isinstance(line, list) or len(line) < 2:
            return None
        points = []
        for point in line:
            if not _valid_geometry_point(point):
                return None
            points.append((float(point[1]), float(point[0])))
        for (lat1, lng1), (lat2, lng2) in zip(points, points[1:]):
            total += haversine_km(lat1, lng1, lat2, lng2)
    return total


def _geometry_endpoints(geometry: Any) -> Optional[tuple]:
    lines = _geometry_lines(geometry)
    if lines is None or any(not isinstance(line, list) or not line for line in lines):
        return None
    return lines[0][0], lines[-1][-1]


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
            if not isinstance(feature, dict):
                continue
            props = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
            geom = feature.get("geometry") if isinstance(feature.get("geometry"), dict) else {}
            coords = geom.get("coordinates") if isinstance(geom.get("coordinates"), list) else []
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


def _parse_road_geometry(raw_geom: Any, road_id: str) -> Any:
    """Normalize a road geometry object. Unsupported geometry types are rejected clearly."""
    if raw_geom is None:
        return None
    if isinstance(raw_geom, list):
        return raw_geom
    if not isinstance(raw_geom, dict):
        raise ProfileError(f"Road {road_id} has an invalid geometry object.")
    geom_type = raw_geom.get("type")
    if geom_type is None and not raw_geom:
        return None
    if geom_type not in {"LineString", "MultiLineString"}:
        raise ProfileError(
            f"Road {road_id} has unsupported geometry type {geom_type!r}; use LineString or MultiLineString."
        )
    coords = raw_geom.get("coordinates")
    return coords if isinstance(coords, list) else []


def parse_roads(raw: Any) -> List[dict]:
    features = _as_features(raw)
    if features is not None:
        roads = []
        for index, feature in enumerate(features):
            if not isinstance(feature, dict):
                continue
            props = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
            road_id = str(props.get("road_id") or feature.get("id") or f"ROAD{index + 1}")
            geometry = _parse_road_geometry(feature.get("geometry"), road_id)
            roads.append({
                "road_id": road_id,
                "start_node": props.get("start_node"),
                "end_node": props.get("end_node"),
                "distance_km": _number(props.get("distance_km")),
                "distance_source": _distance_source(props.get("distance_source")),
                "road_type": props.get("road_type") or "LOCAL",
                "lane_count": props.get("lane_count", 2),
                "speed_limit_kmph": props.get("speed_limit_kmph", 30),
                "normal_travel_time_min": _number(props.get("normal_travel_time_min")),
                "one_way": bool(_boolean(props.get("one_way")) or False),
                "geometry": geometry,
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
                "distance_source": _distance_source(item.get("distance_source")),
                "road_type": item.get("road_type") or "LOCAL",
                "lane_count": item.get("lane_count", 2),
                "speed_limit_kmph": item.get("speed_limit_kmph", 30),
                "normal_travel_time_min": _number(item.get("normal_travel_time_min")),
                "one_way": bool(_boolean(item.get("one_way")) or False),
                "geometry": _parse_road_geometry(
                    item.get("geometry"),
                    str(item.get("road_id")) if item.get("road_id") is not None else "ROAD",
                ),
            })
        return roads
    return []


def parse_depots(raw: Any) -> List[dict]:
    features = _as_features(raw)
    if features is not None:
        depots = []
        for index, feature in enumerate(features):
            if not isinstance(feature, dict):
                continue
            props = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
            geom = feature.get("geometry") if isinstance(feature.get("geometry"), dict) else {}
            coords = geom.get("coordinates") if isinstance(geom.get("coordinates"), list) else []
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
    if not isinstance(data, dict):
        raise ProfileError("City profile bundle must be a JSON object.")
    raw_meta = data.get("profile") if data.get("profile") is not None else data.get("city")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    profile_id = str(meta.get("id") or meta.get("profile_id") or data.get("profile_id") or "")
    ground_truth_source = str(
        data.get("ground_truth_source")
        or meta.get("ground_truth_source")
        or ("provided" if data.get("ground_truth") else "synthetic_seed")
    )
    snap_value = _number(meta.get("snap_threshold_km"))
    tick_value = _number(meta.get("tick_length_minutes"))
    if "snap_threshold_km" in meta and snap_value is None:
        snap_value = 0.0
    if "tick_length_minutes" in meta and tick_value is None:
        tick_value = 0
    raw_scenarios = data.get("scenarios")
    if raw_scenarios is not None and not isinstance(raw_scenarios, list):
        raise ProfileError("City profile scenarios must be a list.")
    scenarios = raw_scenarios if isinstance(raw_scenarios, list) else []
    profile = CityProfile(
        profile_id=profile_id,
        name=str(meta.get("name") or profile_id),
        version=str(meta.get("version") or "1.0.0"),
        crs=str(meta.get("crs") or "EPSG:4326"),
        snap_threshold_km=0.25 if snap_value is None else snap_value,
        tick_length_minutes=5 if tick_value is None else tick_value,
        nodes=parse_nodes(data.get("nodes") or []),
        roads=parse_roads(data.get("roads") or []),
        bins=parse_bins(data.get("bins") or []),
        trucks=parse_trucks(data.get("trucks") or []),
        depots=parse_depots(data.get("depots") or []),
        ground_truth_bins=parse_ground_truth(data.get("ground_truth")),
        ground_truth_source=ground_truth_source,
        scenarios=scenarios,
        source_format=source_format,
    )
    return profile


def profile_from_dir(path: Path) -> CityProfile:
    path = Path(path)
    meta_file = path / "profile.yaml"
    if not meta_file.is_file():
        raise ProfileError(f"Profile {path.name} has no profile.yaml")
    try:
        meta_doc = yaml.safe_load(meta_file.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise ProfileError(f"Cannot read profile {path.name}: {error}") from error
    if not isinstance(meta_doc, dict):
        raise ProfileError(f"Profile {path.name} profile.yaml must be a mapping.")
    raw_meta = meta_doc.get("profile")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    data: Dict[str, Any] = {"profile": dict(meta)}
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
        elif meta_doc.get("depots"):
            data["depots"] = meta_doc["depots"]
        if meta.get("ground_truth_source"):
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
        if meta_doc.get("scenarios"):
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
    node_index = _node_index(profile)

    if not profile.profile_id or not PROFILE_NAME_RE.match(profile.profile_id):
        add_error("INVALID_PROFILE_ID", profile.profile_id, "profile id must use lowercase letters, digits, '_' or '-' (max 40).")
    if profile.crs.upper() != "EPSG:4326":
        add_error("UNSUPPORTED_CRS", profile.crs, "Only EPSG:4326 (WGS84) is supported.")
    tick = profile.tick_length_minutes
    if (
        isinstance(tick, bool)
        or not isinstance(tick, (int, float))
        or not math.isfinite(float(tick))
        or float(tick) != int(tick)
        or tick <= 0
        or tick > 1440
    ):
        add_error("INVALID_TICK_LENGTH", "profile", "tick_length_minutes must be an integer between 1 and 1440.")
    snap = profile.snap_threshold_km
    if (
        isinstance(snap, bool)
        or not isinstance(snap, (int, float))
        or not math.isfinite(float(snap))
        or snap <= 0
        or snap > 100
    ):
        add_error("INVALID_SNAP_THRESHOLD", "profile", "snap_threshold_km must be a finite number between 0 and 100.")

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
        if distance_value is not None and (distance_value <= 0 or distance_value > 1000):
            add_error("INVALID_ROAD_VALUES", road_id, f"Road {road_id} distance_km must be > 0 and <= 1000.")
        if road.get("road_type") not in {"ARTERIAL", "COLLECTOR", "LOCAL"}:
            add_error("INVALID_ROAD_TYPE", road_id, f"Road {road_id} has unknown road_type {road.get('road_type')!r}.")
        lane_count = _number(road.get("lane_count"))
        if lane_count is None or lane_count < 1 or lane_count > 20 or lane_count != int(lane_count):
            add_error("INVALID_ROAD_VALUES", road_id, f"Road {road_id} lane_count must be an integer between 1 and 20.")
        speed = _number(road.get("speed_limit_kmph"))
        if speed is None or speed <= 0 or speed > 200:
            add_error("INVALID_ROAD_VALUES", road_id, f"Road {road_id} speed_limit_kmph must be > 0 and <= 200.")
        travel = _number(road.get("normal_travel_time_min"))
        if travel is not None and (travel < 0 or travel > 1440):
            add_error("INVALID_ROAD_VALUES", road_id, f"Road {road_id} normal_travel_time_min must be between 0 and 1440.")
        geometry = road.get("geometry")
        start_node = node_index.get(road.get("start_node"))
        end_node = node_index.get(road.get("end_node"))
        geometry_valid = False
        if geometry is not None:
            lines = _geometry_lines(geometry)
            invalid_point = False
            if lines is None:
                add_error("INVALID_GEOMETRY", road_id, f"Road {road_id} geometry must be a LineString or MultiLineString coordinate list.")
            else:
                for line in lines:
                    if not isinstance(line, list) or len(line) < 2:
                        invalid_point = True
                        break
                    if any(not _valid_geometry_point(point) for point in line):
                        invalid_point = True
                        break
                if invalid_point:
                    add_error("INVALID_GEOMETRY", road_id, f"Road {road_id} geometry needs lines of at least 2 valid [lng, lat] points.")
                else:
                    geometry_valid = True
                    if start_node and end_node:
                        endpoints = _geometry_endpoints(lines)
                        first, last = endpoints
                        start_gap = haversine_km(float(first[1]), float(first[0]), start_node["lat"], start_node["lng"])
                        end_gap = haversine_km(float(last[1]), float(last[0]), end_node["lat"], end_node["lng"])
                        if start_gap > profile.snap_threshold_km or end_gap > profile.snap_threshold_km:
                            add_error("GEOMETRY_TOPOLOGY_MISMATCH", road_id, f"Road {road_id} geometry endpoints do not match its nodes.")
        if road.get("distance_km") is None:
            if geometry_valid:
                add_warning("DISTANCE_FROM_GEOMETRY", road_id, f"Road {road_id} distance_km is missing; it is derived from road geometry.")
            elif start_node and end_node and start_node.get("lat") is not None and end_node.get("lat") is not None:
                add_warning("DISTANCE_DERIVED", road_id, f"Road {road_id} distance_km is missing; it is derived from straight-line node coordinates.")

    if node_ids and profile.roads:
        adjacency = {node_id: set() for node_id in node_ids}
        for road in profile.roads:
            start, end = road.get("start_node"), road.get("end_node")
            if start in node_ids and end in node_ids:
                adjacency.setdefault(start, set()).add(end)
                adjacency.setdefault(end, set()).add(start)
        seen = set()
        components = 0
        for node_id in node_ids:
            if node_id in seen:
                continue
            components += 1
            stack = [node_id]
            while stack:
                current = stack.pop()
                if current in seen:
                    continue
                seen.add(current)
                stack.extend(adjacency.get(current, set()) - seen)
        if components > 1:
            add_warning(
                "DISCONNECTED_ROAD_NETWORK",
                "roads",
                f"Road network has {components} disconnected components; trucks cannot reach nodes in another component.",
            )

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
            node = node_index[bin_["node_id"]]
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
            fill_pct = _number(entry.get("actual_fill_pct"))
            fill_kg = _number(entry.get("actual_fill_kg"))
            fill_rate = _number(entry.get("actual_fill_rate_pct_per_min"))
            if (
                fill_pct is None or fill_kg is None or fill_rate is None
                or not (0 <= fill_pct <= 100) or fill_kg < 0 or fill_rate < 0
            ):
                add_error("INVALID_GROUND_TRUTH_VALUE", gt_bin_id, f"Ground truth for {gt_bin_id} needs finite fill (0-100) and non-negative kg/rate values.")
            if entry.get("actual_sensor_condition") not in _SENSOR_CONDITIONS:
                add_error(
                    "INVALID_GROUND_TRUTH_VALUE",
                    gt_bin_id,
                    f"Ground truth for {gt_bin_id} has an unknown actual_sensor_condition.",
                )
    elif profile.bins:
        add_warning("GROUND_TRUTH_SYNTHETIC", "ground_truth", "No hidden seed supplied; a deterministic synthetic hidden seed will be generated.")

    seen_scenarios = set()
    for index, scenario in enumerate(profile.scenarios):
        scenario_meta = scenario.get("scenario") if isinstance(scenario, dict) else None
        scenario_id = scenario_meta.get("id") if isinstance(scenario_meta, dict) else None
        if not isinstance(scenario_id, str) or not scenario_id.strip():
            add_error("INVALID_SCENARIO", f"scenarios[{index}]", "Scenario needs a non-empty scenario.id.")
        elif scenario_id in seen_scenarios:
            add_error("DUPLICATE_SCENARIO_ID", scenario_id, f"Duplicate scenario id {scenario_id}.")
        else:
            seen_scenarios.add(scenario_id)
        if isinstance(scenario, dict) and "scripted_events" in scenario and not isinstance(scenario.get("scripted_events"), list):
            add_error("INVALID_SCENARIO", f"scenarios[{index}]", "scripted_events must be a list.")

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
        existing_source = road.get("distance_source")
        if road.get("distance_km") is None:
            geometry_length = _geometry_length_km(road.get("geometry"))
            if geometry_length is not None and geometry_length > 0:
                road["distance_km"] = round(max(geometry_length, 0.001), 3)
                road["distance_source"] = "geometry_estimate"
            else:
                start = node_index.get(road.get("start_node"))
                end = node_index.get(road.get("end_node"))
                if start and end and start.get("lat") is not None and end.get("lat") is not None:
                    road["distance_km"] = round(
                        haversine_km(start["lat"], start["lng"], end["lat"], end["lng"]), 3
                    ) or 0.1
                    road["distance_source"] = "straight_line_estimate"
                else:
                    road["distance_km"] = 0.1
                    road["distance_source"] = "fallback_default"
        elif existing_source in {None, ""}:
            road["distance_source"] = "explicit"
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
                "geometry": road.get("geometry"),
                "distance_source": road.get("distance_source") or "configured",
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
        lines = _geometry_lines(road.get("geometry"))
        if lines is None:
            start = node_index.get(road["start_node"])
            end = node_index.get(road["end_node"])
            lines = (
                [[[start["lng"], start["lat"]], [end["lng"], end["lat"]]]]
                if start and end else None
            )
        geometry_obj: dict[str, Any] | None = None
        if lines:
            if len(lines) == 1:
                geometry_obj = {"type": "LineString", "coordinates": lines[0]}
            else:
                geometry_obj = {"type": "MultiLineString", "coordinates": lines}
        road_features.append({
            "type": "Feature",
            "id": road["road_id"],
            "properties": {
                "road_id": road["road_id"], "start_node": road["start_node"], "end_node": road["end_node"],
                "road_type": road["road_type"], "lane_count": road["lane_count"],
                "speed_limit_kmph": road["speed_limit_kmph"],
                "normal_travel_time_min": road["normal_travel_time_min"],
                "distance_km": road["distance_km"], "one_way": bool(road.get("one_way", False)),
                "distance_source": road.get("distance_source") or "configured",
            },
            "geometry": geometry_obj,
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
