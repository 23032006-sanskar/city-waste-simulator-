"""Contract schemas are generated from the Pydantic models and are in sync."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from api.schemas.v1_schemas import (
    CONTRACT_VERSION,
    ContractCommand,
    DecisionResponse,
    DecisionResultEnvelope,
    PublicWorldSnapshot,
    ScenarioDocument,
    SnapshotEvent,
)
from scripts.export_contract_schemas import SCHEMA_FILES, schema_text
from tests.v1_helpers import make_app_client, make_decision, snapshot

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"


def test_contract_version_file_matches_models():
    assert (CONTRACTS / "VERSION").read_text(encoding="utf-8").strip() == CONTRACT_VERSION
    assert CONTRACT_VERSION == "1.0"


def test_contract_schema_files_match_generated_schemas():
    for filename, model in SCHEMA_FILES.items():
        on_disk = json.loads((CONTRACTS / filename).read_text(encoding="utf-8"))
        generated = json.loads(schema_text(model))
        assert on_disk == generated, f"contracts/{filename} is stale; run scripts/export_contract_schemas.py"


def test_required_contract_files_exist():
    for name in [
        "README.md", "VERSION", "public-world.schema.json", "decision-response.schema.json",
        "command.schema.json", "command-result.schema.json", "event.schema.json",
        "scenario.schema.json", "openapi-integration.yaml",
    ]:
        assert (CONTRACTS / name).is_file(), name


def test_snapshot_response_matches_contract_model(tmp_path, monkeypatch):
    _, client = make_app_client(tmp_path, monkeypatch)
    body = snapshot(client)
    model = PublicWorldSnapshot.model_validate(body)
    assert model.contract_version == "1.0"
    assert model.tick == 0
    assert model.sim_time.endswith("+05:30")


def test_sample_decision_response_matches_contract_model(tmp_path, monkeypatch):
    _, client = make_app_client(tmp_path, monkeypatch)
    snap = snapshot(client)
    client.post("/api/v1/runs", json={"system_name": "Schema team"})
    snap = snapshot(client)
    decision = make_decision(snap, [
        {
            "command_id": "CMD-0001", "type": "DISPATCH_TRUCK", "run_id": snap["run_id"],
            "decision_id": "DEC-1", "truck_id": "T1", "target_node_id": "N4",
            "expected_route_version": 0, "issued_at_sim_time": snap["sim_time"],
            "idempotency_key": "KEY-1",
        }
    ])
    model = DecisionResponse.model_validate(decision)
    assert model.contract_version == "1.0"
    response = client.post("/api/v1/commands", json=decision)
    assert response.status_code == 200
    DecisionResultEnvelope.model_validate(response.json())


def test_command_and_scenario_models_validate_minimal_samples():
    ContractCommand.model_validate({
        "command_id": "C1", "type": "MOVE_ONE_STEP", "run_id": "RUN-1", "decision_id": "D1",
        "truck_id": "T1", "expected_route_version": 0,
        "issued_at_sim_time": "2026-08-17T08:00:00+05:30", "idempotency_key": "K1",
    })
    ScenarioDocument.model_validate({
        "scenario": {"id": "demo"},
        "scripted_events": [{"tick": 1, "action": "flood_road", "params": {"road_id": "R1"}}],
    })
    SnapshotEvent.model_validate({
        "sequence": 1, "event_id": "EVT-000001", "timestamp": "2026-08-17T08:00:00+05:30",
        "event_type": "WEATHER_CHANGED", "entity_id": "CITY", "raw_data": {"weather": "RAIN"},
    })


def test_openapi_lists_v1_routes(tmp_path, monkeypatch):
    app, _ = make_app_client(tmp_path, monkeypatch)
    schema = app.openapi()
    paths = schema["paths"]
    for route in [
        "/api/v1/world/snapshot", "/api/v1/world/changes", "/api/v1/observations",
        "/api/v1/events", "/api/v1/commands", "/api/v1/runs", "/api/v1/benchmark/auto",
        "/api/v1/city-profiles", "/api/v1/city-profiles/validate", "/api/v1/meta",
    ]:
        assert route in paths, route
    # Legacy routes stay documented too.
    for route in ["/city/state", "/bins", "/trucks", "/runs/start", "/benchmark/auto-run",
                  "/dispatch", "/route", "/move", "/collect", "/return-to-depot"]:
        assert route in paths, route


def test_decision_response_requires_contract_version():
    with pytest.raises(ValidationError):
        DecisionResponse.model_validate({
            "run_id": "RUN-1", "based_on_tick": 0, "based_on_world_version": 0,
            "decision_id": "DEC-1", "commands": [],
        })
