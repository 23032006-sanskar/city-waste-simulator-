"""Manual raw-disturbance injection. These controls never make decisions."""
from typing import Any, Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from domain.enums import TrafficState

router = APIRouter()


class ControlEventRequest(BaseModel):
    action: Literal["block_road", "traffic_change", "accident", "truck_breakdown", "weather_change", "bin_waste_dump"]
    params: dict[str, Any]


class ControlEventBatchRequest(BaseModel):
    events: list[ControlEventRequest] = Field(max_length=200)


def _apply_control_event(engine, item: ControlEventRequest):
    p = item.params
    if item.action == "block_road":
        return engine.block_road(p["road_id"], p.get("reason", "MANUAL"))
    if item.action == "traffic_change":
        return engine.change_traffic(p["road_id"], TrafficState(p["traffic_state"]), float(p["current_travel_time_min"]))
    if item.action == "accident":
        return engine.record_accident(p["road_id"], p.get("description", "MANUAL"))
    if item.action == "truck_breakdown":
        return engine.break_truck(p["truck_id"], p.get("reason", "MANUAL"))
    if item.action == "bin_waste_dump":
        return engine.dump_waste_on_bin(p["bin_id"], float(p["added_kg"]), p.get("reason", "MANUAL"))
    return engine.change_weather(p["weather"])


def _outcome(engine, index: int, item: ControlEventRequest) -> dict[str, Any]:
    """Run one raw disturbance and report its factual result. A bad item does not stop the rest."""
    try:
        event = _apply_control_event(engine, item)
    except (KeyError, ValueError, TypeError, OverflowError) as error:
        return {"index": index, "action": item.action, "accepted": False, "error": f"Invalid control parameters: {error}"}
    return {
        "index": index,
        "action": item.action,
        "accepted": True,
        "event_id": event.event_id,
        "event_type": event.event_type,
        "timestamp": event.timestamp,
    }


@router.post("/controls/event")
def inject_event(request: Request, body: ControlEventRequest) -> dict[str, Any]:
    with request.app.state.run_lock:
        outcome = _outcome(request.app.state.world_event_engine, 0, body)
    if not outcome["accepted"]:
        raise HTTPException(status_code=422, detail=outcome["error"])
    return {key: outcome[key] for key in ("event_id", "event_type", "timestamp")}


@router.post("/controls/events")
def inject_events(request: Request, body: ControlEventBatchRequest) -> dict[str, Any]:
    """Apply each raw disturbance in order. Items are independent."""
    engine = request.app.state.world_event_engine
    with request.app.state.run_lock:
        results = [_outcome(engine, index, item) for index, item in enumerate(body.events)]
    accepted = sum(1 for result in results if result["accepted"])
    return {"accepted": accepted, "rejected": len(results) - accepted, "results": results}
