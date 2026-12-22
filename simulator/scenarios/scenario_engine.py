"""Tick-driven executor for explicitly configured raw world disturbances."""

import threading
from typing import Any, List, Optional

from events.event import Event
from events.world_event_engine import WorldEventEngine
from scenarios.scenario import Scenario, ScenarioActionType, ScheduledScenarioAction
from scenarios.scenario_loader import ScenarioLoader


class ScenarioEngine:
    def __init__(self, loader: ScenarioLoader, world_event_engine: WorldEventEngine) -> None:
        self._loader = loader
        self._world_event_engine = world_event_engine
        self._scenario: Optional[Scenario] = None
        self._executed_indices: set[int] = set()
        self._lock = threading.RLock()

    @property
    def scenario(self) -> Optional[Scenario]:
        return self._scenario

    def validate(self, definition: dict) -> Scenario:
        """Check a scenario definition with the strict loader without loading it."""
        return self._loader.load_dict(definition)

    def load(self, definition: dict) -> Scenario:
        self._scenario = self.validate(definition)
        self._executed_indices.clear()
        return self._scenario

    def add_actions(
        self, raw_actions: List[dict], tick_shift: int = 0, scenario_id: str = "live-plan"
    ) -> int:
        """Append validated raw actions to the loaded scenario. Ticks shift by tick_shift.

        Used to add a scenario or an event while a test is already running. The new
        actions start from a future tick and the earlier executed indices stay valid.
        """
        with self._lock:
            current = self._scenario or Scenario(scenario_id=scenario_id, scripted_actions=())
            shifted: List[Any] = []
            for raw in raw_actions:
                item = dict(raw)
                item["tick"] = int(item.get("tick", 1)) + tick_shift
                shifted.append(item)
            definition = {"scenario": {"id": current.scenario_id}, "scripted_events": shifted}
            extra = self._loader.load_dict(definition).scripted_actions if shifted else ()
            self._scenario = Scenario(
                scenario_id=current.scenario_id,
                scripted_actions=tuple(current.scripted_actions) + tuple(extra),
            )
            return len(extra)

    def execute_for_tick(self, tick_number: int) -> List[Event]:
        with self._lock:
            if self._scenario is None:
                return []

            emitted_events = []
            for index, action in enumerate(self._scenario.scripted_actions):
                if action.tick == tick_number and index not in self._executed_indices:
                    emitted_events.append(self._execute(action))
                    self._executed_indices.add(index)
            return emitted_events

    def _execute(self, action: ScheduledScenarioAction) -> Event:
        params = action.params
        if action.action == ScenarioActionType.BLOCK_ROAD:
            return self._world_event_engine.block_road(**params)
        if action.action == ScenarioActionType.TRAFFIC_CHANGE:
            return self._world_event_engine.change_traffic(**params)
        if action.action == ScenarioActionType.ACCIDENT:
            return self._world_event_engine.record_accident(**params)
        if action.action == ScenarioActionType.TRUCK_BREAKDOWN:
            return self._world_event_engine.break_truck(**params)
        if action.action == ScenarioActionType.WEATHER_CHANGE:
            return self._world_event_engine.change_weather(**params)
        if action.action == ScenarioActionType.BIN_WASTE_DUMP:
            return self._world_event_engine.dump_waste_on_bin(**params)
        raise RuntimeError(f"Unsupported loaded scenario action: {action.action}")
