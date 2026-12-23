"""
Simulation engine.

RESPONSIBILITY: advance simulated time by one tick and apply its direct
physical consequences: hidden bin fill accumulates, scripted world
disturbances fire, and raw sensor observations are generated from the
hidden state. It never decides which bin, truck or route matters.
"""

from typing import Callable, List, Optional

from domain.bin import BinPublic
from engines.clock import SimClock
from engines.sensor_engine import SensorEngine
from ground_truth.ground_truth_store import GroundTruthStore
from observations.observation_store import ObservationStore
from scenarios.scenario_engine import ScenarioEngine


class SimulationEngine:
    def __init__(
        self,
        clock: SimClock,
        ground_truth_store: GroundTruthStore,
        bins: List[BinPublic],
        tick_length_minutes: int,
        sensor_engine: Optional[SensorEngine] = None,
        observation_store: Optional[ObservationStore] = None,
        scenario_engine: Optional[ScenarioEngine] = None,
        world_version=None,
        rate_multiplier: Optional[Callable[[BinPublic], float]] = None,
    ) -> None:
        self._clock = clock
        self._store = ground_truth_store
        self._bins = bins
        self._tick_length_minutes = tick_length_minutes
        self._sensor_engine = sensor_engine
        self._observation_store = observation_store
        self._scenario_engine = scenario_engine
        self._world_version = world_version
        self._rate_multiplier = rate_multiplier

    def tick(self) -> None:
        self._clock.advance(1)
        elapsed_minutes = self._tick_length_minutes

        for b in self._bins:
            multiplier = 1.0
            if self._rate_multiplier is not None:
                multiplier = self._rate_multiplier(b)
            self._store.apply_tick_accumulation(
                bin_id=b.bin_id,
                capacity_kg=b.capacity_kg,
                elapsed_minutes=elapsed_minutes * multiplier,
            )

        self._store.record_history(
            tick_number=self._clock.tick_number,
            sim_datetime_iso=self._clock.sim_datetime.isoformat(),
        )

        if self._scenario_engine is not None:
            self._scenario_engine.execute_for_tick(self._clock.tick_number)

        if self._sensor_engine is not None and self._observation_store is not None:
            sim_datetime_iso = self._clock.sim_datetime.isoformat()
            for b in self._bins:
                observation = self._sensor_engine.generate_observation(
                    bin_public=b,
                    tick_number=self._clock.tick_number,
                    sim_datetime_iso=sim_datetime_iso,
                )
                if observation is not None:
                    self._observation_store.add(observation)

        if self._world_version is not None:
            self._world_version.bump()

    def collect(self, bin_id: str) -> None:
        """Physical collection reset for the named bin."""
        self._store.collect_bin(
            bin_id=bin_id,
            sim_datetime_iso=self._clock.sim_datetime.isoformat(),
        )
