"""
Truck API response schemas.

CONTRACT (Phase 2 review Section E / approval rule 8): TruckResponse must
expose EXACTLY: truck_id, capacity_kg, current_load_kg, current_location,
vehicle_type, status, speed_kmph. No route, assignment, ETA-prediction, or
any other intelligence-layer field may ever be added here.
"""

from pydantic import BaseModel

from domain.truck import TruckStatus, VehicleType


class TruckLocationResponse(BaseModel):
    node_id: str
    lat: float
    lng: float


class TruckResponse(BaseModel):
    truck_id: str
    capacity_kg: float
    current_load_kg: float
    current_location: TruckLocationResponse
    vehicle_type: VehicleType
    status: TruckStatus
    speed_kmph: float
