"""
BinGroundTruth -- HIDDEN.

This model must NEVER be imported by any module under api/. See package
docstring in ground_truth/__init__.py for the isolation guarantee.

All fields here are GROUND TRUTH per design doc Section E.0: they exist to
make estimation/prediction a real problem for a future intelligence
service to solve. Phase 2 seeds these values as static data only -- no
waste-generation or sensor engine reads or mutates them yet.
"""

from dataclasses import dataclass
from enum import Enum


class SensorCondition(str, Enum):
    """
    Hidden sensor-condition ground truth (design doc Section 8). Defined
    here, not in domain/enums.py, because this is a GROUND TRUTH concept
    that must never be imported by public-facing domain models -- keeping
    it in the ground_truth package (rather than the shared enums module)
    is itself part of the isolation guarantee, not just an organizational
    choice.
    """

    NORMAL = "NORMAL"
    NOISY = "NOISY"
    STUCK = "STUCK"
    SPIKE = "SPIKE"
    DRIFT = "DRIFT"
    WRONG_READING = "WRONG_READING"
    OFFLINE = "OFFLINE"
    DELAYED = "DELAYED"


@dataclass
class BinGroundTruth:
    bin_id: str
    actual_fill_pct: float
    actual_fill_kg: float
    actual_fill_rate_pct_per_min: float
    actual_sensor_condition: SensorCondition
    actual_last_collected_time: str  # ISO datetime string

    @classmethod
    def from_config_entry(cls, entry: dict) -> "BinGroundTruth":
        return cls(
            bin_id=entry["bin_id"],
            actual_fill_pct=entry["actual_fill_pct"],
            actual_fill_kg=entry["actual_fill_kg"],
            actual_fill_rate_pct_per_min=entry["actual_fill_rate_pct_per_min"],
            actual_sensor_condition=SensorCondition(entry["actual_sensor_condition"]),
            actual_last_collected_time=entry["actual_last_collected_time"],
        )


@dataclass
class BinGroundTruthHistoryRecord:
    """
    Phase 3 addition. One append-only historical snapshot of a single
    bin's ground truth at a single tick. This is deliberately minimal --
    exactly the five fields the Phase 3 spec requires (tick_number,
    sim_datetime, bin_id, actual_fill_pct, actual_fill_kg) -- and is not
    a dataset, export format, or anything consumed by an intelligence
    service. It exists purely as the simulator's own historical record of
    what the hidden ground truth was at a given point in simulated time,
    for potential future dataset generation. Nothing reads this except
    GroundTruthStore itself and Phase 3 tests.
    """

    tick_number: int
    sim_datetime: str
    bin_id: str
    actual_fill_pct: float
    actual_fill_kg: float
