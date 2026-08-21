"""Command request/response schemas for mechanical simulator execution."""

from typing import List, Optional

from pydantic import BaseModel

from commands.command_engine import CommandReasonCode, CommandType


class DispatchRequest(BaseModel):
    truck_id: str
    target_node_id: str


class RouteRequest(BaseModel):
    truck_id: str
    path: List[str]


class MoveRequest(BaseModel):
    truck_id: str


class CollectRequest(BaseModel):
    truck_id: str
    bin_id: str


class ReturnToDepotRequest(BaseModel):
    truck_id: str
    path: Optional[List[str]] = None


class CommandResponse(BaseModel):
    accepted: bool
    command_id: str
    command_type: CommandType
    detail: str
    reason_code: Optional[CommandReasonCode] = None
    path: Optional[List[str]] = None
    collected_weight_kg: Optional[float] = None
