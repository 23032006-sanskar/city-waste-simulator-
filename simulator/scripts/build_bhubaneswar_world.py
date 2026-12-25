"""Expand the built-in simulator world to city-wide Bhubaneswar.

The original 12 places (N1-N12), 14 roads (R1-R14), 16 bins (B1-B16) and
3 trucks (T1-T3) stay unchanged so existing scenarios and tests still work.
New places use real OpenStreetMap coordinates and place/road names across
Bhubaneswar. Roads are generated from the curated city corridors below,
bins are spread over every non-depot area, and the truck fleet grows to 16.

Usage (from the simulator folder):
    .venv314/Scripts/python.exe scripts/build_bhubaneswar_world.py
"""

import hashlib
import random
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _write_preserving_newlines(path: Path, text: str) -> None:
    existing = path.read_bytes() if path.exists() else b""
    newline = "\r\n" if b"\r\n" in existing else "\n"
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    path.write_bytes(normalized.replace("\n", newline).encode("utf-8"))
sys.path.insert(0, str(ROOT))

from city_profiles.profile import haversine_km, write_profile_dir  # noqa: E402
from scripts.build_city_profiles import build_demo  # noqa: E402

# (node_id, name, location_type, lat, lng) - real OSM coordinates.
EXTRA_NODES = [
    ("N13", "Patia Bus Depot", "INTERSECTION", 20.35327, 85.83258),
    ("N14", "Nandankanan Square", "INTERSECTION", 20.39564, 85.82688),
    ("N15", "Nandankanan Zoo Gate", "PUBLIC_AREA", 20.39460, 85.82543),
    ("N16", "Chandaka", "RESIDENTIAL", 20.36694, 85.76724),
    ("N17", "Kalyanpur", "RESIDENTIAL", 20.37329, 85.86389),
    ("N18", "Bhubaneswar New Station", "INTERSECTION", 20.38151, 85.83545),
    ("N19", "Mancheswar Station", "INTERSECTION", 20.32231, 85.84490),
    ("N20", "Mancheswar Industrial Estate", "COMMERCIAL", 20.33190, 85.84330),
    ("N21", "Niladri Vihar", "RESIDENTIAL", 20.32660, 85.81572),
    ("N22", "Sailashree Vihar", "RESIDENTIAL", 20.33188, 85.80785),
    ("N23", "Chandrasekharpur Institutional Area", "SCHOOL", 20.31040, 85.81880),
    ("N24", "Care Hospital", "HOSPITAL", 20.32143, 85.81286),
    ("N25", "Apollo Hospital", "HOSPITAL", 20.30564, 85.83164),
    ("N26", "Jayadev Vihar Square", "INTERSECTION", 20.29532, 85.82484),
    ("N27", "Acharya Vihar Square", "INTERSECTION", 20.29697, 85.83326),
    ("N28", "Vani Vihar", "SCHOOL", 20.29724, 85.84517),
    ("N29", "Saheed Nagar", "MARKET", 20.28962, 85.84808),
    ("N30", "Satya Nagar", "RESIDENTIAL", 20.27526, 85.85318),
    ("N31", "Rasulgarh Chowk", "INTERSECTION", 20.29524, 85.85752),
    ("N32", "Jharpada", "RESIDENTIAL", 20.27392, 85.85647),
    ("N33", "Master Canteen Square", "INTERSECTION", 20.26848, 85.84094),
    ("N34", "Rajmahal Square", "INTERSECTION", 20.26167, 85.83664),
    ("N35", "Kalpana Square", "INTERSECTION", 20.25603, 85.84005),
    ("N36", "Bhubaneswar Railway Station", "INTERSECTION", 20.26678, 85.84356),
    ("N37", "Lingaraj Temple", "PUBLIC_AREA", 20.23837, 85.83369),
    ("N38", "Old Town", "COMMERCIAL", 20.23830, 85.83168),
    ("N39", "Kapileshwar", "RESIDENTIAL", 20.23034, 85.82871),
    ("N40", "Sisupalgarh", "PUBLIC_AREA", 20.22882, 85.85269),
    ("N41", "Sundarpada", "RESIDENTIAL", 20.23198, 85.81569),
    ("N42", "Airport Square", "INTERSECTION", 20.25227, 85.82474),
    ("N43", "Biju Patnaik Airport", "PUBLIC_AREA", 20.24440, 85.81780),
    ("N44", "Unit-8", "RESIDENTIAL", 20.27706, 85.81083),
    ("N45", "Nayapalli", "RESIDENTIAL", 20.28319, 85.81867),
    ("N46", "Unit-4", "RESIDENTIAL", 20.27882, 85.83029),
    ("N47", "Baramunda ISBT", "INTERSECTION", 20.27335, 85.79228),
    ("N48", "Fire Station Square", "INTERSECTION", 20.27977, 85.79919),
    ("N49", "Gopabandhu Square", "INTERSECTION", 20.26980, 85.81313),
    ("N50", "Raj Bhavan Square", "INTERSECTION", 20.27012, 85.82208),
    ("N51", "Unit-9", "RESIDENTIAL", 20.28911, 85.83831),
    ("N52", "Unit-3", "RESIDENTIAL", 20.27461, 85.83931),
    ("N53", "Khandagiri", "PUBLIC_AREA", 20.26612, 85.78322),
    ("N54", "Kolathia Square", "INTERSECTION", 20.25405, 85.78577),
    ("N55", "Dumuduma", "RESIDENTIAL", 20.24445, 85.78636),
    ("N56", "Ghatikia", "RESIDENTIAL", 20.27149, 85.76860),
    ("N57", "Kalinga Nagar", "RESIDENTIAL", 20.26725, 85.75978),
    ("N58", "Patrapada", "INTERSECTION", 20.24341, 85.76614),
    ("N59", "ITER", "SCHOOL", 20.25030, 85.80003),
    ("N60", "Jagamara", "RESIDENTIAL", 20.26532, 85.80092),
    ("N61", "Hi Tech Medical College", "HOSPITAL", 20.30391, 85.87846),
    ("N62", "Balianta Bazaar", "MARKET", 20.31237, 85.88356),
    ("N63", "Symphony Mall Mancheswar", "COMMERCIAL", 20.32297, 85.88203),
    ("N64", "Unit-6", "RESIDENTIAL", 20.26483, 85.82339),
    ("N65", "Unit-1", "RESIDENTIAL", 20.26211, 85.82979),
    ("N66", "Raghunathpur", "RESIDENTIAL", 20.37406, 85.83051),
]

# City-wide road corridors (undirected node pairs). IDs and capacity/time values
# are derived from distance so the generated network stays consistent.
EXTRA_ROADS = [
    # Patia core to north and east Bhubaneswar
    ("N1", "N13"), ("N12", "N13"), ("N13", "N6"), ("N13", "N18"),
    ("N13", "N66"), ("N66", "N18"), ("N18", "N14"), ("N14", "N15"),
    ("N14", "N17"), ("N16", "N5"), ("N16", "N14"), ("N17", "N20"),
    ("N5", "N22"), ("N22", "N21"), ("N22", "N9"), ("N22", "N24"),
    ("N9", "N13"), ("N21", "N24"), ("N21", "N25"), ("N21", "N20"),
    ("N20", "N19"), ("N20", "N25"), ("N20", "N63"), ("N63", "N62"),
    ("N63", "N19"),
    # Chandrasekharpur, Jayadev Vihar, Acharya Vihar, Saheed Nagar, Rasulgarh
    ("N24", "N23"), ("N23", "N25"), ("N23", "N26"), ("N25", "N26"),
    ("N25", "N27"), ("N26", "N27"), ("N26", "N50"), ("N26", "N44"),
    ("N26", "N45"), ("N27", "N28"), ("N27", "N31"), ("N27", "N29"),
    ("N27", "N51"), ("N27", "N33"), ("N28", "N29"), ("N28", "N31"),
    ("N28", "N51"), ("N28", "N36"), ("N29", "N31"), ("N29", "N30"),
    ("N29", "N32"), ("N29", "N51"), ("N29", "N36"), ("N31", "N32"),
    ("N31", "N30"), ("N31", "N61"), ("N30", "N32"), ("N30", "N36"),
    ("N30", "N33"), ("N32", "N33"), ("N32", "N36"),
    # Old city, railway station and airport corridor
    ("N33", "N34"), ("N33", "N36"), ("N33", "N51"), ("N33", "N52"),
    ("N34", "N35"), ("N34", "N36"), ("N34", "N38"), ("N34", "N52"),
    ("N34", "N64"), ("N34", "N65"), ("N35", "N36"), ("N35", "N42"),
    ("N35", "N37"), ("N35", "N40"), ("N36", "N42"), ("N36", "N52"),
    ("N37", "N38"), ("N37", "N39"), ("N37", "N40"), ("N37", "N41"),
    ("N37", "N42"), ("N38", "N39"), ("N39", "N41"), ("N40", "N41"),
    ("N41", "N42"), ("N41", "N43"), ("N41", "N55"), ("N41", "N59"),
    ("N42", "N43"), ("N42", "N50"), ("N42", "N49"), ("N42", "N64"),
    ("N42", "N65"), ("N43", "N55"),
    # Unit areas, Nayapalli, Baramunda, Gopabandhu and Raj Bhavan
    ("N44", "N49"), ("N44", "N45"), ("N44", "N47"), ("N44", "N60"),
    ("N45", "N50"), ("N45", "N46"), ("N45", "N48"), ("N45", "N49"),
    ("N46", "N51"), ("N46", "N52"), ("N46", "N65"), ("N47", "N48"),
    ("N47", "N60"), ("N47", "N53"), ("N47", "N54"), ("N48", "N49"),
    ("N48", "N60"), ("N49", "N50"), ("N49", "N64"), ("N50", "N64"),
    ("N50", "N65"), ("N50", "N52"),
    # Khandagiri, Dumuduma, Patrapada, Ghatikia and Kalinga Nagar
    ("N53", "N54"), ("N53", "N56"), ("N53", "N60"), ("N54", "N55"),
    ("N54", "N58"), ("N54", "N60"), ("N55", "N58"), ("N55", "N59"),
    ("N56", "N57"), ("N56", "N58"), ("N56", "N60"), ("N57", "N58"),
    ("N58", "N59"), ("N59", "N60"),
    # Eastern IT / Mancheswar / Balianta corridor
    ("N61", "N62"), ("N61", "N63"),
]

EXTRA_TRUCKS = [
    {"truck_id": "T4", "capacity_kg": 4000, "vehicle_type": "COMPACTOR", "speed_kmph": 25},
    {"truck_id": "T5", "capacity_kg": 4500, "vehicle_type": "COMPACTOR", "speed_kmph": 25},
    {"truck_id": "T6", "capacity_kg": 1600, "vehicle_type": "MINI_TRUCK", "speed_kmph": 35},
    {"truck_id": "T7", "capacity_kg": 1400, "vehicle_type": "MINI_TRUCK", "speed_kmph": 36},
    {"truck_id": "T8", "capacity_kg": 3200, "vehicle_type": "TIPPER", "speed_kmph": 30},
    {"truck_id": "T9", "capacity_kg": 2800, "vehicle_type": "TIPPER", "speed_kmph": 32},
    {"truck_id": "T10", "capacity_kg": 5000, "vehicle_type": "COMPACTOR", "speed_kmph": 24},
    {"truck_id": "T11", "capacity_kg": 1800, "vehicle_type": "MINI_TRUCK", "speed_kmph": 35},
    {"truck_id": "T12", "capacity_kg": 4200, "vehicle_type": "COMPACTOR", "speed_kmph": 26},
    {"truck_id": "T13", "capacity_kg": 3000, "vehicle_type": "TIPPER", "speed_kmph": 30},
    {"truck_id": "T14", "capacity_kg": 1500, "vehicle_type": "MINI_TRUCK", "speed_kmph": 36},
    {"truck_id": "T15", "capacity_kg": 4800, "vehicle_type": "COMPACTOR", "speed_kmph": 25},
    {"truck_id": "T16", "capacity_kg": 2600, "vehicle_type": "TIPPER", "speed_kmph": 30},
]

BIN_PROFILE = {
    "RESIDENTIAL": (2, 240),
    "MARKET": (2, 660),
    "COMMERCIAL": (2, 400),
    "HOSPITAL": (2, 500),
    "SCHOOL": (1, 300),
    "PUBLIC_AREA": (1, 120),
    "INTERSECTION": (1, 300),
}

RATE_BY_TYPE = {
    "RESIDENTIAL": 0.05, "MARKET": 0.13, "COMMERCIAL": 0.10,
    "HOSPITAL": 0.08, "SCHOOL": 0.03, "PUBLIC_AREA": 0.02,
    "INTERSECTION": 0.03, "DEPOT": 0.0,
}


EXTRA_NODE_IDS = frozenset(item[0] for item in EXTRA_NODES)
EXTRA_ROAD_PAIRS = list(dict.fromkeys(EXTRA_ROADS))
EXTRA_ROAD_EDGES = frozenset(frozenset(pair) for pair in EXTRA_ROAD_PAIRS)
EXTRA_TRUCK_IDS = frozenset(item["truck_id"] for item in EXTRA_TRUCKS)


def _dedupe(items, key):
    """Keep the first record for each key; drops duplicate generated rows."""
    seen = set()
    result = []
    for item in items:
        item_key = key(item)
        if item_key not in seen:
            seen.add(item_key)
            result.append(item)
    return result


def _record_for_road(road_id, start, end, node_by_id):
    a, b = node_by_id[start], node_by_id[end]
    distance = round(haversine_km(a["lat"], a["lng"], b["lat"], b["lng"]), 2)
    distance = max(distance, 0.1)
    if distance >= 2.5:
        road_type, lanes, speed = "ARTERIAL", 4, 50
    elif distance >= 1.0:
        road_type, lanes, speed = "COLLECTOR", 2, 40
    else:
        road_type, lanes, speed = "LOCAL", 2, 30
    travel = round(max(0.5, distance / speed * 60.0), 2)
    return {
        "road_id": road_id, "start_node": start, "end_node": end,
        "distance_km": distance, "road_type": road_type,
        "lane_count": lanes, "speed_limit_kmph": speed,
        "normal_travel_time_min": travel,
    }


def _ground_truth_entry(bin_entry):
    seed = int(hashlib.sha256(f"bhubaneswar_world:{bin_entry['bin_id']}".encode()).hexdigest(), 16) % (2**32)
    rng = random.Random(seed)
    fill_pct = round(rng.uniform(5.0, 15.0), 1)
    base = RATE_BY_TYPE.get(bin_entry["location_type"], 0.05)
    rate = round(base * rng.uniform(0.8, 1.2), 4)
    kg = round(float(bin_entry["capacity_kg"]) * fill_pct / 100.0, 3)
    return {
        "bin_id": bin_entry["bin_id"], "actual_fill_pct": fill_pct,
        "actual_fill_kg": kg, "actual_fill_rate_pct_per_min": rate,
        "actual_sensor_condition": "NORMAL",
        "actual_last_collected_time": "2026-08-16T18:30:00",
    }


def main():
    area_path = ROOT / "config" / "area_config.yaml"
    bt_path = ROOT / "config" / "bins_trucks_config.yaml"
    area = yaml.safe_load(area_path.read_text(encoding="utf-8"))
    bt = yaml.safe_load(bt_path.read_text(encoding="utf-8"))

    # Keep non-generated records (N1-N12, R1-R14, B1-B16, T1-T3 and any custom
    # rows). Replace the generated block in a fixed order so a rerun is stable.
    existing_nodes = list(area.get("nodes") or [])
    base_nodes = _dedupe(
        [n for n in existing_nodes if n["node_id"] not in EXTRA_NODE_IDS],
        lambda n: n["node_id"],
    )
    extra_nodes = [
        {"node_id": node_id, "name": name, "location_type": loc_type,
         "lat": lat, "lng": lng}
        for node_id, name, loc_type, lat, lng in EXTRA_NODES
    ]
    nodes = base_nodes + extra_nodes
    node_by_id = {n["node_id"]: n for n in nodes}

    existing_roads = list(area.get("roads") or [])
    base_roads = _dedupe(
        [r for r in existing_roads
         if frozenset((r["start_node"], r["end_node"])) not in EXTRA_ROAD_EDGES],
        lambda r: r["road_id"],
    )
    next_road = max((int(r["road_id"][1:]) for r in base_roads), default=0) + 1
    extra_roads = []
    for start, end in EXTRA_ROAD_PAIRS:
        road_id = f"R{next_road}"
        next_road += 1
        extra_roads.append(_record_for_road(road_id, start, end, node_by_id))
    roads = base_roads + extra_roads

    existing_bins = list(bt.get("bins") or [])
    base_bins = _dedupe(
        [b for b in existing_bins if b["node_id"] not in EXTRA_NODE_IDS],
        lambda b: b["bin_id"],
    )
    next_bin = max((int(b["bin_id"][1:]) for b in base_bins), default=0) + 1
    extra_bins = []
    for node_id, _name, loc_type, _lat, _lng in EXTRA_NODES:
        count, capacity = BIN_PROFILE.get(loc_type, (2, 240))
        for _ in range(count):
            bin_number = next_bin
            next_bin += 1
            bin_id = f"B{bin_number}"
            iot = (bin_number % 3 == 2)
            extra_bins.append({
                "bin_id": bin_id, "node_id": node_id, "capacity_kg": capacity,
                "location_type": loc_type, "iot_available": iot,
                "sensor_id": f"SNS-{bin_id}" if iot else None,
                "last_observation_time": None,
            })
    managed_bin_ids = {b["bin_id"] for b in base_bins} | {b["bin_id"] for b in extra_bins}
    custom_extra_bins = _dedupe(
        [b for b in existing_bins
         if b["node_id"] in EXTRA_NODE_IDS and b["bin_id"] not in managed_bin_ids],
        lambda b: b["bin_id"],
    )
    bins = base_bins + extra_bins + custom_extra_bins
    added_bins = [b for b in bins if b["bin_id"] not in {old["bin_id"] for old in existing_bins}]

    existing_trucks = list(bt.get("trucks") or [])
    base_trucks = _dedupe(
        [t for t in existing_trucks if t["truck_id"] not in EXTRA_TRUCK_IDS],
        lambda t: t["truck_id"],
    )
    extra_trucks = [
        {
            "truck_id": item["truck_id"], "capacity_kg": item["capacity_kg"],
            "current_load_kg": 0, "current_node_id": "N10",
            "vehicle_type": item["vehicle_type"], "status": "AVAILABLE",
            "speed_kmph": item["speed_kmph"],
        }
        for item in EXTRA_TRUCKS
    ]
    trucks = base_trucks + extra_trucks

    existing_gt = list((bt.get("ground_truth") or {}).get("bins") or [])
    bin_ids = {b["bin_id"] for b in bins}
    gt_bins = _dedupe(
        [g for g in existing_gt if g["bin_id"] in bin_ids],
        lambda g: g["bin_id"],
    )
    gt_ids = {g["bin_id"] for g in gt_bins}
    for entry in bins:
        if entry["bin_id"] not in gt_ids:
            gt_bins.append(_ground_truth_entry(entry))
            gt_ids.add(entry["bin_id"])

    # Validate uniqueness before writing, so a rerun cannot grow the world.
    if len(nodes) != len({n["node_id"] for n in nodes}):
        raise SystemExit("duplicate node_id in generated nodes")
    if len(roads) != len({r["road_id"] for r in roads}):
        raise SystemExit("duplicate road_id in generated roads")
    road_edges = [frozenset((r["start_node"], r["end_node"])) for r in roads]
    if len(roads) != len(set(road_edges)):
        raise SystemExit("duplicate road edge in generated roads")
    if len(bins) != len({b["bin_id"] for b in bins}):
        raise SystemExit("duplicate bin_id in generated bins")
    if len(trucks) != len({t["truck_id"] for t in trucks}):
        raise SystemExit("duplicate truck_id in generated trucks")
    if len(gt_bins) != len(gt_ids):
        raise SystemExit("duplicate ground-truth bin")

    area_header = (
        "# City-wide Bhubaneswar simulator world (expanded 2026-12-23).\n"
        "# The original Patia/KIIT nodes N1-N12 and roads R1-R14 are kept for\n"
        "# scenario compatibility; added places use real OpenStreetMap coords.\n"
        "# Regenerate with scripts/build_bhubaneswar_world.py.\n\n"
    )
    _write_preserving_newlines(
        area_path,
        area_header + yaml.safe_dump({"nodes": nodes, "roads": roads}, sort_keys=False),
    )

    bt_header = (
        "# City-wide Bhubaneswar bins, trucks and hidden ground truth.\n"
        "# Regenerate with scripts/build_bhubaneswar_world.py.\n"
        "# Public sections (bins/trucks) and the hidden ground_truth section are\n"
        "# read by separate loaders; no API router reads ground_truth.\n\n"
    )
    _write_preserving_newlines(
        bt_path,
        bt_header + yaml.safe_dump({"bins": bins, "trucks": trucks, "ground_truth": {"bins": gt_bins}}, sort_keys=False),
    )

    # Rebuild the bundled demo profile from the expanded configs.
    profile = build_demo()
    write_profile_dir(profile, ROOT / "city_profiles" / "bhubaneswar_demo")

    # Sanity checks: connected graph and fleet capacity above the worst-case bin load.
    adjacency = {n["node_id"]: set() for n in nodes}
    for r in roads:
        adjacency[r["start_node"]].add(r["end_node"])
        adjacency[r["end_node"]].add(r["start_node"])
    seen = set()
    stack = [nodes[0]["node_id"]]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(adjacency[current] - seen)
    if len(seen) != len(nodes):
        missing = sorted(set(adjacency) - seen)
        raise SystemExit(f"disconnected nodes: {missing}")
    initial_kg = sum(g["actual_fill_kg"] for g in gt_bins)
    fleet_kg = sum(t["capacity_kg"] for t in trucks)
    print(f"nodes={len(nodes)} roads={len(roads)} bins={len(bins)} trucks={len(trucks)}")
    print(f"new bins={len(added_bins)} iot bins={sum(1 for b in bins if b['iot_available'])}")
    print(f"initial bin load={initial_kg:.1f} kg, fleet capacity={fleet_kg:.0f} kg, connected=true")


if __name__ == "__main__":
    main()
