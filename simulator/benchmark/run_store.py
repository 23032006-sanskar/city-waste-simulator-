"""Small JSON-file store for benchmark runs. Records facts only; never used by live simulation."""
import json
from pathlib import Path
from typing import Any

RUNS_FILE = Path(__file__).resolve().parent / "runs.json"


class RunStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._runs: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self._path.is_file():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self._runs = {run_id: run for run_id, run in data.items() if isinstance(run, dict)}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(json.dumps(self._runs, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self._path)

    def get(self, run_id: str) -> dict[str, Any] | None:
        return self._runs.get(run_id)

    def add(self, run: dict[str, Any]) -> None:
        self._runs[run["run_id"]] = run
        self._save()

    def delete(self, run_id: str) -> bool:
        if run_id not in self._runs:
            return False
        del self._runs[run_id]
        self._save()
        return True

    def list(self) -> list[dict[str, Any]]:
        return list(self._runs.values())

    def next_id(self) -> str:
        numbers = []
        for run_id in self._runs:
            if run_id.startswith("RUN-"):
                try:
                    numbers.append(int(run_id.split("-", 1)[1]))
                except ValueError:
                    pass
        return f"RUN-{max(numbers, default=0) + 1:06d}"
