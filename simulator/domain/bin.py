"""
Bin domain model -- PUBLIC fields only.

OWNERSHIP NOTE (design doc Section E.0): BinPublic is WORLD STATE / metadata
that would realistically be knowable about a bin without any sensor reading
having occurred -- its id, where it is, how big it is, what kind of area
it's in, whether it has a sensor at all, and (once an observation engine
exists in a later phase) when it was last observed.

This model must NEVER gain a fill-related field (current fill, estimated
fill, predicted fill, etc.). Fill state lives exclusively in
ground_truth/bin_ground_truth.py, which this module does not import and
has no knowledge of.
"""

from dataclasses import dataclass
from typing import Optional

from domain.enums import LocationType


@dataclass
class BinPublic:
    bin_id: str
    node_id: str
    capacity_kg: float
    location_type: LocationType
    iot_available: bool
    sensor_id: Optional[str]
    last_observation_time: Optional[str]  # ISO datetime string, or None --
    # Phase 2 has no observation engine, so this is null for every bin
    # (see config/bins_trucks_config.yaml and design review F7). It is
    # typed as Optional[str] rather than Optional[datetime] to avoid
    # implying a richer temporal API than anything in Phase 2 actually
    # produces or consumes.
    waste_type: str = "MIXED"
    access_status: str = "ACCESSIBLE"

    @classmethod
    def from_config_entry(cls, entry: dict) -> "BinPublic":
        return cls(
            bin_id=entry["bin_id"],
            node_id=entry["node_id"],
            capacity_kg=entry["capacity_kg"],
            location_type=LocationType(entry["location_type"]),
            iot_available=entry["iot_available"],
            sensor_id=entry.get("sensor_id"),
            last_observation_time=entry.get("last_observation_time"),
            waste_type=entry.get("waste_type", "MIXED"),
            access_status=entry.get("access_status", "ACCESSIBLE"),
        )
