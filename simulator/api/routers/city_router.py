from fastapi import APIRouter, Request

from api.schemas.city_schemas import (
    CityStateResponse,
    ClockResponse,
    NodeResponse,
    RoadResponse,
)

router = APIRouter()


@router.get("/city/state", response_model=CityStateResponse)
def get_city_state(request: Request) -> CityStateResponse:
    with request.app.state.run_lock:
        graph = request.app.state.city_graph
        clock = request.app.state.clock

        nodes = [
            NodeResponse(
                node_id=n.node_id,
                name=n.name,
                location_type=n.location_type,
                lat=n.lat,
                lng=n.lng,
            )
            for n in graph.list_nodes()
        ]

        roads = [
            RoadResponse(
                road_id=r.road_id,
                start_node=r.start_node,
                end_node=r.end_node,
                distance_km=r.distance_km,
                road_type=r.road_type,
                lane_count=r.lane_count,
                speed_limit_kmph=r.speed_limit_kmph,
                normal_travel_time_min=r.normal_travel_time_min,
                current_travel_time_min=r.current_travel_time_min,
                traffic_state=r.traffic_state,
                road_status=r.road_status,
            )
            for r in graph.list_roads()
        ]

        clock_response = ClockResponse(
            sim_datetime=clock.sim_datetime.isoformat(),
            day_of_week=clock.day_of_week,
            month=clock.month,
            season=clock.season,
            tick_number=clock.tick_number,
        )

        return CityStateResponse(
            nodes=nodes,
            roads=roads,
            clock=clock_response,
            weather=request.app.state.world_event_engine.weather,
        )
