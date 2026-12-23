"""Read-only evaluation, scenario API, controls, and dashboard coverage."""
from fastapi.testclient import TestClient
from config.settings import settings
from main import create_app

IOT_BIN_COUNT = sum(1 for b in settings.load_bins_trucks_config()["bins"] if b["iot_available"])


def test_evaluation_report_is_factual_and_read_only():
    app = create_app()
    client = TestClient(app)
    assert client.post("/simulation/tick").status_code == 200
    before = client.get("/city/state").json()
    report = client.get("/evaluation/report")
    after = client.get("/city/state").json()
    assert report.status_code == 200
    assert report.json()["tick_number"] == 1
    assert report.json()["observations"] == IOT_BIN_COUNT
    assert report.json()["commands_received"] == 0
    assert before == after


def test_scenario_control_and_dashboard_are_available():
    client = TestClient(create_app())
    definition = {"scenario": {"id": "demo"}, "scripted_events": [{
        "tick": 1, "action": "weather_change", "params": {"weather": "RAIN"}
    }]}
    assert client.post("/scenarios/load", json=definition).status_code == 200
    assert client.post("/simulation/tick").status_code == 200
    assert client.get("/scenarios/current").json()["scenario"]["id"] == "demo"
    assert client.post("/controls/event", json={"action": "block_road", "params": {"road_id": "R1"}}).status_code == 200
    assert client.get("/dashboard/").status_code == 200
