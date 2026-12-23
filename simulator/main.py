"""
Simulator service entrypoint.

PHASE 1 SCOPE (unchanged):
  - basic FastAPI app
  - static city graph (nodes + roads) loaded from config
  - simulation clock (readable, not auto-advancing)
  - GET /health
  - GET /city/state

PHASE 2 SCOPE (unchanged):
  - static bin/truck public data loaded from a sibling config file
  - isolated ground-truth store, seeded at startup, attached to
    app.state.ground_truth_store -- no router reads this attribute
  - GET /bins
  - GET /trucks

PHASE 4 SCOPE (additive):
  - SensorEngine, generating deterministic imperfect observations from
    hidden ground truth for IoT-enabled bins only
  - ObservationStore, holding generated observations (public-facing data,
    unlike ground truth)
  - GET /observations?bin_id=&since= -- exposes only observation_id,
    timestamp, bin_id, sensor_reading_pct. Never exposes hidden ground
    truth (actual_fill_pct, actual_fill_kg, actual_sensor_condition).

PHASE 5 SCOPE (additive):
  - raw append-only events and explicit world-state disturbances
  - GET /events?since=&type=, without ranking, deduplication, or decisions

PHASE 6 SCOPE (additive):
  - declarative, deterministic scenarios executed as raw world disturbances

PHASE 7 SCOPE (additive):
  - mechanical validation and execution of caller-supplied commands

TESTING TOOLS (additive):
  - benchmark runs (facts only, no scores) to time and compare external
    decision apps, and a mechanical relay that forwards public facts to an
    external decision URL and applies the commands it returns

EXPLICITLY NOT IN PHASE 1-7 (per design doc Sections A-H and
approved corrections): control panel,
evaluation, and -- per the core architectural rule -- absolutely no
sensor-fault detection, confidence scoring, fill estimation/prediction,
risk/priority scoring, candidate selection, truck assignment, VRP, A*,
route optimization, or re-routing logic. This service is an
environment/problem generator only.
"""

import threading
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from api.routers import (
    benchmark_router,
    bins_router,
    city_router,
    commands_router,
    controls_router,
    evaluation_router,
    events_router,
    health_router,
    observations_router,
    scenarios_router,
    simulation_router,
    trucks_router,
)
from benchmark import run_store
from commands.command_engine import CommandEngine
from config.settings import settings
from domain.bin import BinPublic
from domain.city_graph import CityGraph
from domain.truck import TruckPublic
from engines.clock import SimClock
from engines.sensor_engine import SensorEngine
from engines.simulation_engine import SimulationEngine
from events.event_store import EventStore
from events.world_event_engine import WorldEventEngine
from scenarios.scenario_engine import ScenarioEngine
from scenarios.scenario_loader import ScenarioLoader
from ground_truth.ground_truth_store import GroundTruthStore
from observations.observation_store import ObservationStore


def _init_simulator_state(app: FastAPI) -> None:
    """Build a clean world and attach it to app.state. Also used by POST /simulation/reset."""
    # --- Phase 1 wiring (unchanged) ---
    area_config = settings.load_area_config()

    app.state.city_graph = CityGraph.from_config(area_config)
    app.state.clock = SimClock(
        start_datetime=settings.sim_start_datetime,
        tick_length_minutes=settings.tick_length_minutes,
    )

    # --- Phase 2 wiring (unchanged) ---
    bins_trucks_config = settings.load_bins_trucks_config()

    app.state.bins = [
        BinPublic.from_config_entry(entry)
        for entry in bins_trucks_config.get("bins", [])
    ]
    app.state.trucks = [
        TruckPublic.from_config_entry(entry)
        for entry in bins_trucks_config.get("trucks", [])
    ]

    for b in app.state.bins:
        if b.node_id not in app.state.city_graph.nodes:
            raise ValueError(
                f"Bin {b.bin_id} references unknown node_id {b.node_id}"
            )
    for t in app.state.trucks:
        if t.current_node_id not in app.state.city_graph.nodes:
            raise ValueError(
                f"Truck {t.truck_id} references unknown node_id {t.current_node_id}"
            )

    # Ground truth is seeded and attached to app.state for architectural
    # symmetry with the other stores, but no router reads
    # app.state.ground_truth_store -- see bins_router.py / trucks_router.py
    # / simulation_router.py / observations_router.py, none of which
    # imports the ground_truth package at all. Only
    # engines/simulation_engine.py and engines/sensor_engine.py
    # (simulator-internal, not API routers) touch it.
    app.state.ground_truth_store = GroundTruthStore.from_config(bins_trucks_config)

    # --- Phase 3 wiring (unchanged) ---
    # --- Phase 4 wiring (additive) ---
    app.state.observation_store = ObservationStore()
    sensor_engine = SensorEngine(ground_truth_store=app.state.ground_truth_store)

    # --- Phase 5 wiring (additive) ---
    app.state.event_store = EventStore()
    app.state.world_event_engine = WorldEventEngine(
        clock=app.state.clock,
        city_graph=app.state.city_graph,
        trucks=app.state.trucks,
        event_store=app.state.event_store,
        bins=app.state.bins,
        bin_waste_adder=lambda bin_id, kg, capacity_kg: app.state.ground_truth_store.add_waste(
            bin_id, kg, capacity_kg
        ),
    )

    # --- Phase 6 wiring (additive) ---
    scenario_loader = ScenarioLoader(
        city_graph=app.state.city_graph,
        trucks=app.state.trucks,
        bins=app.state.bins,
    )
    app.state.scenario_engine = ScenarioEngine(
        loader=scenario_loader,
        world_event_engine=app.state.world_event_engine,
    )

    # --- Phase 7 wiring (additive) ---
    app.state.command_engine = CommandEngine(
        clock=app.state.clock,
        city_graph=app.state.city_graph,
        trucks=app.state.trucks,
        bins=app.state.bins,
        ground_truth_store=app.state.ground_truth_store,
        event_store=app.state.event_store,
    )

    app.state.world_event_engine.register_road_block_listener(
        app.state.command_engine.invalidate_paths_for_road
    )

    app.state.simulation_engine = SimulationEngine(
        clock=app.state.clock,
        ground_truth_store=app.state.ground_truth_store,
        bins=app.state.bins,
        tick_length_minutes=settings.tick_length_minutes,
        sensor_engine=sensor_engine,
        observation_store=app.state.observation_store,
        scenario_engine=app.state.scenario_engine,
    )


def create_app() -> FastAPI:
    app = FastAPI(
        title="City Waste Simulator",
        description=(
            "Environment / problem generator for the City Waste Simulator "
            "(Smart Waste Collection Dynamic Routing system). Contains no "
            "decision-making, optimization, or prediction logic -- see design "
            "doc Sections A-H for the enforced boundary with the intelligence service."
        ),
        version="0.9.0-plan-timer",
    )

    _init_simulator_state(app)
    app.state.reset_world = lambda: _init_simulator_state(app)
    app.state.run_store = run_store.RunStore(run_store.RUNS_FILE)
    app.state.run_lock = threading.RLock()
    app.state.run_controls = {}

    app.include_router(health_router.router, tags=["health"])
    app.include_router(city_router.router, tags=["city"])
    app.include_router(bins_router.router, tags=["bins"])
    app.include_router(trucks_router.router, tags=["trucks"])
    app.include_router(simulation_router.router, tags=["simulation"])
    app.include_router(observations_router.router, tags=["observations"])
    app.include_router(events_router.router, tags=["events"])
    app.include_router(commands_router.router, tags=["commands"])
    app.include_router(evaluation_router.router, tags=["evaluation"])
    app.include_router(scenarios_router.router, tags=["scenarios"])
    app.include_router(controls_router.router, tags=["controls"])
    app.include_router(benchmark_router.router, tags=["benchmark"])
    app.mount("/dashboard", StaticFiles(directory=Path(__file__).parent / "dashboard", html=True), name="dashboard")

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/dashboard/", status_code=307)

    return app


app = create_app()
