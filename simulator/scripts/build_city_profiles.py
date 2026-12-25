"""Build the bundled bhubaneswar_demo city profile and the empty template bundle.

Usage (from the simulator folder):
    .venv314/Scripts/python.exe scripts/build_city_profiles.py
"""

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from city_profiles.profile import (  # noqa: E402
    CityProfile,
    parse_bins,
    parse_ground_truth,
    parse_nodes,
    parse_roads,
    parse_trucks,
    resolve_profile,
    validate_profile,
    write_profile_dir,
)


def build_demo() -> CityProfile:
    area = yaml.safe_load((ROOT / "config" / "area_config.yaml").read_text(encoding="utf-8"))
    bt = yaml.safe_load((ROOT / "config" / "bins_trucks_config.yaml").read_text(encoding="utf-8"))
    profile = CityProfile(
        profile_id="bhubaneswar_demo",
        name="Bhubaneswar city-wide network (OpenStreetMap reference geography)",
        version="2.0.0",
        crs="EPSG:4326",
        snap_threshold_km=0.35,
        tick_length_minutes=5,
        nodes=parse_nodes(area.get("nodes") or []),
        roads=parse_roads(area.get("roads") or []),
        bins=parse_bins(bt.get("bins") or []),
        trucks=parse_trucks(bt.get("trucks") or []),
        depots=[{"node_id": n["node_id"], "name": n["name"]} for n in area.get("nodes") or [] if n.get("location_type") == "DEPOT"],
        ground_truth_bins=parse_ground_truth(bt.get("ground_truth") or {}),
        ground_truth_source="config_seed",
        source_format="directory",
    )
    for road in profile.roads:
        # The built-in YAML uses curated approximate road distances, not surveyed
        # geometry. Keep that source label; resolve_profile handles missing values.
        if road.get("distance_km") is not None:
            road["distance_source"] = "configured"
    report = validate_profile(profile)
    if not report["valid"]:
        raise SystemExit(f"demo profile is invalid: {report['errors']}")
    return resolve_profile(profile)


def build_template() -> CityProfile:
    profile = CityProfile(
        profile_id="template_city",
        name="Template city (replace with your own data)",
        version="0.1.0",
        crs="EPSG:4326",
        snap_threshold_km=0.25,
        tick_length_minutes=5,
        nodes=[
            {"node_id": "N1", "name": "Depot", "location_type": "DEPOT", "lat": 20.3000, "lng": 85.8000},
            {"node_id": "N2", "name": "Main road junction", "location_type": "INTERSECTION", "lat": 20.3030, "lng": 85.8030},
            {"node_id": "N3", "name": "Sample residential area", "location_type": "RESIDENTIAL", "lat": 20.3060, "lng": 85.8060},
        ],
        roads=[
            {"road_id": "R1", "start_node": "N1", "end_node": "N2", "distance_km": None, "road_type": "LOCAL", "lane_count": 2, "speed_limit_kmph": 30, "normal_travel_time_min": None, "one_way": False},
            {"road_id": "R2", "start_node": "N2", "end_node": "N3", "distance_km": None, "road_type": "LOCAL", "lane_count": 2, "speed_limit_kmph": 30, "normal_travel_time_min": None, "one_way": False},
        ],
        bins=[
            {"bin_id": "B1", "node_id": "N3", "capacity_kg": 240, "location_type": "RESIDENTIAL", "iot_available": True, "sensor_id": "SNS-B1", "last_observation_time": None, "waste_type": "MIXED", "access_status": "ACCESSIBLE", "lat": None, "lng": None},
        ],
        trucks=[
            {"truck_id": "T1", "capacity_kg": 1500, "current_load_kg": 0, "current_node_id": "N1", "vehicle_type": "MINI_TRUCK", "status": "AVAILABLE", "speed_kmph": 30, "allowed_waste_types": ["MIXED", "ORGANIC"], "lat": None, "lng": None},
        ],
        depots=[{"node_id": "N1", "name": "Depot"}],
        ground_truth_bins=[],
        ground_truth_source="synthetic_seed",
        source_format="directory",
    )
    report = validate_profile(profile)
    if not report["valid"]:
        raise SystemExit(f"template profile is invalid: {report['errors']}")
    return resolve_profile(profile)


if __name__ == "__main__":
    demo_dir = ROOT / "city_profiles" / "bhubaneswar_demo"
    write_profile_dir(build_demo(), demo_dir)
    print(f"wrote {demo_dir}")
    template_dir = ROOT / "city_profiles" / "_template"
    write_profile_dir(build_template(), template_dir)
    print(f"wrote {template_dir}")
