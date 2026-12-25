"""Factual snapshot builders for benchmark runs. Uses public data and the existing stores only."""
from typing import Any

from config.settings import settings
from benchmark.run_metrics import movement_estimates
from evaluation.reporting import build_report
from events.event import EventType


def factual_report(app) -> dict[str, Any]:
    return build_report(
        clock=app.state.clock,
        city_graph=app.state.city_graph,
        trucks=app.state.trucks,
        event_store=app.state.event_store,
        observation_store=app.state.observation_store,
        scenario_engine=app.state.scenario_engine,
    )


def public_facts(app) -> dict[str, Any]:
    """Same public data the HTTP endpoints expose. Never includes hidden ground truth."""
    graph = app.state.city_graph
    clock = app.state.clock
    nodes = graph.nodes
    city = {
        "nodes": [
            {"node_id": n.node_id, "name": n.name, "location_type": n.location_type.value,
             "lat": n.lat, "lng": n.lng}
            for n in graph.list_nodes()
        ],
        "roads": [
            {"road_id": r.road_id, "start_node": r.start_node, "end_node": r.end_node,
             "distance_km": r.distance_km, "road_type": r.road_type.value,
             "lane_count": r.lane_count, "speed_limit_kmph": r.speed_limit_kmph,
             "normal_travel_time_min": r.normal_travel_time_min,
             "current_travel_time_min": r.current_travel_time_min,
             "traffic_state": r.traffic_state.value, "road_status": r.road_status.value,
             "one_way": r.one_way, "geometry": r.geometry, "distance_source": r.distance_source}
            for r in graph.list_roads()
        ],
        "clock": {
            "sim_datetime": clock.sim_datetime.isoformat(),
            "day_of_week": clock.day_of_week.value,
            "month": clock.month,
            "season": clock.season.value,
            "tick_number": clock.tick_number,
        },
        "weather": app.state.world_event_engine.weather,
    }
    bins = [
        {"bin_id": b.bin_id,
         "location": {"node_id": b.node_id, "lat": nodes[b.node_id].lat, "lng": nodes[b.node_id].lng},
         "capacity_kg": b.capacity_kg, "location_type": b.location_type.value,
         "iot_available": b.iot_available, "sensor_id": b.sensor_id,
         "last_observation_time": b.last_observation_time}
        for b in app.state.bins
    ]
    trucks = [
        {"truck_id": t.truck_id, "capacity_kg": t.capacity_kg, "current_load_kg": t.current_load_kg,
         "current_location": {"node_id": t.current_node_id,
                              "lat": nodes[t.current_node_id].lat, "lng": nodes[t.current_node_id].lng},
         "vehicle_type": t.vehicle_type.value, "status": t.status.value, "speed_kmph": t.speed_kmph}
        for t in app.state.trucks
    ]
    observations = [
        {"observation_id": o.observation_id, "timestamp": o.timestamp, "bin_id": o.bin_id,
         "sensor_reading_pct": o.sensor_reading_pct}
        for o in app.state.observation_store.list_all()
    ]
    events = [
        {"event_id": e.event_id, "timestamp": e.timestamp, "event_type": e.event_type.value,
         "entity_id": e.entity_id, "raw_data": e.raw_data}
        for e in app.state.event_store.list_all()
    ]
    return {
        "tick": clock.tick_number,
        "sim_datetime": clock.sim_datetime.isoformat(),
        "city": city,
        "bins": bins,
        "trucks": trucks,
        "observations": observations,
        "events": events,
        "report": factual_report(app),
    }


def collected_bin_ids(app, since_index: int = 0) -> set[str]:
    """Distinct bins with a COLLECT_COMPLETED event since the run started. Public facts only."""
    events = app.state.event_store.list_all()[since_index:]
    return {
        str(event.raw_data.get("bin_id"))
        for event in events
        if event.event_type == EventType.COLLECT_COMPLETED and event.raw_data.get("bin_id")
    }


def all_bins_collected(app, since_index: int = 0) -> bool:
    return {b.bin_id for b in app.state.bins} <= collected_bin_ids(app, since_index)


def collected_weight_kg(app) -> float:
    total = 0.0
    for event in app.state.event_store.list_all():
        if event.event_type == EventType.COLLECT_COMPLETED:
            total += float(event.raw_data.get("collected_weight_kg") or 0)
    return round(total, 2)


def run_metrics(app, run: dict[str, Any]) -> dict[str, Any]:
    """Factual end-of-run measurements. No scores, ranks, or recommendations."""
    report = factual_report(app)
    end_tick = app.state.clock.tick_number
    start_tick = run["start_tick"]
    start_index = int(run.get("start_event_index", 0))
    run_events = app.state.event_store.list_all()[start_index:]
    estimates = movement_estimates(app, run_events)
    tick_length = int(getattr(app.state, "tick_length_minutes", settings.tick_length_minutes))
    return {
        **estimates,
        "end_tick": end_tick,
        "sim_ticks_advanced": end_tick - start_tick,
        "sim_end_time": app.state.clock.sim_datetime.isoformat(),
        "sim_minutes_elapsed": (end_tick - start_tick) * tick_length,
        "scenario_actions_executed": report["scenario_actions_executed"],
        "observations": report["observations"],
        "events_by_type": report["events_by_type"],
        "commands_received": report["commands_received"],
        "commands_accepted": report["commands_accepted"],
        "commands_rejected": report["commands_rejected"],
        "command_invalidations": report["command_invalidations"],
        "successful_collections": report["successful_collections"],
        "bins_collected": len(collected_bin_ids(app, run.get("start_event_index", 0))),
        "total_bins": len(app.state.bins),
        "collected_weight_kg": collected_weight_kg(app),
        "roads_blocked": report["roads_blocked"],
        "trucks_broken": report["trucks_broken"],
    }
