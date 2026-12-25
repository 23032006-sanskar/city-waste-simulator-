"""Targeted regression tests for final audit hardening (security, profiles, metrics, concurrency)."""

import copy
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from adapters.base import AdapterError
from adapters.generic_rest import GenericRestAdapter
from benchmark import run_store
from benchmark.run_store import RunStore
from city_profiles import parse_bundle, resolve_profile, validate_profile
from city_profiles.profile import load_profile_by_name
from security.outbound import OutboundUrlError, validate_decision_url
from config.settings import settings
from domain.enums import RoadStatus
from tests.v1_helpers import (
    make_app_client,
    make_command,
    send_decision,
    snapshot,
    start_v1_run,
    tick,
    walk_t1_to_b1,
)


def _tiny_bundle():
    return {
        "profile": {
            "id": "audit_town", "name": "Audit Town", "version": "1.0.0",
            "crs": "EPSG:4326", "snap_threshold_km": 0.5, "tick_length_minutes": 5,
        },
        "nodes": [
            {"node_id": "D1", "name": "Depot", "location_type": "DEPOT", "lat": 20.0, "lng": 85.0},
            {"node_id": "A1", "name": "Junction", "location_type": "INTERSECTION", "lat": 20.002, "lng": 85.002},
            {"node_id": "H1", "name": "Homes", "location_type": "RESIDENTIAL", "lat": 20.004, "lng": 85.004},
        ],
        "roads": [
            {
                "road_id": "RD1", "start_node": "D1", "end_node": "A1",
                "distance_km": None, "road_type": "LOCAL", "lane_count": 2,
                "speed_limit_kmph": 30, "normal_travel_time_min": None, "one_way": True,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[85.0, 20.0], [85.001, 20.0015], [85.002, 20.002]],
                },
            },
            {
                "road_id": "RD2", "start_node": "A1", "end_node": "H1",
                "distance_km": None, "road_type": "LOCAL", "lane_count": 2,
                "speed_limit_kmph": 30, "normal_travel_time_min": None,
                "geometry": {
                    "type": "MultiLineString",
                    "coordinates": [
                        [[85.002, 20.002], [85.0025, 20.0025]],
                        [[85.0025, 20.0025], [85.0035, 20.0035], [85.004, 20.004]],
                    ],
                },
            },
        ],
        "bins": [
            {"bin_id": "TB1", "node_id": "H1", "capacity_kg": 120, "location_type": "RESIDENTIAL",
             "iot_available": True, "sensor_id": "SNS-TB1", "waste_type": "MIXED"},
        ],
        "trucks": [
            {"truck_id": "TT1", "capacity_kg": 500, "current_load_kg": 0, "current_node_id": "D1",
             "vehicle_type": "COMPACTOR", "status": "AVAILABLE", "speed_kmph": 30},
        ],
        "depots": [{"node_id": "D1", "name": "Depot"}],
        "ground_truth": {"bins": [
            {"bin_id": "TB1", "actual_fill_pct": 40, "actual_fill_kg": 48,
             "actual_fill_rate_pct_per_min": 0.05, "actual_sensor_condition": "NORMAL",
             "actual_last_collected_time": "2026-08-16T18:30:00"},
        ]},
    }


def test_multilinestring_is_preserved_and_geometry_length_is_used():
    # GeoJSON-style geometry input for the FeatureCollection path.
    bundle = _tiny_bundle()
    original_roads = bundle["roads"]
    bundle["roads"] = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature", "id": "RD1",
                "properties": {"road_id": "RD1", "start_node": "D1", "end_node": "A1",
                               "road_type": "LOCAL", "lane_count": 2, "speed_limit_kmph": 30,
                               "distance_km": None, "one_way": True},
                "geometry": original_roads[0]["geometry"],
            },
            {
                "type": "Feature", "id": "RD2",
                "properties": {"road_id": "RD2", "start_node": "A1", "end_node": "H1",
                               "road_type": "LOCAL", "lane_count": 2, "speed_limit_kmph": 30,
                               "distance_km": None},
                "geometry": original_roads[1]["geometry"],
            },
        ],
    }
    profile = parse_bundle(bundle)
    assert profile.roads[1]["geometry"] == original_roads[1]["geometry"]["coordinates"]
    report = validate_profile(profile)
    assert report["valid"] is True, report["errors"]
    codes = {warning["code"] for warning in report["warnings"]}
    assert "DISTANCE_FROM_GEOMETRY" in codes
    assert "DISCONNECTED_ROAD_NETWORK" not in codes
    resolved = resolve_profile(copy.deepcopy(profile))
    # Geometry lines include intermediate points, so length is greater than node-to-node chord.
    assert resolved.roads[0]["distance_source"] == "geometry_estimate"
    assert resolved.roads[0]["distance_km"] > 0.2
    assert resolved.roads[1]["distance_km"] > 0.3


def test_invalid_and_unsupported_road_geometry_is_rejected():
    for geometry in (
        {"type": "LineString", "coordinates": [[185.0, 20.0], [85.1, 20.1]]},
        {"type": "MultiLineString", "coordinates": [[[85.0, 20.0]], [[85.0, 20.0], [85.1, 20.1]]]},
        {"type": "LineString", "coordinates": [[85.0, "bad"], [85.1, 20.1]]},
    ):
        bundle = _tiny_bundle()
        bundle["roads"][0]["geometry"] = geometry
        profile = parse_bundle(bundle)
        report = validate_profile(profile)
        assert report["valid"] is False
        assert "INVALID_GEOMETRY" in {error["code"] for error in report["errors"]}

    for unsupported in (
        {"type": "Polygon", "coordinates": [[[85.0, 20.0], [85.1, 20.0], [85.1, 20.1], [85.0, 20.0]]]},
        {"type": "Point", "coordinates": [85.0, 20.0]},
    ):
        bundle = _tiny_bundle()
        bundle["roads"][0]["geometry"] = unsupported
        with pytest.raises(ValueError, match="unsupported geometry"):
            parse_bundle(bundle)


def test_disconnected_network_warning_and_malformed_profile_rejected(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    bundle = _tiny_bundle()
    bundle["nodes"].append({"node_id": "X1", "name": "Island", "location_type": "RESIDENTIAL", "lat": 20.02, "lng": 85.02})
    report = client.post("/api/v1/city-profiles/validate", json=bundle).json()
    assert report["valid"] is True, report["errors"]
    assert "DISCONNECTED_ROAD_NETWORK" in {w["code"] for w in report["warnings"]}

    malformed = client.post("/api/v1/city-profiles/validate", json={"profile": "not-an-object", "nodes": "bad", "roads": [None, 4]})
    assert malformed.status_code == 200
    assert malformed.json()["valid"] is False

    bundle_nan = _tiny_bundle()
    bundle_nan["profile"]["tick_length_minutes"] = 5.5
    bundle_nan["roads"][0].pop("geometry")
    nan_report = client.post("/api/v1/city-profiles/validate", content=json.dumps(bundle_nan), headers={"Content-Type": "application/json"}).json()
    assert nan_report["valid"] is False
    assert "INVALID_TICK_LENGTH" in {error["code"] for error in nan_report["errors"]}

    bad_polygon = _tiny_bundle()
    bad_polygon["roads"][0]["geometry"] = {"type": "Polygon", "coordinates": []}
    rejected = client.post("/api/v1/city-profiles/validate", json=bad_polygon)
    assert rejected.status_code == 422
    assert "unsupported geometry" in rejected.json()["detail"]


def test_imported_profile_preserves_one_way_and_geometry(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "city_profiles_dir", tmp_path / "profiles")
    bundle = _tiny_bundle()
    # Make RD1 one-way A1 -> D1 so the truck at D1 is on the wrong-way edge.
    road = bundle["roads"][0]
    road["start_node"], road["end_node"] = "A1", "D1"
    road["geometry"]["coordinates"] = list(reversed(road["geometry"]["coordinates"]))
    imported = client.post("/api/v1/city-profiles/import", json={"name": "audit_town", "bundle": bundle})
    assert imported.status_code == 200, imported.text
    assert client.post("/api/v1/city-profiles/audit_town/activate").status_code == 200
    run = start_v1_run(client, "One-way town")
    snap = snapshot(client)
    road_out = next(r for r in snap["city"]["roads"] if r["road_id"] == "RD1")
    assert road_out["one_way"] is True
    assert road_out["distance_source"] == "geometry_estimate"
    assert road_out["geometry"] and len(road_out["geometry"]) == 1
    wrong = send_decision(client, snap, [
        make_command(snap, "A-WRONG", "SET_ROUTE", truck_id="TT1",
                     route={"stop_ids": [], "road_node_path": ["D1", "A1"]}),
    ], decision_id="A-DEC-1")
    assert wrong.json()["results"][0]["reason_code"] == "WRONG_WAY"
    client.post(f"/api/v1/runs/{run['run_id']}/finish")


def test_stale_world_version_is_rejected_even_within_same_tick(tmp_path, monkeypatch):
    _app, client, _run = None, None, None
    from tests.contract.test_commands_contract import _setup
    _app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    first = send_decision(client, snap, [
        make_command(snap, "V-1", "DISPATCH_TRUCK", target_node_id="N4"),
    ], decision_id="V-DEC-1")
    assert first.status_code == 200
    stale = send_decision(client, snap, [
        make_command(snap, "V-2", "DISPATCH_TRUCK", target_node_id="N4"),
    ], decision_id="V-DEC-2")
    assert stale.status_code == 409
    assert stale.json()["reason_code"] == "STALE_WORLD_VERSION"


def test_move_events_carry_road_distance_and_travel_time(tmp_path, monkeypatch):
    _app, client, _run = None, None, None
    from tests.contract.test_commands_contract import _setup
    _app, client, _run = _setup(tmp_path, monkeypatch)
    walk_t1_to_b1(client)
    events = [e for e in client.get("/api/v1/events").json() if e["event_type"] == "COMMAND_EXECUTED"]
    moves = [e for e in events if e["raw_data"].get("command_type") == "MOVE_ONE_STEP"]
    assert moves
    assert all("road_id" in e["raw_data"] and "distance_km" in e["raw_data"] for e in moves)
    assert all("travel_time_min" in e["raw_data"] for e in moves)


def test_v1_simulator_facts_include_travel_and_estimate_metrics(tmp_path, monkeypatch):
    _app, client, _run = None, None, None
    from tests.contract.test_commands_contract import _setup
    _app, client, _run = _setup(tmp_path, monkeypatch)
    walk_t1_to_b1(client)
    snap = snapshot(client)
    result = send_decision(client, snap, [
        make_command(snap, "M-COLLECT", "COLLECT_BIN", bin_id="B1"),
    ], decision_id="M-DEC")
    assert result.json()["results"][0]["accepted"] is True
    finished = client.post(f"/api/v1/runs/{_run['run_id']}/finish").json()
    facts = finished["simulator_facts"]
    assert facts["moves_executed"] >= 5
    assert facts["travel_distance_km"] > 0
    assert facts["travel_time_min"] > 0
    assert facts["estimated_fuel_litres"] > 0
    assert facts["estimated_fuel_cost_inr"] > 0
    assert facts["estimate_assumptions"]["fuel_price_inr_per_litre"] == 100.0
    assert facts["sim_minutes_elapsed"] == facts["sim_ticks_advanced"] * _app.state.tick_length_minutes
    evaluator = finished["evaluator_metrics"]
    assert "overflow_incidents" in evaluator
    # The default world has configured faulty sensors (B7, B14).
    assert evaluator["sensor_fault_bins_total"] >= 2


def test_run_store_is_atomic_and_thread_safe(tmp_path):
    path = tmp_path / "runs.json"
    store = RunStore(path)

    def add_one(index):
        run_id = f"RUN-{index:06d}"
        store.add({"run_id": run_id, "status": "finished", "value": index})
        return run_id

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(add_one, range(1, 41)))
    assert len(store.list()) == 40
    assert set(ids) == {run["run_id"] for run in store.list()}
    reloaded = RunStore(path)
    assert len(reloaded.list()) == 40

    # A corrupt file is preserved for inspection, not overwritten silently.
    path.write_text("{not valid json", encoding="utf-8")
    recovered = RunStore(path)
    assert recovered.list() == []
    assert path.with_name(path.name + ".corrupt").is_file()


def test_corrupt_runs_file_does_not_break_startup(tmp_path, monkeypatch):
    runs_file = tmp_path / "runs.json"
    runs_file.write_text("not json at all", encoding="utf-8")
    monkeypatch.setattr(run_store, "RUNS_FILE", runs_file)
    from main import create_app
    from fastapi.testclient import TestClient
    app = create_app()
    client = TestClient(app)
    assert client.get("/api/v1/runs").status_code == 200
    assert runs_file.with_name("runs.json.corrupt").is_file()


def test_concurrent_ticks_are_serialized(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    errors = []

    def worker():
        try:
            for _ in range(5):
                response = client.post("/api/v1/simulation/tick")
                assert response.status_code == 200
        except Exception as error:  # pragma: no cover - surfaced below
            errors.append(error)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    snap = snapshot(client)
    assert snap["tick"] == 30
    assert snap["world_version"] >= 30


def test_body_size_limit_returns_413(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "max_request_bytes", 100_000)
    _app, client = make_app_client(tmp_path, monkeypatch)
    huge = {"name": "big", "definition": {"scenario": {"id": "big"}, "scripted_events": [], "padding": "x" * 120_000}}
    response = client.post("/scenarios/library", json=huge)
    assert response.status_code == 413


def test_combined_disturbance_plan_is_deterministic_and_valid(tmp_path, monkeypatch):
    actions = [
        {"tick": 1, "action": "weather_change", "params": {"weather": "HEAVY_RAIN"}},
        {"tick": 1, "action": "traffic_change", "params": {"road_id": "R6", "traffic_state": "JAM", "current_travel_time_min": 12.0}},
        {"tick": 1, "action": "block_road", "params": {"road_id": "R14", "reason": "WATERLOGGING"}},
        {"tick": 1, "action": "accident", "params": {"road_id": "R13", "description": "HOSPITAL_ACCESS"}},
        {"tick": 1, "action": "sensor_condition", "params": {"bin_id": "B1", "condition": "STUCK"}},
        {"tick": 1, "action": "bin_waste_dump", "params": {"bin_id": "B2", "added_kg": 80, "reason": "FESTIVAL"}},
        {"tick": 1, "action": "generation_multiplier", "params": {"multiplier": 2.0, "location_type": "MARKET"}},
        {"tick": 1, "action": "truck_breakdown", "params": {"truck_id": "T1", "reason": "ENGINE"}},
        {"tick": 1, "action": "depot_status", "params": {"status": "CLOSED", "reason": "CLEANING"}},
    ]
    results = []
    for name in ("a", "b"):
        _app, client = make_app_client(tmp_path / name, monkeypatch)
        loaded = client.post("/scenarios/load", json={"scenario": {"id": "combined"}, "scripted_events": actions})
        assert loaded.status_code == 200
        tick(client, 3)
        results.append((client.get("/api/v1/events").json(), snapshot(client)))
    assert results[0][0] == results[1][0]
    assert results[0][1]["observations"] == results[1][1]["observations"]
    events = {event["event_type"] for event in results[0][0]}
    assert {"WEATHER_CHANGED", "TRAFFIC_CHANGED", "ROAD_BLOCKED", "ACCIDENT", "BIN_WASTE_DUMPED", "GENERATION_CHANGED", "TRUCK_BREAKDOWN", "DEPOT_STATUS_CHANGED"} <= events
    snap = results[0][1]
    assert next(t for t in snap["trucks"] if t["truck_id"] == "T1")["status"] == "BROKEN"
    assert snap["depots"][0]["status"] == "CLOSED"
    assert next(r for r in snap["city"]["roads"] if r["road_id"] == "R14")["road_status"] == "BLOCKED"
    text = json.dumps(snap).lower()
    for term in ("actual_fill", "actual_sensor_condition", "ground_truth", "future_events"):
        assert term not in text


def test_outbound_url_validation_handles_malformed_urls_and_adapter_limits():
    for bad in (
        "http://[::1",
        "http://example.com:99999",
        "ftp://example.com/decide",
        "http://user:pass@example.com/decide",
    ):
        with pytest.raises(OutboundUrlError):
            validate_decision_url(bad)
    with pytest.raises(AdapterError):
        GenericRestAdapter("http://[::1")
    with pytest.raises(AdapterError):
        GenericRestAdapter("http://127.0.0.1:9/decide", timeout=True)
    with pytest.raises(AdapterError):
        GenericRestAdapter("http://127.0.0.1:9/decide", max_response_bytes="bad")


def test_profile_parser_handles_bad_sensor_condition_and_bad_directory_meta(tmp_path, monkeypatch):
    bundle = _tiny_bundle()
    bundle["ground_truth"]["bins"][0]["actual_sensor_condition"] = "BROKEN"
    report = validate_profile(parse_bundle(bundle))
    assert report["valid"] is False
    assert "INVALID_GROUND_TRUTH_VALUE" in {error["code"] for error in report["errors"]}

    _app, client = make_app_client(tmp_path, monkeypatch)
    broken = settings.city_profiles_dir / "broken"
    broken.mkdir(parents=True, exist_ok=True)
    (broken / "profile.yaml").write_text("profile: [1, 2]\n", encoding="utf-8")
    listed = client.get("/api/v1/city-profiles")
    assert listed.status_code == 200
    broken_item = next(item for item in listed.json()["profiles"] if item["name"] == "broken")
    assert broken_item["valid"] is False
    activated = client.post("/api/v1/city-profiles/broken/activate")
    assert activated.status_code == 422


def test_run_store_ids_are_not_reused_and_non_object_file_is_backed_up(tmp_path):
    path = tmp_path / "runs.json"
    store = RunStore(path)
    first = store.next_id()
    assert first == "RUN-000001"
    store.add({"run_id": first, "status": "finished"})
    assert store.delete(first) is True
    second = store.next_id()
    assert second == "RUN-000002"
    store.add({"run_id": second, "status": "finished"})
    reloaded = RunStore(path)
    assert reloaded.next_id() == "RUN-000003"

    other = tmp_path / "runs_list.json"
    other.write_text("[]", encoding="utf-8")
    recovered = RunStore(other)
    assert recovered.list() == []
    assert other.with_name(other.name + ".corrupt").is_file()


def test_builtin_demo_profile_keeps_configured_distance_label():
    profiles_dir = Path(__file__).resolve().parents[1] / "city_profiles"
    profile = load_profile_by_name("bhubaneswar_demo", profiles_dir)
    resolved = resolve_profile(profile)
    assert resolved.roads
    assert all(
        road["distance_source"] == "configured"
        for road in resolved.roads
        if road.get("distance_km") is not None
    )


def test_zip_skips_copy_files_and_secrets(tmp_path):
    from scripts import make_source_zip

    assert make_source_zip._skip(Path("requirements - Copy.txt")) is True
    assert make_source_zip._skip(Path(".venv - Copy/Lib/site.py")) is True
    assert make_source_zip._skip(Path(".env.local")) is True
    assert make_source_zip._skip(Path(".env.example")) is False
    assert make_source_zip._skip(Path("benchmark/runs.json")) is True
    assert make_source_zip._skip(Path("city_profiles/bhubaneswar_demo/roads.geojson")) is False
    assert make_source_zip._skip(Path("city_profiles/imported_city/profile.yaml")) is True
