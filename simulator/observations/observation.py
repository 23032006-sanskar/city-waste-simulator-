"""
Observation model.

This is what the simulated sensor REPORTED -- not what is physically
true. Per Phase 4 spec Section 8, this model contains exactly:
observation_id, timestamp, bin_id, sensor_reading_pct. It must NEVER gain
a hidden-ground-truth field (actual_fill_pct, actual_fill_kg,
actual_sensor_condition, actual_fill_rate_pct_per_min) or an
intelligence-layer field (confidence, estimated_fill, predicted_fill,
risk, priority). This model is intentionally as bare as the Phase 4 spec
allows -- richer fields from the originally-approved design doc (C.3:
entity_type, sensor_status_observed, iot_available) were deliberately
left out of Phase 4, since the spec's own example response (Section 10)
uses exactly these four fields and Section 8 says not to add complexity
beyond what's required.
"""

from dataclasses import dataclass


@dataclass
class Observation:
    observation_id: str
    timestamp: str  # ISO datetime string (simulation time, not wall-clock)
    bin_id: str
    sensor_reading_pct: float
