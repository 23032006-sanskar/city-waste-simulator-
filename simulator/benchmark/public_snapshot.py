"""Decision-safe public world snapshot for the v1 integration contract.

This module builds only public facts. It never reads the ground-truth store,
the evaluator report, future scenario schedule, or internal seeds.
"""

from typing import Any, Optional

from api.schemas.v1_schemas import ALLOWED_COMMAND_TYPES, CONTRACT_VERSION
from config.settings import settings


def with_timezone_offset(timestamp: str) -> str:
    """Attach the configured offset to a naive simulation timestamp."""
    text = str(timestamp)
    if text.endswith("Z") or "+" in text[10:] or "-" in text[10:]:
        return text
    return text + settings.timezone_offset


def active_run_for(app) -> Optional[dict]:
    store = getattr(app.state, "run_store", None)
    if store is None:
        return None
    return next((run for run in store.list() if run.get("status") == "running"), None)


def build_public_snapshot(
    app,
    *,
    run_id: Optional[str] = None,
    scenario_id: Optional[str] = None,
) -> dict[str, Any]:
    graph = app.state.city_graph
    clock = app.state.clock
    nodes = graph.nodes
    run = active_run_for(app)
    if run_id is None:
        run_id = run["run_id"] if run is not None else "AD-HOC"
    scenario = app.state.scenario_engine.scenario
    if scenario_id is None:
        if scenario is not None:
            scenario_id = scenario.scenario_id
        elif run is not None:
            scenario_id = run.get("scenario_id")

    city = {
        "nodes": [
            {
                "node_id": n.node_id,
                "name": n.name,
                "location_type": n.location_type.value,
                "lat": n.lat,
                "lng": n.lng,
            }
            for n in graph.list_nodes()
        ],
        "roads": [
            {
                "road_id": r.road_id,
                "start_node": r.start_node,
                "end_node": r.end_node,
                "distance_km": r.distance_km,
                "road_type": r.road_type.value,
                "lane_count": r.lane_count,
                "speed_limit_kmph": r.speed_limit_kmph,
                "normal_travel_time_min": r.normal_travel_time_min,
                "current_travel_time_min": r.current_travel_time_min,
                "traffic_state": r.traffic_state.value,
                "road_status": r.road_status.value,
                "one_way": r.one_way,
                "geometry": r.geometry,
                "distance_source": r.distance_source,
            }
            for r in graph.list_roads()
        ],
        "weather": app.state.world_event_engine.weather,
    }
    bins = [
        {
            "bin_id": b.bin_id,
            "location": {
                "node_id": b.node_id,
                "lat": nodes[b.node_id].lat,
                "lng": nodes[b.node_id].lng,
            },
            "capacity_kg": b.capacity_kg,
            "location_type": b.location_type.value,
            "iot_available": b.iot_available,
            "sensor_id": b.sensor_id,
            "last_observation_time": b.last_observation_time,
            "waste_type": b.waste_type,
            "access_status": b.access_status,
        }
        for b in app.state.bins
    ]
    command_engine = app.state.command_engine
    trucks = [
        {
            "truck_id": t.truck_id,
            "capacity_kg": t.capacity_kg,
            "current_load_kg": t.current_load_kg,
            "current_location": {
                "node_id": t.current_node_id,
                "lat": nodes[t.current_node_id].lat,
                "lng": nodes[t.current_node_id].lng,
            },
            "vehicle_type": t.vehicle_type.value,
            "status": t.status.value,
            "speed_kmph": t.speed_kmph,
            "route_version": command_engine.route_version(t.truck_id),
            "remaining_route": command_engine.remaining_route(t.truck_id),
        }
        for t in app.state.trucks
    ]
    depots = [
        {
            "node_id": n.node_id,
            "name": n.name,
            "lat": n.lat,
            "lng": n.lng,
            "status": "OPEN" if app.state.world_event_engine.depot_open else "CLOSED",
        }
        for n in graph.list_nodes()
        if n.location_type.value == "DEPOT"
    ]
    observations = [
        {
            "sequence": o.sequence,
            "observation_id": o.observation_id,
            "timestamp": with_timezone_offset(o.timestamp),
            "bin_id": o.bin_id,
            "sensor_reading_pct": o.sensor_reading_pct,
            "source": o.source,
        }
        for o in app.state.observation_store.list_all()
    ]
    events = [
        {
            "sequence": e.sequence,
            "event_id": e.event_id,
            "timestamp": with_timezone_offset(e.timestamp),
            "event_type": e.event_type.value,
            "entity_id": e.entity_id,
            "raw_data": e.raw_data,
        }
        for e in app.state.event_store.list_all()
    ]
    world_version = getattr(app.state, "world_version", None)
    return {
        "contract_version": CONTRACT_VERSION,
        "run_id": run_id,
        "scenario_id": scenario_id,
        "tick": clock.tick_number,
        "sim_time": with_timezone_offset(clock.sim_datetime.isoformat()),
        "world_version": world_version.value if world_version is not None else 0,
        "simulator_version": settings.simulator_version,
        "city": city,
        "bins": bins,
        "trucks": trucks,
        "depots": depots,
        "observations": observations,
        "events": events,
        "constraints": {
            "tick_length_minutes": int(getattr(app.state, "tick_length_minutes", settings.tick_length_minutes)),
            "timezone_offset": settings.timezone_offset,
            "allowed_command_types": list(ALLOWED_COMMAND_TYPES),
            "cursor_field": "sequence",
            "horizon": "CURRENT_STATE_ONLY",
        },
    }


def build_world_changes(app, since_sequence: int) -> dict[str, Any]:
    """Incremental public read: events and observations after a sequence cursor plus current state."""
    snapshot = build_public_snapshot(app)
    events = [item for item in snapshot["events"] if item["sequence"] > since_sequence]
    observations = [item for item in snapshot["observations"] if item["sequence"] > since_sequence]
    return {
        "contract_version": snapshot["contract_version"],
        "run_id": snapshot["run_id"],
        "scenario_id": snapshot["scenario_id"],
        "tick": snapshot["tick"],
        "sim_time": snapshot["sim_time"],
        "world_version": snapshot["world_version"],
        "since_sequence": since_sequence,
        "events": events,
        "observations": observations,
        "bins": snapshot["bins"],
        "trucks": snapshot["trucks"],
        "city": snapshot["city"],
        "depots": snapshot["depots"],
    }
