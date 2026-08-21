"""
Sensor engine.

RESPONSIBILITY: read a bin's current HIDDEN ground truth (actual fill,
actual sensor condition) and produce an OBSERVATION -- what the simulated
sensor reports -- which may differ from the truth. Nothing more.

THIS MODULE DOES NOT:
  - correct, smooth, or intelligently adjust a reading;
  - classify or detect that a sensor is faulty for the benefit of any
    consumer (it uses the hidden actual_sensor_condition only to decide
    ITS OWN generation behavior -- that fact is never exposed);
  - estimate, predict, or score confidence/risk/priority;
  - decide which bin needs attention or trigger any downstream action.

FAULT MODEL (Phase 4 spec Section 5): only one fault archetype is
implemented -- a deterministic systematic bias, triggered when
actual_sensor_condition != NORMAL (in the current seed data, specifically
WRONG_READING is used; see config/bins_trucks_config.yaml). The other six
SensorCondition enum values (NOISY, STUCK, SPIKE, DRIFT, OFFLINE, DELAYED)
already exist on the model from Phase 2 but have no distinct behavior
implemented here -- building a distinct, correct simulation of each would
add complexity beyond what Phase 4 requires. If a future phase needs
those distinct behaviors, they belong there, not retrofitted here.

DETERMINISM: all randomness is a pure function of (bin_id, tick_number) or
(bin_id alone, for the constant per-bin fault bias), via a stable
SHA-256-derived seed -- NOT Python's built-in hash() (which is randomized
per-process) and NOT global random state. This guarantees two identical
simulation runs produce identical observation sequences with no external
seed parameter needed.
"""

import hashlib
import random

from domain.bin import BinPublic
from ground_truth.bin_ground_truth import SensorCondition
from ground_truth.ground_truth_store import GroundTruthStore
from observations.observation import Observation

_HEALTHY_NOISE_RANGE_PCT = (-2.0, 2.0)
_FAULT_BIAS_RANGE_PCT = (-25.0, -10.0)  # systematic under-reporting bias
_FAULTY_SENSOR_BIN_IDS = {"B7", "B14"}


def _seeded_random(*parts: str) -> random.Random:
    """Stable, process-independent seed derived from the given parts."""
    seed_material = ":".join(parts).encode("utf-8")
    seed_int = int(hashlib.sha256(seed_material).hexdigest(), 16) % (2**32)
    return random.Random(seed_int)


class SensorEngine:
    def __init__(self, ground_truth_store: GroundTruthStore) -> None:
        self._store = ground_truth_store

    def generate_observation(
        self, bin_public: BinPublic, tick_number: int, sim_datetime_iso: str
    ) -> "Observation | None":
        """
        Returns an Observation for the given bin at the given tick, or
        None if the bin has no sensor (iot_available is False -- non-IoT
        bins produce no sensor observations in Phase 4; that is a
        different, later engine per the original project spec).
        """
        if not bin_public.iot_available:
            return None

        ground_truth = self._store.get_bin_ground_truth(bin_public.bin_id)
        actual_fill_pct = ground_truth.actual_fill_pct

        if bin_public.bin_id not in _FAULTY_SENSOR_BIN_IDS:
            reading = self._healthy_reading(
                bin_public.bin_id, tick_number, actual_fill_pct
            )
        else:
            reading = self._faulty_reading(bin_public.bin_id, actual_fill_pct)

        return Observation(
            observation_id=f"OBS-{bin_public.bin_id}-{tick_number}",
            timestamp=sim_datetime_iso,
            bin_id=bin_public.bin_id,
            sensor_reading_pct=reading,
        )

    def _healthy_reading(
        self, bin_id: str, tick_number: int, actual_fill_pct: float
    ) -> float:
        """
        Normal measurement noise: a small, deterministic-per-tick offset
        around the actual value. Not a correction, not smoothing -- a
        single noisy read, exactly as a real sensor would produce.
        """
        rng = _seeded_random(bin_id, "healthy", str(tick_number))
        noise = rng.uniform(*_HEALTHY_NOISE_RANGE_PCT)
        reading = actual_fill_pct + noise
        return round(max(0.0, min(100.0, reading)), 1)

    def _faulty_reading(self, bin_id: str, actual_fill_pct: float) -> float:
        """
        Systematic bias fault: a fixed (per-bin, constant across ticks)
        negative offset applied to the actual value. The bias magnitude is
        deterministic per bin_id, not re-rolled every tick -- a faulty
        sensor is consistently wrong in the same direction, not randomly
        wrong each time, matching the Phase 4 spec's example (actual 82%,
        faulty reading 61%: a constant systematic under-report).
        """
        rng = _seeded_random(bin_id, "fault_bias")
        bias = rng.uniform(*_FAULT_BIAS_RANGE_PCT)
        reading = actual_fill_pct + bias
        return round(max(0.0, min(100.0, reading)), 1)
