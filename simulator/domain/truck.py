"""
Truck domain model.

OWNERSHIP NOTE (design doc Section E.0 / C.5): trucks have no hidden
ground-truth counterpart -- truck position/status is realistically fully
observable in the real world (unlike bin fill), so TruckPublic is the
complete model. There is no ground_truth/truck_ground_truth.py and none
is planned.

Phase 2 scope: static seed state only. No movement, dispatch, or command
execution exists yet -- current_node_id never changes after startup in
this phase.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class VehicleType(str, Enum):
    """
    Truck vehicle types (design doc Section 20). Defined here rather than
    in domain/enums.py because domain/enums.py is a frozen Phase 1 file
    that Phase 2 must not modify.
    """

    COMPACTOR = "COMPACTOR"
    MINI_TRUCK = "MINI_TRUCK"
    TIPPER = "TIPPER"


class TruckStatus(str, Enum):
    """
    Truck statuses (design doc Section 20). Only AVAILABLE is used by
    Phase 2's static seed data -- the others exist here as the complete
    enum definition but are not producible by anything in Phase 2, since
    no dispatch/movement/breakdown engine exists yet.
    """

    AVAILABLE = "AVAILABLE"
    MOVING = "MOVING"
    COLLECTING = "COLLECTING"
    RETURNING = "RETURNING"
    BROKEN = "BROKEN"
    UNAVAILABLE = "UNAVAILABLE"
    BLOCKED_ON_ROUTE = "BLOCKED_ON_ROUTE"
    DELAYED = "DELAYED"
    MAINTENANCE = "MAINTENANCE"


@dataclass
class TruckPublic:
    truck_id: str
    capacity_kg: float
    current_load_kg: float
    current_node_id: str
    vehicle_type: VehicleType
    status: TruckStatus
    speed_kmph: float
    allowed_waste_types: Optional[List[str]] = field(default=None)

    @classmethod
    def from_config_entry(cls, entry: dict) -> "TruckPublic":
        allowed = entry.get("allowed_waste_types")
        if isinstance(allowed, str):
            allowed = [part.strip() for part in allowed.split("|") if part.strip()]
        return cls(
            truck_id=entry["truck_id"],
            capacity_kg=entry["capacity_kg"],
            current_load_kg=entry["current_load_kg"],
            current_node_id=entry["current_node_id"],
            vehicle_type=VehicleType(entry["vehicle_type"]),
            status=TruckStatus(entry["status"]),
            speed_kmph=entry["speed_kmph"],
            allowed_waste_types=list(allowed) if allowed else None,
        )
