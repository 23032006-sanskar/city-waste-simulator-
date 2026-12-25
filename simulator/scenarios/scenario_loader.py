"""Strict loader for declarative YAML-compatible scenario dictionaries."""

import math
import re
from pathlib import Path
from typing import Any, Dict, Iterable

import yaml

from domain.bin import BinPublic
from domain.city_graph import CityGraph
from domain.enums import LocationType, TrafficState
from domain.truck import TruckPublic
from scenarios.scenario import Scenario, ScenarioActionType, ScheduledScenarioAction

_SENSOR_CONDITIONS = {
    "NORMAL", "NOISY", "STUCK", "SPIKE", "DRIFT", "WRONG_READING", "OFFLINE", "DELAYED",
}
_ACCESS_STATUSES = {"ACCESSIBLE", "INACCESSIBLE", "REMOVED"}
_TRUCK_STATUSES = {"AVAILABLE", "DELAYED", "UNAVAILABLE", "MAINTENANCE", "BROKEN"}
_DEPOT_STATUSES = {"OPEN", "CLOSED"}
_WEATHER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_ -]{0,39}$")
_MAX_ACTIONS = 1000


class ScenarioValidationError(ValueError):
    """Raised when a scenario is malformed or names an unknown world entity."""


class ScenarioLoader:
    def __init__(
        self,
        city_graph: CityGraph,
        trucks: Iterable[TruckPublic],
        bins: Iterable[BinPublic] = (),
    ) -> None:
        self._city_graph = city_graph
        self._truck_ids = {truck.truck_id for truck in trucks}
        self._bin_ids = {bin_public.bin_id for bin_public in bins}

    def load_file(self, path: Path) -> Scenario:
        with path.open("r", encoding="utf-8") as scenario_file:
            data = yaml.safe_load(scenario_file)
        return self.load_dict(data)

    def load_dict(self, data: Any) -> Scenario:
        if not isinstance(data, dict):
            raise ScenarioValidationError("Scenario definition must be a mapping")

        metadata = data.get("scenario")
        if not isinstance(metadata, dict):
            raise ScenarioValidationError("Scenario definition requires a scenario mapping")
        scenario_id = metadata.get("id")
        if not isinstance(scenario_id, str) or not scenario_id.strip() or len(scenario_id) > 200:
            raise ScenarioValidationError("Scenario id must be a non-empty string (max 200 characters)")
        if any(ord(ch) < 32 for ch in scenario_id):
            raise ScenarioValidationError("Scenario id contains control characters")

        raw_actions = data.get("scripted_events")
        if not isinstance(raw_actions, list):
            raise ScenarioValidationError("scripted_events must be a list")
        if len(raw_actions) > _MAX_ACTIONS:
            raise ScenarioValidationError(f"scripted_events has more than {_MAX_ACTIONS} actions")

        actions = tuple(
            self._parse_action(index, raw_action)
            for index, raw_action in enumerate(raw_actions)
        )
        return Scenario(scenario_id=scenario_id, scripted_actions=actions)

    def _parse_action(self, index: int, raw_action: Any) -> ScheduledScenarioAction:
        if not isinstance(raw_action, dict):
            raise ScenarioValidationError(f"scripted_events[{index}] must be a mapping")

        tick = raw_action.get("tick")
        if isinstance(tick, bool) or not isinstance(tick, int) or tick < 1 or tick > 1_000_000:
            raise ScenarioValidationError(f"scripted_events[{index}].tick must be an integer >= 1 and <= 1000000")

        raw_type = raw_action.get("action")
        try:
            action_type = ScenarioActionType(raw_type)
        except (TypeError, ValueError) as error:
            raise ScenarioValidationError(
                f"scripted_events[{index}].action is unsupported: {raw_type!r}"
            ) from error

        params = raw_action.get("params")
        if not isinstance(params, dict):
            raise ScenarioValidationError(f"scripted_events[{index}].params must be a mapping")

        validated_params = self._validate_params(index, action_type, params)
        return ScheduledScenarioAction(
            tick=tick,
            action=action_type,
            params=validated_params,
        )

    def _validate_params(
        self,
        index: int,
        action_type: ScenarioActionType,
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        if action_type in {
            ScenarioActionType.BLOCK_ROAD,
            ScenarioActionType.TRAFFIC_CHANGE,
            ScenarioActionType.ACCIDENT,
            ScenarioActionType.FLOOD_ROAD,
            ScenarioActionType.SET_ROAD_ONE_WAY,
        }:
            road_id = self._required_string(index, params, "road_id")
            if road_id not in self._city_graph.roads:
                raise ScenarioValidationError(
                    f"scripted_events[{index}] references unknown road_id: {road_id}"
                )

        if action_type == ScenarioActionType.BLOCK_ROAD:
            return {
                "road_id": params["road_id"],
                "reason": self._optional_string(params, "reason", "SCENARIO"),
            }

        if action_type == ScenarioActionType.FLOOD_ROAD:
            return {
                "road_id": params["road_id"],
                "reason": self._optional_string(params, "reason", "FLOODING"),
            }

        if action_type == ScenarioActionType.SET_ROAD_ONE_WAY:
            one_way = params.get("one_way", True)
            if not isinstance(one_way, bool):
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.one_way must be true or false"
                )
            return {
                "road_id": params["road_id"],
                "one_way": one_way,
                "reason": self._optional_string(params, "reason", "SCENARIO"),
            }

        if action_type == ScenarioActionType.TRAFFIC_CHANGE:
            raw_traffic_state = self._required_string(index, params, "traffic_state")
            try:
                traffic_state = TrafficState(raw_traffic_state)
            except ValueError as error:
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.traffic_state is invalid: {raw_traffic_state}"
                ) from error
            travel_time = params.get("current_travel_time_min")
            if (
                isinstance(travel_time, bool)
                or not isinstance(travel_time, (int, float))
                or not math.isfinite(float(travel_time))
                or travel_time < 0
                or travel_time > 1440
            ):
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.current_travel_time_min must be a finite number between 0 and 1440"
                )
            return {
                "road_id": params["road_id"],
                "traffic_state": traffic_state,
                "current_travel_time_min": float(travel_time),
            }

        if action_type == ScenarioActionType.ACCIDENT:
            return {
                "road_id": params["road_id"],
                "description": self._optional_string(params, "description", "SCENARIO"),
            }

        if action_type == ScenarioActionType.TRUCK_BREAKDOWN:
            truck_id = self._required_truck(index, params)
            return {
                "truck_id": truck_id,
                "reason": self._optional_string(params, "reason", "SCENARIO"),
            }

        if action_type == ScenarioActionType.TRUCK_STATUS:
            truck_id = self._required_truck(index, params)
            status = self._required_string(index, params, "status")
            if status not in _TRUCK_STATUSES:
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.status is invalid: {status}"
                )
            return {
                "truck_id": truck_id,
                "status": status,
                "reason": self._optional_string(params, "reason", "SCENARIO"),
            }

        if action_type == ScenarioActionType.WEATHER_CHANGE:
            weather = self._required_string(index, params, "weather", max_len=40)
            if not _WEATHER_RE.match(weather):
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.weather contains unsupported characters"
                )
            return {"weather": weather}

        if action_type == ScenarioActionType.BIN_WASTE_DUMP:
            bin_id = self._required_bin(index, params)
            added_kg = params.get("added_kg")
            if (
                isinstance(added_kg, bool)
                or not isinstance(added_kg, (int, float))
                or not math.isfinite(float(added_kg))
                or added_kg <= 0
                or added_kg > 100000
            ):
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.added_kg must be a number greater than 0 (max 100000)"
                )
            return {
                "bin_id": bin_id,
                "added_kg": float(added_kg),
                "reason": self._optional_string(params, "reason", "SCENARIO"),
            }

        if action_type == ScenarioActionType.SENSOR_CONDITION:
            bin_id = self._required_bin(index, params)
            condition = self._required_string(index, params, "condition")
            if condition not in _SENSOR_CONDITIONS:
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.condition is invalid: {condition}"
                )
            return {"bin_id": bin_id, "condition": condition}

        if action_type == ScenarioActionType.WORKER_OBSERVATION:
            bin_id = self._required_bin(index, params)
            reading = params.get("reported_fill_pct")
            if (
                isinstance(reading, bool)
                or not isinstance(reading, (int, float))
                or not math.isfinite(float(reading))
                or reading < 0
                or reading > 100
            ):
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.reported_fill_pct must be a finite number between 0 and 100"
                )
            note = params.get("note", "")
            if not isinstance(note, str) or len(note) > 500 or any(ord(ch) < 32 for ch in note):
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.note must be text without control characters (max 500 characters)"
                )
            return {"bin_id": bin_id, "reported_fill_pct": float(reading), "note": note.strip()}

        if action_type == ScenarioActionType.BIN_ACCESSIBILITY:
            bin_id = self._required_bin(index, params)
            access_status = self._required_string(index, params, "access_status")
            if access_status not in _ACCESS_STATUSES:
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.access_status is invalid: {access_status}"
                )
            return {
                "bin_id": bin_id,
                "access_status": access_status,
                "reason": self._optional_string(params, "reason", "SCENARIO"),
            }

        if action_type == ScenarioActionType.DEPOT_STATUS:
            status = self._required_string(index, params, "status")
            if status not in _DEPOT_STATUSES:
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.status is invalid: {status}"
                )
            return {"status": status, "reason": self._optional_string(params, "reason", "SCENARIO")}

        if action_type == ScenarioActionType.GENERATION_MULTIPLIER:
            multiplier = params.get("multiplier")
            if (
                isinstance(multiplier, bool)
                or not isinstance(multiplier, (int, float))
                or not math.isfinite(float(multiplier))
                or multiplier <= 0
                or multiplier > 50
            ):
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.multiplier must be greater than 0 (max 50)"
                )
            location_type = params.get("location_type")
            if location_type is not None:
                if not isinstance(location_type, str) or location_type not in {item.value for item in LocationType}:
                    raise ScenarioValidationError(
                        f"scripted_events[{index}].params.location_type is invalid: {location_type}"
                    )
            return {
                "multiplier": float(multiplier),
                "location_type": location_type,
                "reason": self._optional_string(params, "reason", "SCENARIO"),
            }

        raise ScenarioValidationError(f"scripted_events[{index}] has unsupported action")

    def _required_truck(self, index: int, params: Dict[str, Any]) -> str:
        truck_id = self._required_string(index, params, "truck_id")
        if truck_id not in self._truck_ids:
            raise ScenarioValidationError(
                f"scripted_events[{index}] references unknown truck_id: {truck_id}"
            )
        return truck_id

    def _required_bin(self, index: int, params: Dict[str, Any]) -> str:
        bin_id = self._required_string(index, params, "bin_id")
        if bin_id not in self._bin_ids:
            raise ScenarioValidationError(
                f"scripted_events[{index}] references unknown bin_id: {bin_id}"
            )
        return bin_id

    @staticmethod
    def _required_string(index: int, params: Dict[str, Any], key: str, *, max_len: int = 120) -> str:
        value = params.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > max_len:
            raise ScenarioValidationError(
                f"scripted_events[{index}].params.{key} must be a non-empty string (max {max_len} characters)"
            )
        if any(ord(ch) < 32 for ch in value):
            raise ScenarioValidationError(f"scripted_events[{index}].params.{key} contains control characters")
        return value.strip()

    @staticmethod
    def _optional_string(params: Dict[str, Any], key: str, default: str) -> str:
        value = params.get(key, default)
        if not isinstance(value, str) or not value.strip() or len(value) > 300:
            raise ScenarioValidationError(f"params.{key} must be a non-empty string (max 300 characters)")
        if any(ord(ch) < 32 for ch in value):
            raise ScenarioValidationError(f"params.{key} contains control characters")
        return value.strip()
