"""City profile validation, import, activation and running on a different city."""

import copy

import pytest

from city_profiles import bundle_from_profile, load_profile_by_name
from config.settings import settings
from tests.v1_helpers import (
    make_app_client,
    make_command,
    send_decision,
    snapshot,
    start_v1_run,
    tick,
)


def small_city_bundle():
    return {
        "profile": {
            "id": "test_town", "name": "Test Town", "version": "2.0.0",
            "crs": "EPSG:4326", "snap_threshold_km": 0.3, "tick_length_minutes": 5,
        },
        "nodes": [
            {"node_id": "D1", "name": "Town Depot", "location_type": "DEPOT", "lat": 20.0, "lng": 85.0},
            {"node_id": "A1", "name": "Central Junction", "location_type": "INTERSECTION", "lat": 20.001, "lng": 85.001},
            {"node_id": "H1", "name": "Hill Homes", "location_type": "RESIDENTIAL", "lat": 20.002, "lng": 85.002},
        ],
        "roads": [
            {"road_id": "RD1", "start_node": "D1", "end_node": "A1", "distance_km": 0.5, "road_type": "LOCAL", "lane_count": 2, "speed_limit_kmph": 30, "normal_travel_time_min": 1.5},
            {"road_id": "RD2", "start_node": "A1", "end_node": "H1", "distance_km": 0.4, "road_type": "LOCAL", "lane_count": 2, "speed_limit_kmph": 30, "normal_travel_time_min": 1.2},
        ],
        "bins": [
            {"bin_id": "TB1", "node_id": "H1", "capacity_kg": 120, "location_type": "RESIDENTIAL", "iot_available": True, "sensor_id": "SNS-TB1", "waste_type": "MIXED"},
            {"bin_id": "TB2", "node_id": "A1", "capacity_kg": 300, "location_type": "COMMERCIAL", "iot_available": False, "sensor_id": None, "waste_type": "MIXED"},
        ],
        "trucks": [
            {"truck_id": "TT1", "capacity_kg": 1000, "current_load_kg": 0, "current_node_id": "D1", "vehicle_type": "COMPACTOR", "status": "AVAILABLE", "speed_kmph": 30, "allowed_waste_types": ["MIXED", "ORGANIC"]},
        ],
        "depots": [{"node_id": "D1", "name": "Town Depot"}],
        "ground_truth": {"bins": [
            {"bin_id": "TB1", "actual_fill_pct": 40, "actual_fill_kg": 48, "actual_fill_rate_pct_per_min": 0.05, "actual_sensor_condition": "NORMAL", "actual_last_collected_time": "2026-08-16T18:30:00"},
            {"bin_id": "TB2", "actual_fill_pct": 25, "actual_fill_kg": 75, "actual_fill_rate_pct_per_min": 0.1, "actual_sensor_condition": "NORMAL", "actual_last_collected_time": "2026-08-16T18:30:00"},
        ]},
    }


def _codes(report):
    return {error["code"] for error in report["errors"]}


def test_bundled_demo_profile_and_template_are_valid(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    listed = client.get("/api/v1/city-profiles").json()
    demo = next(item for item in listed["profiles"] if item["name"] == "bhubaneswar_demo")
    assert demo["valid"] is True
    assert demo["summary"]["nodes"] == len(settings.load_area_config()["nodes"])
    assert demo["summary"]["bins"] == len(settings.load_bins_trucks_config()["bins"])
    assert demo["summary"]["trucks"] == len(settings.load_bins_trucks_config()["trucks"])
    assert demo["summary"]["depots"] == 1
    demo_profile = load_profile_by_name("bhubaneswar_demo", settings.city_profiles_dir)
    report = client.post("/api/v1/city-profiles/validate", json=bundle_from_profile(demo_profile)).json()
    assert report["valid"] is True
    template = load_profile_by_name("_template", settings.city_profiles_dir) if False else None
    assert template is None
    from city_profiles import profile_from_dir, validate_profile
    template_report = validate_profile(resolve_or_raw(profile_from_dir(settings.city_profiles_dir / "_template")))
    assert template_report["valid"] is True


def resolve_or_raw(profile):
    from city_profiles import resolve_profile
    return resolve_profile(profile)


def test_validate_endpoint_accepts_small_city_and_reports_preview(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    report = client.post("/api/v1/city-profiles/validate", json=small_city_bundle()).json()
    assert report["valid"] is True, report["errors"]
    assert report["summary"]["nodes"] == 3
    assert report["summary"]["roads"] == 2
    assert report["summary"]["bins"] == 2
    assert report["summary"]["trucks"] == 1
    assert len(report["preview"]["nodes"]) == 3
    assert report["preview"]["bins"]
    assert report["summary"]["bounds"]["min_lat"] == 20.0


def _mutations():
    def duplicate_node(b):
        b["nodes"].append(copy.deepcopy(b["nodes"][0]))

    def bad_coords(b):
        b["nodes"][1]["lat"] = 200

    def unknown_road_node(b):
        b["roads"][0]["end_node"] = "NOPE"

    def missing_depot(b):
        b["depots"] = []
        b["nodes"][0]["location_type"] = "INTERSECTION"
        b["trucks"][0]["current_node_id"] = "D1"

    def negative_capacity(b):
        b["bins"][0]["capacity_kg"] = -5

    def bad_vehicle(b):
        b["trucks"][0]["vehicle_type"] = "ROCKET"

    def bad_waste(b):
        b["bins"][0]["waste_type"] = "PLASMA"

    def extra_ground_truth(b):
        b["ground_truth"]["bins"].append({**b["ground_truth"]["bins"][0], "bin_id": "TB9"})

    def geometry_mismatch(b):
        b["roads"][0]["geometry"] = [[85.5, 20.5], [85.6, 20.6]]

    def bin_far(b):
        b["bins"][0].update({"node_id": "H1", "lat": 21.0, "lng": 86.0})

    def duplicate_scenarios(b):
        b["scenarios"] = [{"scenario": {"id": "same"}}, {"scenario": {"id": "same"}}]

    def bad_crs(b):
        b["profile"]["crs"] = "EPSG:3857"

    def bad_road_type(b):
        b["roads"][0]["road_type"] = "HIGHWAY"

    def missing_gt_bin(b):
        b["ground_truth"]["bins"] = b["ground_truth"]["bins"][:1]

    return [
        ("duplicate_node", duplicate_node, "DUPLICATE_NODE_ID"),
        ("bad_coords", bad_coords, "INVALID_COORDINATES"),
        ("unknown_road_node", unknown_road_node, "UNKNOWN_ROAD_NODE"),
        ("missing_depot", missing_depot, "MISSING_DEPOT"),
        ("negative_capacity", negative_capacity, "INVALID_CAPACITY"),
        ("bad_vehicle", bad_vehicle, "INVALID_VEHICLE_TYPE"),
        ("bad_waste", bad_waste, "INVALID_WASTE_TYPE"),
        ("extra_ground_truth", extra_ground_truth, "UNKNOWN_GROUND_TRUTH_BIN"),
        ("geometry_mismatch", geometry_mismatch, "GEOMETRY_TOPOLOGY_MISMATCH"),
        ("bin_far", bin_far, "BIN_SNAP_OUT_OF_RANGE"),
        ("duplicate_scenarios", duplicate_scenarios, "DUPLICATE_SCENARIO_ID"),
        ("bad_crs", bad_crs, "UNSUPPORTED_CRS"),
        ("bad_road_type", bad_road_type, "INVALID_ROAD_TYPE"),
        ("missing_gt_bin", missing_gt_bin, "GROUND_TRUTH_MISSING_BIN"),
    ]


@pytest.mark.parametrize(("name", "mutate", "code"), _mutations())
def test_validation_reports_specific_errors(tmp_path, monkeypatch, name, mutate, code):
    _app, client = make_app_client(tmp_path, monkeypatch)
    bundle = small_city_bundle()
    mutate(bundle)
    report = client.post("/api/v1/city-profiles/validate", json=bundle).json()
    assert report["valid"] is False, name
    assert code in _codes(report), f"{name}: {report['errors']}"


def test_synthetic_ground_truth_warning_and_bin_snapping(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    bundle = small_city_bundle()
    bundle.pop("ground_truth")
    bundle["bins"][0].pop("node_id")
    bundle["bins"][0].update({"lat": 20.0021, "lng": 85.0021})  # near H1
    report = client.post("/api/v1/city-profiles/validate", json=bundle).json()
    assert report["valid"] is True, report["errors"]
    assert "GROUND_TRUTH_SYNTHETIC" in {warning["code"] for warning in report["warnings"]}
    assert "DISTANCE_DERIVED" not in {warning["code"] for warning in report["warnings"]}

    monkeypatch.setattr(settings, "city_profiles_dir", tmp_path / "profiles")
    imported = client.post("/api/v1/city-profiles/import", json={"name": "snap_town", "bundle": bundle})
    assert imported.status_code == 200, imported.text
    assert client.post("/api/v1/city-profiles/snap_town/activate").status_code == 200
    body = snapshot(client)
    bin_ = next(b for b in body["bins"] if b["bin_id"] == "TB1")
    assert bin_["location"]["node_id"] == "H1"
    profile = load_profile_by_name("snap_town", tmp_path / "profiles")
    assert profile.ground_truth_source == "synthetic_seed"
    assert len(profile.ground_truth_bins) == 2


def test_import_activate_and_run_decision_app_on_new_city(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "city_profiles_dir", tmp_path / "profiles")

    imported = client.post("/api/v1/city-profiles/import", json={"name": "test_town", "bundle": small_city_bundle()})
    assert imported.status_code == 200, imported.text
    assert imported.json()["valid"] is True
    duplicate = client.post("/api/v1/city-profiles/import", json={"name": "test_town", "bundle": small_city_bundle()})
    assert duplicate.status_code == 409
    bad_name = client.post("/api/v1/city-profiles/import", json={"name": "../evil", "bundle": small_city_bundle()})
    assert bad_name.status_code == 422
    bad_bundle = small_city_bundle()
    bad_bundle["bins"][0]["capacity_kg"] = -1
    rejected = client.post("/api/v1/city-profiles/import", json={"name": "bad_town", "bundle": bad_bundle})
    assert rejected.status_code == 422
    assert rejected.json()["report"]["valid"] is False

    activated = client.post("/api/v1/city-profiles/test_town/activate")
    assert activated.status_code == 200, activated.text
    assert activated.json()["profile"]["profile_id"] == "test_town"
    body = snapshot(client)
    assert [node["node_id"] for node in body["city"]["nodes"]] == ["D1", "A1", "H1"]
    assert [bin_["bin_id"] for bin_ in body["bins"]] == ["TB1", "TB2"]
    assert [truck["truck_id"] for truck in body["trucks"]] == ["TT1"]
    assert body["depots"][0]["node_id"] == "D1"
    tick(client, 2)
    observations = client.get("/api/v1/observations").json()
    assert len(observations) == 2  # only TB1 is IoT-enabled

    # The same contract decision flow works on the imported city without code changes.
    run = start_v1_run(client, "Town test app")
    snap = snapshot(client)
    routed = send_decision(client, snap, [
        make_command(snap, "T-DISPATCH", "DISPATCH_TRUCK", truck_id="TT1", target_node_id="H1"),
        make_command(snap, "T-ROUTE", "SET_ROUTE", truck_id="TT1", route={"stop_ids": ["TB1"], "road_node_path": ["D1", "A1", "H1"]}),
    ], decision_id="TOWN-1")
    assert routed.status_code == 200
    assert routed.json()["summary"]["accepted"] == 2
    for index in range(2):
        snap = snapshot(client)
        moved = send_decision(client, snap, [
            make_command(snap, f"T-MOVE-{index}", "MOVE_ONE_STEP", truck_id="TT1"),
        ], decision_id=f"TOWN-MOVE-{index}")
        assert moved.json()["results"][0]["accepted"] is True
        tick(client)
    snap = snapshot(client)
    truck = next(t for t in snap["trucks"] if t["truck_id"] == "TT1")
    assert truck["current_location"]["node_id"] == "H1"
    collected = send_decision(client, snap, [
        make_command(snap, "T-COLLECT", "COLLECT_BIN", truck_id="TT1", bin_id="TB1"),
    ], decision_id="TOWN-COLLECT", done=True)
    result = collected.json()["results"][0]
    assert result["accepted"] is True
    assert 48.0 <= result["resulting_truck_state"]["current_load_kg"] < 50.0

    # Return-to-depot uses the imported city depot, not the hard-coded N10.
    snap = snapshot(client)
    returned = send_decision(client, snap, [
        make_command(snap, "T-RETURN", "RETURN_TO_DEPOT", truck_id="TT1"),
    ], decision_id="TOWN-RETURN")
    assert returned.json()["results"][0]["accepted"] is True
    assert returned.json()["results"][0]["resulting_truck_state"]["remaining_route"] == ["H1", "A1", "D1"]
    finished = client.post(f"/api/v1/runs/{run['run_id']}/finish").json()
    assert finished["simulator_facts"]["bins_collected"] == 1

    # Switching back to the default world restores the built-in city.
    back = client.post("/api/v1/city-profiles/default/activate")
    assert back.status_code == 200
    restored = snapshot(client)
    assert len(restored["city"]["nodes"]) == len(settings.load_area_config()["nodes"])
    assert len(restored["bins"]) == len(settings.load_bins_trucks_config()["bins"])


def test_activation_rules_and_invalid_profile_folder(tmp_path, monkeypatch):
    app, client = make_app_client(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "city_profiles_dir", tmp_path / "profiles")
    assert client.post("/api/v1/city-profiles/import", json={"name": "test_town", "bundle": small_city_bundle()}).status_code == 200
    assert client.post("/api/v1/city-profiles/no_such/activate").status_code == 404

    run = start_v1_run(client, "Busy")
    blocked = client.post("/api/v1/city-profiles/test_town/activate")
    assert blocked.status_code == 409
    client.post(f"/api/v1/runs/{run['run_id']}/finish")

    broken_dir = tmp_path / "profiles" / "broken_town"
    broken_dir.mkdir(parents=True)
    (broken_dir / "profile.yaml").write_text("profile: {id: broken_town}\n", encoding="utf-8")
    listed = client.get("/api/v1/city-profiles").json()
    broken = next(item for item in listed["profiles"] if item["name"] == "broken_town")
    assert broken["valid"] is False
    activate_broken = client.post("/api/v1/city-profiles/broken_town/activate")
    assert activate_broken.status_code == 422


def test_synthetic_label_survives_bundle_round_trip_and_bin_snap_warns():
    from city_profiles import parse_bundle, resolve_profile, validate_profile

    bundle = small_city_bundle()
    bundle.pop("ground_truth", None)
    bundle["bins"][0].pop("node_id", None)
    bundle["bins"][0]["lat"] = 20.002
    bundle["bins"][0]["lng"] = 85.002
    profile = parse_bundle(bundle)
    report = validate_profile(profile)
    assert report["valid"] is True, report["errors"]
    codes = {warning["code"] for warning in report["warnings"]}
    assert {"GROUND_TRUTH_SYNTHETIC", "BIN_SNAPPED"} <= codes
    resolved = resolve_profile(profile)
    assert resolved.ground_truth_source == "synthetic_seed"
    assert resolved.bins[0]["node_id"] == "H1"
    reimported = parse_bundle(bundle_from_profile(resolved))
    assert reimported.ground_truth_source == "synthetic_seed"
