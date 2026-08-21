"""
Simulation control API response schemas.

CONTRACT (Phase 3 spec Section 7-8): this response may expose ONLY
clock-level information -- current simulation time and tick number.
It must NEVER gain a field derived from hidden ground truth (no fill
values, no sensor condition, no history entries). This mirrors the same
contract discipline already established in city_schemas.py, bin_schemas.py,
and truck_schemas.py.
"""

from pydantic import BaseModel


class SimulationTickResponse(BaseModel):
    tick_number: int
    sim_datetime: str
