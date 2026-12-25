"""Versioned decision-response execution with idempotency and conflict checks.

The service never decides anything. It validates the envelope, checks run,
tick and route versions, executes each command mechanically through the
CommandEngine, and returns one structured result per command.
"""

import hashlib
import json
from typing import Any, Optional

from api.schemas.v1_schemas import (
    CONTRACT_VERSION,
    CommandResultRecord,
    DecisionResponse,
    DecisionResultEnvelope,
    DecisionOutcomeSummary,
)
from benchmark.public_snapshot import with_timezone_offset
from commands.command_engine import (
    CONTRACT_TYPE_NAMES,
    CommandEngine,
    CommandResult,
)


class ContractCommandService:
    def __init__(
        self,
        *,
        engine: CommandEngine,
        clock,
        world_version,
        event_store,
        run_store,
        scenario_id_getter,
        simulator_version: str,
        state_lock=None,
    ) -> None:
        self._engine = engine
        self._clock = clock
        self._world_version = world_version
        self._event_store = event_store
        self._run_store = run_store
        self._scenario_id_getter = scenario_id_getter
        self._simulator_version = simulator_version
        self._results_by_command: dict[tuple[str, str], dict[str, Any]] = {}
        self._command_by_idempotency_key: dict[tuple[str, str], str] = {}
        self._state_lock = state_lock

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def execute_decision(self, decision: DecisionResponse) -> tuple[int, dict[str, Any]]:
        if self._state_lock is None:
            return self._execute_decision(decision)
        with self._state_lock:
            return self._execute_decision(decision)

    def _execute_decision(self, decision: DecisionResponse) -> tuple[int, dict[str, Any]]:
        if decision.contract_version != CONTRACT_VERSION:
            return 422, {
                "reason_code": "UNSUPPORTED_CONTRACT_VERSION",
                "detail": f"contract_version must be {CONTRACT_VERSION}",
            }
        run = self._active_run()
        if run is None:
            if decision.commands and self._all_cached(decision):
                return 200, self._envelope(decision, self._cached_results(decision))
            return 409, {
                "reason_code": "NO_ACTIVE_RUN",
                "detail": "Start a run before sending commands.",
            }
        if decision.run_id != run["run_id"]:
            return 409, {
                "reason_code": "RUN_MISMATCH",
                "detail": f"run_id must match the active run {run['run_id']}.",
            }
        if decision.commands and self._all_cached(decision):
            return 200, self._envelope(decision, self._cached_results(decision))
        if decision.based_on_tick != self._clock.tick_number:
            return 409, {
                "reason_code": "STALE_DECISION",
                "detail": (
                    f"Decision was built on tick {decision.based_on_tick} but the "
                    f"world is at tick {self._clock.tick_number}."
                ),
            }
        if decision.based_on_world_version > self._world_version.value:
            return 409, {
                "reason_code": "INVALID_WORLD_VERSION",
                "detail": "based_on_world_version is ahead of the simulator world version.",
            }
        if decision.based_on_world_version < self._world_version.value:
            return 409, {
                "reason_code": "STALE_WORLD_VERSION",
                "detail": (
                    f"Decision was built on world_version {decision.based_on_world_version} "
                    f"but the world is at world_version {self._world_version.value}."
                ),
            }

        records: list[dict[str, Any]] = []
        for command in decision.commands:
            record = self._execute_one(decision, run, command)
            records.append(record)
        return 200, self._envelope(decision, records)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _active_run(self) -> Optional[dict]:
        if self._run_store is None:
            return None
        return next(
            (run for run in self._run_store.list() if run.get("status") == "running"), None
        )

    @staticmethod
    def _fingerprint(command) -> str:
        payload = json.dumps(command.model_dump(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _cache_key(self, decision: DecisionResponse, command) -> tuple[str, str]:
        return (decision.run_id, command.command_id)

    def _cached(self, decision: DecisionResponse, command) -> Optional[dict[str, Any]]:
        entry = self._results_by_command.get(self._cache_key(decision, command))
        if entry is None or entry["fingerprint"] != self._fingerprint(command):
            return None
        record = dict(entry["result"])
        record["idempotent_replay"] = True
        return record

    def _all_cached(self, decision: DecisionResponse) -> bool:
        return all(self._cached(decision, command) is not None for command in decision.commands)

    def _cached_results(self, decision: DecisionResponse) -> list[dict[str, Any]]:
        return [self._cached(decision, command) for command in decision.commands]

    def _execute_one(self, decision: DecisionResponse, run: dict, command) -> dict[str, Any]:
        cached = self._cached(decision, command)
        if cached is not None:
            return cached

        existing = self._results_by_command.get(self._cache_key(decision, command))
        if existing is not None and existing["fingerprint"] != self._fingerprint(command):
            return self._conflict_result(
                command, "COMMAND_ID_CONFLICT",
                "command_id was already used with a different command payload.",
            )
        idem_key = (decision.run_id, command.idempotency_key)
        previous_command_id = self._command_by_idempotency_key.get(idem_key)
        if previous_command_id is not None and previous_command_id != command.command_id:
            return self._record_and_cache(
                decision, command,
                self._rejection(command, "IDEMPOTENCY_KEY_CONFLICT",
                                "idempotency_key was already used by another command."),
            )
        if command.run_id != run["run_id"]:
            return self._record_and_cache(
                decision, command,
                self._rejection(command, "RUN_MISMATCH",
                                f"command run_id must match active run {run['run_id']}."),
            )
        if command.decision_id != decision.decision_id:
            return self._record_and_cache(
                decision, command,
                self._rejection(command, "DECISION_ID_MISMATCH",
                                "command decision_id must match the decision_id of its response."),
            )

        engine = self._engine
        if command.type == "DISPATCH_TRUCK":
            result = engine.dispatch(
                command.truck_id, command.target_node_id,
                command_id=command.command_id,
                expected_route_version=command.expected_route_version,
                contract=True,
            )
        elif command.type == "SET_ROUTE":
            result = engine.route(
                command.truck_id, command.route.road_node_path,
                command_id=command.command_id,
                expected_route_version=command.expected_route_version,
                contract=True,
            )
        elif command.type == "MOVE_ONE_STEP":
            result = engine.move(
                command.truck_id,
                command_id=command.command_id,
                expected_route_version=command.expected_route_version,
                contract=True,
            )
        elif command.type == "COLLECT_BIN":
            result = engine.collect(
                command.truck_id, command.bin_id,
                command_id=command.command_id,
                expected_route_version=command.expected_route_version,
                contract=True,
            )
        elif command.type == "RETURN_TO_DEPOT":
            path = command.route.road_node_path if command.route is not None else None
            result = engine.return_to_depot(
                command.truck_id, path,
                command_id=command.command_id,
                expected_route_version=command.expected_route_version,
                contract=True,
            )
        elif command.type == "CANCEL_UNSTARTED_TASK":
            result = engine.cancel_unstarted_task(
                command.truck_id,
                command_id=command.command_id,
                expected_route_version=command.expected_route_version,
                contract=True,
            )
        else:  # schema Literal makes this unreachable, kept as a safety net
            return self._record_and_cache(
                decision, command,
                self._rejection(command, "COMMAND_UNSUPPORTED", "Unsupported command type."),
            )
        record = self._engine_result(command, result)
        self._command_by_idempotency_key[idem_key] = command.command_id
        return self._record_and_cache(decision, command, record)

    def _record_and_cache(self, decision, command, record: dict[str, Any]) -> dict[str, Any]:
        record.setdefault("idempotent_replay", False)
        self._results_by_command[self._cache_key(decision, command)] = {
            "fingerprint": self._fingerprint(command),
            "result": dict(record),
        }
        return record

    def _engine_result(self, command, result: CommandResult) -> dict[str, Any]:
        return CommandResultRecord(
            command_id=command.command_id,
            type=CONTRACT_TYPE_NAMES[result.command_type],
            accepted=result.accepted,
            executed=result.executed,
            reason_code=result.reason_code.value if result.reason_code else None,
            detail=result.detail,
            resulting_truck_state=result.resulting_truck_state,
            resulting_route_version=result.resulting_route_version,
            event_sequence=result.event_sequence,
            sim_time=with_timezone_offset(result.sim_time or self._sim_time()),
            idempotent_replay=False,
        ).model_dump()

    def _conflict_result(self, command, reason_code: str, detail: str) -> dict[str, Any]:
        return self._rejection(command, reason_code, detail)

    def _rejection(self, command, reason_code: str, detail: str) -> dict[str, Any]:
        event = self._event_store.emit(
            timestamp=self._clock.sim_datetime.isoformat(),
            event_type=self._event_type_failed(),
            entity_id=command.truck_id or "UNKNOWN",
            raw_data={
                "command_id": command.command_id,
                "command_type": command.type,
                "truck_id": command.truck_id,
                "reason_code": reason_code,
                "detail": detail,
            },
        )
        return {
            "command_id": command.command_id,
            "type": command.type,
            "accepted": False,
            "executed": False,
            "reason_code": reason_code,
            "detail": detail,
            "resulting_truck_state": None,
            "resulting_route_version": None,
            "event_sequence": event.sequence,
            "sim_time": self._sim_time(),
            "idempotent_replay": False,
        }

    @staticmethod
    def _event_type_failed():
        from events.event import EventType

        return EventType.COMMAND_FAILED

    def _sim_time(self) -> str:
        return with_timezone_offset(self._clock.sim_datetime.isoformat())

    def _envelope(self, decision: DecisionResponse, records: list[dict[str, Any]]) -> dict[str, Any]:
        accepted = sum(1 for item in records if item["accepted"])
        replayed = sum(1 for item in records if item.get("idempotent_replay"))
        executed = sum(1 for item in records if item["executed"])
        return DecisionResultEnvelope(
            contract_version=CONTRACT_VERSION,
            run_id=decision.run_id,
            scenario_id=decision.scenario_id or self._scenario_id_getter(),
            decision_id=decision.decision_id,
            tick=self._clock.tick_number,
            sim_time=self._sim_time(),
            world_version=self._world_version.value,
            results=records,
            summary=DecisionOutcomeSummary(
                received=len(records),
                accepted=accepted,
                rejected=len(records) - accepted,
                executed=executed,
                replayed=replayed,
            ),
        ).model_dump()
