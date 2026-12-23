"""Export the v1 JSON Schema files and VERSION from the Pydantic source models.

Usage (from the simulator folder):
    .venv314/Scripts/python.exe scripts/export_contract_schemas.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api.schemas.v1_schemas import (  # noqa: E402
    CONTRACT_VERSION,
    ContractCommand,
    DecisionResponse,
    DecisionResultEnvelope,
    PublicWorldSnapshot,
    ScenarioDocument,
    SnapshotEvent,
)

CONTRACTS_DIR = ROOT / "contracts"

SCHEMA_FILES = {
    "public-world.schema.json": PublicWorldSnapshot,
    "decision-response.schema.json": DecisionResponse,
    "command.schema.json": ContractCommand,
    "command-result.schema.json": DecisionResultEnvelope,
    "event.schema.json": SnapshotEvent,
    "scenario.schema.json": ScenarioDocument,
}


def schema_text(model) -> str:
    return json.dumps(model.model_json_schema(), indent=2) + "\n"


def export(contracts_dir: Path = CONTRACTS_DIR) -> dict:
    contracts_dir.mkdir(parents=True, exist_ok=True)
    (contracts_dir / "VERSION").write_text(CONTRACT_VERSION + "\n", encoding="utf-8")
    written = {}
    for filename, model in SCHEMA_FILES.items():
        text = schema_text(model)
        (contracts_dir / filename).write_text(text, encoding="utf-8")
        written[filename] = text
    return written


if __name__ == "__main__":
    written = export()
    for name in written:
        print(f"wrote contracts/{name}")
