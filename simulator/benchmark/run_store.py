"""Small JSON-file store for benchmark runs. Records facts only; never used by live simulation."""

import copy
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

RUNS_FILE = Path(__file__).resolve().parent / "runs.json"

logger = logging.getLogger(__name__)


class RunStore:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._runs: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        self._last_run_number = 0
        self._load()

    @staticmethod
    def _run_number(run_id: str) -> int | None:
        if not run_id.startswith("RUN-"):
            return None
        try:
            return int(run_id.split("-", 1)[1])
        except ValueError:
            return None

    def _backup_corrupt(self, reason: str) -> None:
        logger.warning("Run store %s is unreadable: %s", self._path.name, reason)
        backup = self._path.with_name(self._path.name + ".corrupt")
        try:
            os.replace(self._path, backup)
        except OSError:
            pass

    def _load(self) -> None:
        if not self._path.is_file():
            return
        with self._lock:
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                self._backup_corrupt(str(error))
                return
            if not isinstance(data, dict):
                self._backup_corrupt("top-level JSON value is not an object")
                return
            self._runs = {
                run_id: run for run_id, run in data.items() if isinstance(run, dict)
            }
            numbers = [
                number for run_id in self._runs
                if (number := self._run_number(run_id)) is not None
            ]
            self._last_run_number = max(numbers, default=0)

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(self._path.name + f".{os.getpid()}.tmp")
        payload = json.dumps(self._runs, indent=2, sort_keys=True)
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self._path)
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def get(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            run = self._runs.get(run_id)
            return copy.deepcopy(run) if run is not None else None

    def add(self, run: dict[str, Any]) -> None:
        with self._lock:
            run_id = run["run_id"]
            number = self._run_number(run_id)
            if number is not None:
                self._last_run_number = max(self._last_run_number, number)
            previous = self._runs.get(run_id)
            self._runs[run_id] = copy.deepcopy(run)
            try:
                self._save()
            except Exception:
                if previous is None:
                    self._runs.pop(run_id, None)
                else:
                    self._runs[run_id] = previous
                raise

    def delete(self, run_id: str) -> bool:
        with self._lock:
            if run_id not in self._runs:
                return False
            previous = self._runs.pop(run_id)
            try:
                self._save()
            except Exception:
                self._runs[run_id] = previous
                raise
            return True

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(list(self._runs.values()))

    def next_id(self) -> str:
        with self._lock:
            # Keep IDs unique for this store even after finished runs are deleted.
            self._last_run_number += 1
            return f"RUN-{self._last_run_number:06d}"
