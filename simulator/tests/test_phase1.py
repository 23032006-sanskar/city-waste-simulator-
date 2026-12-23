import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from config.settings import settings  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)
AREA_CONFIG = settings.load_area_config()


def test_health_ok():
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "simulator"
    assert "timestamp" in body


def test_city_state_status_ok():
    resp = client.get("/city/state")
    assert resp.status_code == 200


def test_city_state_has_nodes_and_roads():
    body = client.get("/city/state").json()
    assert len(body["nodes"]) == len(AREA_CONFIG["nodes"])
    assert len(body["roads"]) == len(AREA_CONFIG["roads"])


def test_city_state_node_shape():
    body = client.get("/city/state").json()
    node = body["nodes"][0]
    for field in ("node_id", "name", "location_type", "lat", "lng"):
        assert field in node


def test_city_state_road_shape():
    body = client.get("/city/state").json()
    road = body["roads"][0]
    for field in (
        "road_id", "start_node", "end_node", "distance_km", "road_type",
        "lane_count", "speed_limit_kmph", "normal_travel_time_min",
        "current_travel_time_min", "traffic_state", "road_status",
    ):
        assert field in road


def test_roads_reference_only_existing_nodes():
    body = client.get("/city/state").json()
    node_ids = {n["node_id"] for n in body["nodes"]}
    for road in body["roads"]:
        assert road["start_node"] in node_ids
        assert road["end_node"] in node_ids


def test_road_current_travel_time_starts_equal_to_normal():
    body = client.get("/city/state").json()
    for road in body["roads"]:
        assert road["current_travel_time_min"] == road["normal_travel_time_min"]
        assert road["traffic_state"] == "LOW"
        assert road["road_status"] == "OPEN"


def test_clock_fields_well_formed():
    clock = client.get("/city/state").json()["clock"]
    assert clock["day_of_week"] in {
        "MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY",
        "FRIDAY", "SATURDAY", "SUNDAY",
    }
    assert clock["season"] in {"SUMMER", "MONSOON", "WINTER", "SPRING"}
    assert isinstance(clock["tick_number"], int)
    assert "sim_datetime" in clock


def test_clock_does_not_auto_advance_between_reads():
    tick_1 = client.get("/city/state").json()["clock"]["tick_number"]
    tick_2 = client.get("/city/state").json()["clock"]["tick_number"]
    assert tick_1 == tick_2 == 0


def test_no_forbidden_intelligence_fields_leak_into_response():
    forbidden_terms = [
        "confidence", "estimated_fill", "predicted_fill", "risk",
        "priority", "candidate", "assigned_truck", "optimized_route",
        "reroute_recommended",
    ]
    body_text = client.get("/city/state").text.lower()
    for term in forbidden_terms:
        assert term not in body_text, (
            f"Forbidden intelligence-layer term '{term}' leaked into a "
            f"simulator response -- violates design doc Rule 1."
        )
