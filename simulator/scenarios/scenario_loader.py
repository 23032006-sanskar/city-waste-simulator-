"""Strict loader for declarative YAML-compatible scenario dictionaries."""

from pathlib import Path
from typing import Any, Dict, Iterable

import yaml

from domain.bin import BinPublic
from domain.city_graph import CityGraph
from domain.enums import TrafficState
from domain.truck import TruckPublic
from scenarios.scenario import Scenario, ScenarioActionType, ScheduledScenarioAction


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
        if not isinstance(scenario_id, str) or not scenario_id:
            raise ScenarioValidationError("Scenario id must be a non-empty string")

        raw_actions = data.get("scripted_events")
        if not isinstance(raw_actions, list):
            raise ScenarioValidationError("scripted_events must be a list")

        actions = tuple(
            self._parse_action(index, raw_action)
            for index, raw_action in enumerate(raw_actions)
        )
        return Scenario(scenario_id=scenario_id, scripted_actions=actions)

    def _parse_action(self, index: int, raw_action: Any) -> ScheduledScenarioAction:
        if not isinstance(raw_action, dict):
            raise ScenarioValidationError(f"scripted_events[{index}] must be a mapping")

        tick = raw_action.get("tick")
        if isinstance(tick, bool) or not isinstance(tick, int) or tick < 1:
            raise ScenarioValidationError(f"scripted_events[{index}].tick must be an integer >= 1")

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

        if action_type == ScenarioActionType.TRAFFIC_CHANGE:
            raw_traffic_state = self._required_string(index, params, "traffic_state")
            try:
                traffic_state = TrafficState(raw_traffic_state)
            except ValueError as error:
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.traffic_state is invalid: {raw_traffic_state}"
                ) from error
            travel_time = params.get("current_travel_time_min")
            if isinstance(travel_time, bool) or not isinstance(travel_time, (int, float)) or travel_time < 0:
                raise ScenarioValidationError(
                    f"scripted_events[{index}].params.current_travel_time_min must be a non-negative number"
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
            truck_id = self._required_string(index, params, "truck_id")
            if truck_id not in self._truck_ids:
                raise ScenarioValidationError(
                    f"scripted_events[{index}] references unknown truck_id: {truck_id}"
                )
            return {
                "truck_id": truck_id,
                "reason": self._optional_string(params, "reason", "SCENARIO"),
            }

        if action_type == ScenarioActionType.WEATHER_CHANGE:
            return {"weather": self._required_string(index, params, "weather")}

        if action_type == ScenarioActionType.BIN_WASTE_DUMP:
            bin_id = self._required_string(index, params, "bin_id")
            if bin_id not in self._bin_ids:
                raise ScenarioValidationError(
                    f"scripted_events[{index}] references unknown bin_id: {bin_id}"
                )
            added_kg = params.get("added_kg")
            if (
                isinstance(added_kg, bool)
                or not isinstance(added_kg, (int, float))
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

        raise ScenarioValidationError(f"scripted_events[{index}] has unsupported action")

    @staticmethod
    def _required_string(index: int, params: Dict[str, Any], key: str) -> str:
        value = params.get(key)
        if not isinstance(value, str) or not value:
            raise ScenarioValidationError(
                f"scripted_events[{index}].params.{key} must be a non-empty string"
            )
        return value

    @staticmethod
    def _optional_string(params: Dict[str, Any], key: str, default: str) -> str:
        value = params.get(key, default)
        if not isinstance(value, str) or not value:
            raise ScenarioValidationError(f"params.{key} must be a non-empty string")
        return value
