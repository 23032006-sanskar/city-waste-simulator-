"""
Sensor engine.

RESPONSIBILITY: read a bin's current HIDDEN ground truth (actual fill,
actual sensor condition) and produce an OBSERVATION -- what the simulated
sensor reports -- which may differ from the truth. Nothing more.

It never corrects, smooths, classifies or reasons about a reading. The
hidden condition only selects which deterministic fault behaviour is used
to generate the raw reading.

DETERMINISM: all randomness is a pure function of (bin_id, tick_number)
via a stable SHA-256-derived seed. Fault behaviours:
  NORMAL        small noise around actual fill
  NOISY         larger noise around actual fill
  WRONG_READING constant systematic bias below actual fill
  STUCK         the same reading every tick (first reading is kept)
  SPIKE         occasional large jump above actual fill
  DRIFT         slow downward divergence that grows with tick number
  OFFLINE       no observation is produced
  DELAYED       the reading from the previous tick is reported
"""

import hashlib
import random

from domain.bin import BinPublic
from ground_truth.bin_ground_truth import SensorCondition
from ground_truth.ground_truth_store import GroundTruthStore
from observations.observation import Observation

_HEALTHY_NOISE_RANGE_PCT = (-2.0, 2.0)
_NOISY_RANGE_PCT = (-8.0, 8.0)
_FAULT_BIAS_RANGE_PCT = (-25.0, -10.0)  # systematic under-reporting bias
_SPIKE_RANGE_PCT = (25.0, 45.0)
_DRIFT_PER_TICK_PCT = 0.5
_DRIFT_MAX_PCT = 35.0
_FAULTY_SENSOR_BIN_IDS = {"B7", "B14"}


def _seeded_random(*parts: str) -> random.Random:
    """Stable, process-independent seed derived from the given parts."""
    seed_material = ":".join(parts).encode("utf-8")
    seed_int = int(hashlib.sha256(seed_material).hexdigest(), 16) % (2**32)
    return random.Random(seed_int)


class SensorEngine:
    def __init__(
        self,
        ground_truth_store: GroundTruthStore,
        faulty_bin_ids=None,
        noisy_bin_ids=None,
    ) -> None:
        self._store = ground_truth_store
        self._faulty_bin_ids = (
            set(_FAULTY_SENSOR_BIN_IDS) if faulty_bin_ids is None else set(faulty_bin_ids)
        )
        self._noisy_bin_ids = set(noisy_bin_ids or ())
        self._stuck_values: dict[str, float] = {}
        self._delayed_values: dict[str, float] = {}

    def generate_observation(
        self, bin_public: BinPublic, tick_number: int, sim_datetime_iso: str
    ) -> "Observation | None":
        if not bin_public.iot_available:
            return None
        if bin_public.access_status == "REMOVED":
            return None

        ground_truth = self._store.get_bin_ground_truth(bin_public.bin_id)
        actual = ground_truth.actual_fill_pct
        condition = self.effective_condition(bin_public.bin_id)

        reading = self._reading(condition, bin_public.bin_id, tick_number, actual)
        if reading is None:
            return None
        return Observation(
            observation_id=f"OBS-{bin_public.bin_id}-{tick_number}",
            timestamp=sim_datetime_iso,
            bin_id=bin_public.bin_id,
            sensor_reading_pct=reading,
            source="SENSOR",
        )

    def effective_condition(self, bin_id: str) -> SensorCondition:
        """Return the sensor condition used for this bin, including configured defaults."""
        ground_truth = self._store.get_bin_ground_truth(bin_id)
        condition = ground_truth.actual_sensor_condition
        if condition == SensorCondition.NORMAL:
            if bin_id in self._faulty_bin_ids:
                condition = SensorCondition.WRONG_READING
            elif bin_id in self._noisy_bin_ids:
                condition = SensorCondition.NOISY
        return condition

    def _reading(
        self,
        condition: SensorCondition,
        bin_id: str,
        tick_number: int,
        actual_fill_pct: float,
    ) -> "float | None":
        if condition == SensorCondition.OFFLINE:
            return None
        if condition == SensorCondition.STUCK:
            if bin_id not in self._stuck_values:
                self._stuck_values[bin_id] = round(max(0.0, min(100.0, actual_fill_pct)), 1)
            return self._stuck_values[bin_id]
        if condition == SensorCondition.DRIFT:
            offset = min(_DRIFT_MAX_PCT, _DRIFT_PER_TICK_PCT * tick_number)
            return round(max(0.0, min(100.0, actual_fill_pct - offset)), 1)
        if condition == SensorCondition.DELAYED:
            previous = self._delayed_values.get(bin_id)
            self._delayed_values[bin_id] = actual_fill_pct
            value = actual_fill_pct if previous is None else previous
            return round(max(0.0, min(100.0, value)), 1)
        if condition == SensorCondition.SPIKE:
            rng = _seeded_random(bin_id, "spike", str(tick_number))
            if rng.random() < 0.35:
                reading = actual_fill_pct + rng.uniform(*_SPIKE_RANGE_PCT)
                return round(max(0.0, min(100.0, reading)), 1)
            return self._healthy_reading(bin_id, tick_number, actual_fill_pct)
        if condition == SensorCondition.WRONG_READING:
            return self._faulty_reading(bin_id, actual_fill_pct)
        if condition == SensorCondition.NOISY:
            rng = _seeded_random(bin_id, "noisy", str(tick_number))
            reading = actual_fill_pct + rng.uniform(*_NOISY_RANGE_PCT)
            return round(max(0.0, min(100.0, reading)), 1)
        return self._healthy_reading(bin_id, tick_number, actual_fill_pct)

    def _healthy_reading(
        self, bin_id: str, tick_number: int, actual_fill_pct: float
    ) -> float:
        """Normal measurement noise: a small, deterministic-per-tick offset."""
        rng = _seeded_random(bin_id, "healthy", str(tick_number))
        noise = rng.uniform(*_HEALTHY_NOISE_RANGE_PCT)
        reading = actual_fill_pct + noise
        return round(max(0.0, min(100.0, reading)), 1)

    def _faulty_reading(self, bin_id: str, actual_fill_pct: float) -> float:
        """Systematic bias fault: a fixed negative offset for this bin."""
        rng = _seeded_random(bin_id, "fault_bias")
        bias = rng.uniform(*_FAULT_BIAS_RANGE_PCT)
        reading = actual_fill_pct + bias
        return round(max(0.0, min(100.0, reading)), 1)
