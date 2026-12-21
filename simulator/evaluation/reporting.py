"""Offline, read-only aggregation of simulator records."""
from collections import Counter
from typing import Any

from domain.enums import RoadStatus
from domain.truck import TruckStatus
from events.event import EventType


def build_report(*, clock, city_graph, trucks, event_store, observation_store, scenario_engine) -> dict[str, Any]:
    """Build a factual snapshot without mutating any simulator state."""
    events = event_store.list_all()
    event_counts = Counter(event.event_type.value for event in events)
    command_events = [event for event in events if event.event_type in {
        EventType.COMMAND_EXECUTED, EventType.COMMAND_FAILED, EventType.COLLECT_COMPLETED,
    }]
    accepted = sum(event.event_type in {EventType.COMMAND_EXECUTED, EventType.COLLECT_COMPLETED}
                   for event in command_events)
    rejected = sum(event.event_type == EventType.COMMAND_FAILED for event in command_events)
    scenario = scenario_engine.scenario
    return {
        "generated_at_sim_time": clock.sim_datetime.isoformat(),
        "tick_number": clock.tick_number,
        "scenario_id": scenario.scenario_id if scenario else None,
        "scenario_actions_executed": len(getattr(scenario_engine, "_executed_indices", set())),
        "observations": len(observation_store.list_all()),
        "events_by_type": dict(sorted(event_counts.items())),
        "commands_received": len(command_events),
        "commands_accepted": accepted,
        "commands_rejected": rejected,
        "command_invalidations": event_counts[EventType.COMMAND_INVALIDATED.value],
        "successful_collections": event_counts[EventType.COLLECT_COMPLETED.value],
        "roads_blocked": sum(road.road_status == RoadStatus.BLOCKED for road in city_graph.list_roads()),
        "trucks_broken": sum(truck.status == TruckStatus.BROKEN for truck in trucks),
    }
