
"""
Simulation engine.

RESPONSIBILITY: orchestrate the physical passage of simulation time and
its direct physical consequences -- hidden bin fill accumulating according
to each bin's already-configured actual_fill_rate_pct_per_min, and (Phase
4) sensor observations being generated from that hidden state. Nothing
more.

THIS MODULE DOES NOT:
  - decide when a tick should happen (a caller decides that -- in Phase 3,
    that caller is a deterministic HTTP endpoint or a test, never a
    background clock or request-frequency-driven trigger);
  - decide which bin should be collected, or when;
  - compute risk, priority, confidence, or any estimated/predicted value;
  - apply any waste-generation modifier based on time of day, day of week,
    season, festival, weather, or population -- only the flat, already-
    configured per-bin rate is used (Phase 3 spec Section 9);
  - select trucks, plan routes, or optimize anything;
  - (Phase 4) correct, classify, or reason about sensor readings -- it
    only calls the sensor engine and stores whatever it returns.

It orchestrates four independently-verified pieces: engines.clock.SimClock
(untouched since Phase 1), ground_truth.ground_truth_store.GroundTruthStore
(Phase 2/3), engines.sensor_engine.SensorEngine (Phase 4), and
observations.observation_store.ObservationStore (Phase 4).

engines/clock.py is NOT modified by Phase 3 or Phase 4 -- this engine
reads the clock's existing public properties (tick_number, sim_datetime)
and calls its existing advance() method. It does not add any new
capability to the clock itself.
"""

from typing import List, Optional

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
    ) -> None:
        self._clock = clock
        self._store = ground_truth_store
        self._bins = bins
        self._tick_length_minutes = tick_length_minutes
        self._sensor_engine = sensor_engine
        self._observation_store = observation_store
        self._scenario_engine = scenario_engine

    def tick(self) -> None:
        """
        Advance simulation time by exactly one tick, apply the direct
        physical consequence of that elapsed time to every bin's hidden
        ground truth, record the resulting state in history, then (Phase
        4) generate and store one sensor observation per IoT-enabled bin
        reflecting the just-updated hidden state.

        Sequence:
          1. Advance the simulation clock by one tick.
          2. Determine elapsed simulation minutes (the clock's configured
             tick length -- the same value used to construct the clock;
             not re-derived, not re-decided).
          3. For every bin: accumulate fill using its own
             actual_fill_rate_pct_per_min, clamped at capacity.
          4. Record the resulting hidden ground-truth state in history.
          5. For every IoT-enabled bin: generate a sensor observation from
             the just-updated hidden state and store it. This does not
             alter the hidden state -- observation generation is read-only
             with respect to ground truth.
        """
        self._clock.advance(1)
        elapsed_minutes = self._tick_length_minutes

        for b in self._bins:
            self._store.apply_tick_accumulation(
                bin_id=b.bin_id,
                capacity_kg=b.capacity_kg,
                elapsed_minutes=elapsed_minutes,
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

    def collect(self, bin_id: str) -> None:
        """
        Physical collection/reset mechanism. Resets the named bin's hidden
        fill to zero and stamps the current simulation time as its last
        collection time. Does not decide whether, when, or which bin to
        collect -- that decision, if any, belongs entirely to whatever
        calls this method (only tests call it directly; no
        automatic/scheduled/decided collection exists anywhere).
        """
        self._store.collect_bin(
            bin_id=bin_id,
            sim_datetime_iso=self._clock.sim_datetime.isoformat(),
        )
