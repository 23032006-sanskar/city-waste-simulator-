"""
City Waste Simulator -- environment / problem generator API.

Phases 1-8 plus the v1 integration-contract upgrade are implemented:
  - static city graph, simulation clock, public bins/trucks/observations/events
  - isolated hidden ground-truth store (never exposed by any router)
  - deterministic scenarios and raw world disturbances
  - mechanical command execution (no route selection, scoring, estimation or
    optimisation). See ``/api/v1/world/snapshot`` and ``contracts/``.
"""

import hmac
import logging
import threading
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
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
from api.routers.v1 import (
    admin_router as v1_admin_router,
    commands_router as v1_commands_router,
    events_router as v1_events_router,
    observations_router as v1_observations_router,
    runs_router as v1_runs_router,
    scenarios_router as v1_scenarios_router,
    world_router as v1_world_router,
)
from benchmark import run_store
from benchmark.run_manager import recover_interrupted_runs
from commands.command_engine import CommandEngine
from commands.contract_service import ContractCommandService
from config.settings import settings
from domain.bin import BinPublic
from domain.city_graph import CityGraph
from domain.truck import TruckPublic
from engines.clock import SimClock
from engines.sensor_engine import SensorEngine
from engines.simulation_engine import SimulationEngine
from engines.world_version import WorldVersion
from events.event_store import EventStore
from events.world_event_engine import WorldEventEngine
from ground_truth.ground_truth_store import GroundTruthStore
from observations.observation_store import ObservationStore
from scenarios.scenario_engine import ScenarioEngine
from scenarios.scenario_loader import ScenarioLoader
from security.ratelimit import RateLimiter

logger = logging.getLogger("city_waste_simulator")


def _init_simulator_state(app: FastAPI) -> None:
    """Build a clean world and attach it to app.state. Also used by reset and profile activation."""
    world = getattr(app.state, "profile_world", None)
    if world is not None:
        area_config = world["area"]
        bins_trucks_config = world["bins_trucks"]
        tick_length = int(world.get("tick_length_minutes", settings.tick_length_minutes))
        profile_info = dict(world.get("profile_info") or {})
        faulty_bin_ids = set()
    else:
        area_config = settings.load_area_config()
        bins_trucks_config = settings.load_bins_trucks_config()
        tick_length = settings.tick_length_minutes
        profile_info = {
            "profile_id": "bhubaneswar-demo",
            "name": "Bhubaneswar demo (built-in config)",
            "version": "1.0.0",
            "crs": "EPSG:4326",
            "source_format": "yaml",
            "ground_truth_source": "config_seed",
        }
        faulty_bin_ids = {"B7", "B14"}

    city_graph = CityGraph.from_config(area_config)
    bins = [BinPublic.from_config_entry(entry) for entry in bins_trucks_config.get("bins", [])]
    trucks = [TruckPublic.from_config_entry(entry) for entry in bins_trucks_config.get("trucks", [])]

    for b in bins:
        if b.node_id not in city_graph.nodes:
            raise ValueError(f"Bin {b.bin_id} references unknown node_id {b.node_id}")
    for t in trucks:
        if t.current_node_id not in city_graph.nodes:
            raise ValueError(f"Truck {t.truck_id} references unknown node_id {t.current_node_id}")

    clock = SimClock(
        start_datetime=settings.sim_start_datetime,
        tick_length_minutes=tick_length,
    )
    world_version = WorldVersion()
    ground_truth_store = GroundTruthStore.from_config(bins_trucks_config)
    observation_store = ObservationStore()
    event_store = EventStore(world_version=world_version)
    sensor_engine = SensorEngine(
        ground_truth_store=ground_truth_store,
        faulty_bin_ids=faulty_bin_ids,
    )

    world_event_engine = WorldEventEngine(
        clock=clock,
        city_graph=city_graph,
        trucks=trucks,
        event_store=event_store,
        bins=bins,
        bin_waste_adder=lambda bin_id, kg, capacity_kg: ground_truth_store.add_waste(
            bin_id, kg, capacity_kg
        ),
        ground_truth_store=ground_truth_store,
        observation_store=observation_store,
        world_version=world_version,
    )
    scenario_engine = ScenarioEngine(
        loader=ScenarioLoader(city_graph=city_graph, trucks=trucks, bins=bins),
        world_event_engine=world_event_engine,
        world_version=world_version,
    )
    depot_node_id = next(
        (n.node_id for n in city_graph.list_nodes() if n.location_type.value == "DEPOT"),
        "N10",
    )
    command_engine = CommandEngine(
        clock=clock,
        city_graph=city_graph,
        trucks=trucks,
        bins=bins,
        ground_truth_store=ground_truth_store,
        event_store=event_store,
        depot_node_id=depot_node_id,
        depot_open_check=lambda: app.state.world_event_engine.depot_open,
    )
    world_event_engine.register_road_block_listener(command_engine.invalidate_paths_for_road)
    world_event_engine.register_truck_status_listener(command_engine.invalidate_paths_for_truck_status)

    simulation_engine = SimulationEngine(
        clock=clock,
        ground_truth_store=ground_truth_store,
        bins=bins,
        tick_length_minutes=tick_length,
        sensor_engine=sensor_engine,
        observation_store=observation_store,
        scenario_engine=scenario_engine,
        world_version=world_version,
        rate_multiplier=lambda b: app.state.world_event_engine.get_generation_multiplier(
            b.location_type.value
        ),
    )

    app.state.city_graph = city_graph
    app.state.clock = clock
    app.state.bins = bins
    app.state.trucks = trucks
    app.state.ground_truth_store = ground_truth_store
    app.state.observation_store = observation_store
    app.state.event_store = event_store
    app.state.world_event_engine = world_event_engine
    app.state.scenario_engine = scenario_engine
    app.state.command_engine = command_engine
    app.state.simulation_engine = simulation_engine
    app.state.world_version = world_version
    app.state.tick_length_minutes = tick_length
    app.state.profile_info = profile_info
    app.state.contract_service = ContractCommandService(
        engine=command_engine,
        clock=clock,
        world_version=world_version,
        event_store=event_store,
        run_store=getattr(app.state, "run_store", None),
        scenario_id_getter=lambda: (
            app.state.scenario_engine.scenario.scenario_id
            if app.state.scenario_engine.scenario
            else None
        ),
        simulator_version=settings.simulator_version,
        state_lock=getattr(app.state, "run_lock", None),
    )


def create_app() -> FastAPI:
    app = FastAPI(
        title="City Waste Simulator",
        description=(
            "Environment / problem generator for the City Waste Simulator. "
            "No decision-making, optimization, or prediction logic lives here. "
            "v1 integration contract routes are under /api/v1."
        ),
        version=settings.simulator_version,
    )

    app.state.run_store = run_store.RunStore(run_store.RUNS_FILE)
    app.state.run_lock = threading.RLock()
    app.state.run_controls = {}
    app.state.relay_limiter = RateLimiter(settings.relay_rate_limit_per_minute)
    app.state.run_limiter = RateLimiter(settings.run_rate_limit_per_minute)
    app.state.profile_world = None
    recover_interrupted_runs(app.state.run_store)
    _init_simulator_state(app)
    app.state.reset_world = lambda: _init_simulator_state(app)

    @app.middleware("http")
    async def limit_request_size(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH"}:
            length_header = request.headers.get("content-length")
            if length_header is not None:
                try:
                    length = int(length_header)
                except ValueError:
                    return JSONResponse(status_code=400, content={"detail": "Invalid Content-Length header."})
                if length > settings.max_request_bytes:
                    return JSONResponse(status_code=413, content={"detail": "Request body is too large."})
        return await call_next(request)

    @app.middleware("http")
    async def require_api_token(request, call_next):
        token = settings.api_token
        if token and request.method not in {"GET", "HEAD", "OPTIONS"}:
            path = request.url.path
            if path not in {"/health", "/api/v1/health"}:
                header = request.headers.get("authorization", "")
                supplied = header[7:].strip() if header.lower().startswith("bearer ") else ""
                if not supplied or not hmac.compare_digest(supplied, token):
                    return JSONResponse(
                        status_code=401,
                        content={"detail": "Missing or invalid API token."},
                    )
        return await call_next(request)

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

    app.include_router(v1_admin_router.router, prefix="/api/v1", tags=["v1-admin"])
    app.include_router(v1_world_router.router, prefix="/api/v1", tags=["v1-world"])
    app.include_router(v1_observations_router.router, prefix="/api/v1", tags=["v1-observations"])
    app.include_router(v1_events_router.router, prefix="/api/v1", tags=["v1-events"])
    app.include_router(v1_commands_router.router, prefix="/api/v1", tags=["v1-commands"])
    app.include_router(v1_runs_router.router, prefix="/api/v1", tags=["v1-runs"])
    app.include_router(v1_scenarios_router.router, prefix="/api/v1", tags=["v1-scenarios"])

    app.mount(
        "/dashboard",
        StaticFiles(directory=Path(__file__).parent / "dashboard", html=True),
        name="dashboard",
    )

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/dashboard/", status_code=307)

    @app.exception_handler(Exception)
    async def unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal server error."})

    return app


app = create_app()
