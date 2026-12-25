"""
Truck read endpoint.

ISOLATION NOTE: trucks have no ground-truth counterpart at all (design
doc C.5) -- there is no truck_ground_truth module anywhere in this
project, so there is nothing to accidentally import here. This file only
reads request.app.state.trucks and request.app.state.city_graph.

Phase 7 addition: this remains a read-only public view, but it now reports
physical truck position, load, and status after simulator commands or raw
world disturbances have changed them.
"""

from fastapi import APIRouter, Request

from api.schemas.truck_schemas import TruckLocationResponse, TruckResponse

router = APIRouter()


@router.get("/trucks", response_model=list[TruckResponse])
def get_trucks(request: Request) -> list[TruckResponse]:
    with request.app.state.run_lock:
        trucks = request.app.state.trucks
        city_graph = request.app.state.city_graph
        responses = []
        for t in trucks:
            node = city_graph.get_node(t.current_node_id)
            responses.append(
                TruckResponse(
                    truck_id=t.truck_id,
                    capacity_kg=t.capacity_kg,
                    current_load_kg=t.current_load_kg,
                    current_location=TruckLocationResponse(
                        node_id=node.node_id,
                        lat=node.lat,
                        lng=node.lng,
                    ),
                    vehicle_type=t.vehicle_type,
                    status=t.status,
                    speed_kmph=t.speed_kmph,
                )
            )
        return responses
