"""
Phase 2 test suite.

Covers /bins, /trucks, the ground-truth store in isolation (never via
HTTP), the architectural import-isolation guarantee, node-reference
validity, and a regression check that Phase 1 endpoints are unaffected.

This file is a sibling to tests/test_phase1.py, which is NOT modified.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from config.settings import settings  # noqa: E402
from ground_truth.ground_truth_store import GroundTruthStore  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)

_AREA = settings.load_area_config()
_BT = settings.load_bins_trucks_config()
EXPECTED_BIN_COUNT = len(_BT["bins"])
EXPECTED_TRUCK_COUNT = len(_BT["trucks"])
EXPECTED_IOT_BIN_COUNT = sum(1 for b in _BT["bins"] if b["iot_available"])
EXPECTED_NON_IOT_BIN_COUNT = EXPECTED_BIN_COUNT - EXPECTED_IOT_BIN_COUNT

EXPECTED_BIN_FIELDS = {
    "bin_id",
    "location",
    "capacity_kg",
    "location_type",
    "iot_available",
    "sensor_id",
    "last_observation_time",
}

EXPECTED_TRUCK_FIELDS = {
    "truck_id",
    "capacity_kg",
    "current_load_kg",
    "current_location",
    "vehicle_type",
    "status",
    "speed_kmph",
}

FORBIDDEN_TERMS = [
    "confidence",
    "estimated_fill",
    "predicted_fill",
    "risk",
    "priority",
    "candidate",
    "assigned_truck",
    "optimized_route",
    "reroute_recommended",
]

GROUND_TRUTH_TERMS = [
    "actual_fill",
    "actual_fill_pct",
    "actual_fill_kg",
    "actual_fill_rate",
    "actual_sensor_condition",
    "actual_last_collected_time",
]


# ---------------------------------------------------------------------------
# /bins
# ---------------------------------------------------------------------------


def test_bins_endpoint_status_ok():
    resp = client.get("/bins")
    assert resp.status_code == 200


def test_bins_count_matches_seed_data():
    body = client.get("/bins").json()
    assert len(body) == EXPECTED_BIN_COUNT


def test_bin_response_shape():
    body = client.get("/bins").json()
    for bin_entry in body:
        assert set(bin_entry.keys()) == EXPECTED_BIN_FIELDS


def test_bins_reference_valid_nodes():
    city_state = client.get("/city/state").json()
    valid_node_ids = {n["node_id"] for n in city_state["nodes"]}

    bins = client.get("/bins").json()
    for bin_entry in bins:
        assert bin_entry["location"]["node_id"] in valid_node_ids


def test_bins_last_observation_time_is_null():
    body = client.get("/bins").json()
    for bin_entry in body:
        assert bin_entry["last_observation_time"] is None


def test_bins_iot_split_is_meaningful():
    body = client.get("/bins").json()
    iot_count = sum(1 for b in body if b["iot_available"] is True)
    non_iot_count = sum(1 for b in body if b["iot_available"] is False)
    assert iot_count == EXPECTED_IOT_BIN_COUNT
    assert non_iot_count == EXPECTED_NON_IOT_BIN_COUNT


def test_non_iot_bins_have_no_sensor_id():
    body = client.get("/bins").json()
    for bin_entry in body:
        if not bin_entry["iot_available"]:
            assert bin_entry["sensor_id"] is None


def test_iot_bins_have_sensor_id():
    body = client.get("/bins").json()
    for bin_entry in body:
        if bin_entry["iot_available"]:
            assert bin_entry["sensor_id"] is not None


def test_no_ground_truth_fields_in_bin_response():
    body_text = client.get("/bins").text.lower()
    for term in GROUND_TRUTH_TERMS:
        assert term not in body_text, (
            f"Ground truth term '{term}' leaked into /bins response"
        )


def test_no_forbidden_intelligence_fields_in_bin_response():
    body_text = client.get("/bins").text.lower()
    for term in FORBIDDEN_TERMS:
        assert term not in body_text, (
            f"Forbidden intelligence-layer term '{term}' leaked into /bins response"
        )


# ---------------------------------------------------------------------------
# /trucks
# ---------------------------------------------------------------------------


def test_trucks_endpoint_status_ok():
    resp = client.get("/trucks")
    assert resp.status_code == 200


def test_trucks_count_matches_seed_data():
    body = client.get("/trucks").json()
    assert len(body) == EXPECTED_TRUCK_COUNT


def test_truck_response_shape():
    body = client.get("/trucks").json()
    for truck_entry in body:
        assert set(truck_entry.keys()) == EXPECTED_TRUCK_FIELDS


def test_trucks_reference_valid_nodes():
    city_state = client.get("/city/state").json()
    valid_node_ids = {n["node_id"] for n in city_state["nodes"]}

    trucks = client.get("/trucks").json()
    for truck_entry in trucks:
        assert truck_entry["current_location"]["node_id"] in valid_node_ids


def test_all_trucks_start_at_depot_available_zero_load():
    body = client.get("/trucks").json()
    for truck_entry in body:
        assert truck_entry["current_location"]["node_id"] == "N10"
        assert truck_entry["status"] == "AVAILABLE"
        assert truck_entry["current_load_kg"] == 0


def test_no_forbidden_intelligence_fields_in_truck_response():
    body_text = client.get("/trucks").text.lower()
    for term in FORBIDDEN_TERMS:
        assert term not in body_text, (
            f"Forbidden intelligence-layer term '{term}' leaked into /trucks response"
        )


# ---------------------------------------------------------------------------
# Ground truth isolation
# ---------------------------------------------------------------------------


FORBIDDEN_IMPORT_PATTERNS = ["import ground_truth", "from ground_truth"]
# Note: this checks for actual import statements, not mere mention of the
# word "ground_truth" -- both routers' docstrings legitimately reference
# the package by name in prose while explaining the isolation guarantee,
# so a naive "is the substring present anywhere" check would false-positive
# on the documentation itself. What must never be present is an import.


def test_ground_truth_store_not_imported_by_bins_router():
    router_source = Path("api/routers/bins_router.py").read_text()
    for pattern in FORBIDDEN_IMPORT_PATTERNS:
        assert pattern not in router_source, (
            f"bins_router.py contains a forbidden import pattern: '{pattern}'"
        )


def test_ground_truth_store_not_imported_by_trucks_router():
    router_source = Path("api/routers/trucks_router.py").read_text()
    for pattern in FORBIDDEN_IMPORT_PATTERNS:
        assert pattern not in router_source, (
            f"trucks_router.py contains a forbidden import pattern: '{pattern}'"
        )


def test_ground_truth_store_seeded_correctly():
    """Exercises GroundTruthStore directly, never through the HTTP API."""
    config = settings.load_bins_trucks_config()
    store = GroundTruthStore.from_config(config)

    records = store.list_bin_ground_truth()
    assert len(records) == EXPECTED_BIN_COUNT

    for record in records:
        assert 0 <= record.actual_fill_pct <= 100
        assert record.actual_fill_kg >= 0
        assert record.actual_fill_rate_pct_per_min >= 0
        assert record.actual_sensor_condition == "NORMAL"


def test_ground_truth_bin_ids_match_public_bin_ids():
    """Every public bin has a corresponding ground-truth record, and
    vice versa -- checked via two independently-loaded objects, not by
    reusing app.state."""
    config = settings.load_bins_trucks_config()
    store = GroundTruthStore.from_config(config)

    public_bin_ids = {entry["bin_id"] for entry in config["bins"]}
    ground_truth_bin_ids = {r.bin_id for r in store.list_bin_ground_truth()}

    assert public_bin_ids == ground_truth_bin_ids


# ---------------------------------------------------------------------------
# Phase 1 regression check (does not modify test_phase1.py; re-verifies the
# same facts through this file too, as a safety net specific to Phase 2's
# wiring changes in main.py / settings.py)
# ---------------------------------------------------------------------------


def test_phase1_endpoints_unaffected_by_phase2_wiring():
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    city_state = client.get("/city/state")
    assert city_state.status_code == 200
    body = city_state.json()
    assert len(body["nodes"]) == len(_AREA["nodes"])
    assert len(body["roads"]) == len(_AREA["roads"])
    assert body["clock"]["day_of_week"] == "MONDAY"
    assert body["clock"]["season"] == "MONSOON"
