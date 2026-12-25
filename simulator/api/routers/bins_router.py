"""
Bin read endpoint.

ISOLATION GUARANTEE: this file contains no import of the ground_truth
package, anywhere. It only ever reads request.app.state.bins (a list of
BinPublic) and request.app.state.city_graph (to resolve node lat/lng for
the location field). This is checked both by inspection (there is
literally no `ground_truth` token in this file) and by a static-analysis
test in tests/test_phase2.py.

Phase 2 scope: read-only, static seed data. No filtering, sorting by
relevance, or any computed field -- straight serialization of BinPublic
objects plus a node coordinate lookup.
"""

from fastapi import APIRouter, Request

from api.schemas.bin_schemas import BinLocationResponse, BinResponse

router = APIRouter()


@router.get("/bins", response_model=list[BinResponse])
def get_bins(request: Request) -> list[BinResponse]:
    with request.app.state.run_lock:
        bins = request.app.state.bins
        city_graph = request.app.state.city_graph
        responses = []
        for b in bins:
            node = city_graph.get_node(b.node_id)
            responses.append(
                BinResponse(
                    bin_id=b.bin_id,
                    location=BinLocationResponse(
                        node_id=node.node_id,
                        lat=node.lat,
                        lng=node.lng,
                    ),
                    capacity_kg=b.capacity_kg,
                    location_type=b.location_type,
                    iot_available=b.iot_available,
                    sensor_id=b.sensor_id,
                    last_observation_time=b.last_observation_time,
                )
            )
        return responses
