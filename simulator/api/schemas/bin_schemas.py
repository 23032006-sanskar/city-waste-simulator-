"""
Bin API response schemas.

CONTRACT (Phase 2 review Section E / approval rule 7): BinResponse must
expose EXACTLY: bin_id, location, capacity_kg, location_type,
iot_available, sensor_id, last_observation_time. No fill-related,
confidence, risk, priority, or any other intelligence-layer field may
ever be added here. This mirrors the same contract discipline already
established in api/schemas/city_schemas.py (Phase 1, untouched).
"""

from typing import Optional

from pydantic import BaseModel

from domain.enums import LocationType


class BinLocationResponse(BaseModel):
    node_id: str
    lat: float
    lng: float


class BinResponse(BaseModel):
    bin_id: str
    location: BinLocationResponse
    capacity_kg: float
    location_type: LocationType
    iot_available: bool
    sensor_id: Optional[str]
    last_observation_time: Optional[str]
