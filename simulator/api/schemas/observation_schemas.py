"""
Observation API response schema.

CONTRACT (Phase 4 spec Sections 6, 8, 10): ObservationResponse must
expose EXACTLY: observation_id, timestamp, bin_id, sensor_reading_pct. It
must NEVER gain actual_fill_pct, actual_fill_kg, actual_sensor_condition,
actual_fill_rate_pct_per_min, estimated_fill, predicted_fill, confidence,
risk, or priority. This mirrors the same contract discipline already
established in bin_schemas.py, truck_schemas.py, and city_schemas.py.
"""

from pydantic import BaseModel


class ObservationResponse(BaseModel):
    observation_id: str
    timestamp: str
    bin_id: str
    sensor_reading_pct: float
