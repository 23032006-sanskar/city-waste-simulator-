"""
Phase 4 test suite.

Covers the 12 tests specified: observation generation, observation schema,
hidden truth isolation, healthy sensor behavior, faulty sensor behavior,
mixed sensor population, observation history, bin_id filtering, since
filtering, deterministic behavior, public API regression, and forbidden
intelligence leakage.

This file is a sibling to tests/test_phase1.py, tests/test_phase2.py, and
tests/test_phase3.py -- none of which is modified.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from config.settings import settings  # noqa: E402
from domain.bin import BinPublic  # noqa: E402
from engines.clock import SimClock  # noqa: E402
from engines.sensor_engine import SensorEngine  # noqa: E402
from engines.simulation_engine import SimulationEngine  # noqa: E402
from ground_truth.ground_truth_store import GroundTruthStore  # noqa: E402
from main import create_app  # noqa: E402
from observations.observation_store import ObservationStore  # noqa: E402

_BT = settings.load_bins_trucks_config()
_AREA = settings.load_area_config()
IOT_BIN_IDS = {b["bin_id"] for b in _BT["bins"] if b["iot_available"]}
FAULTY_BIN_IDS = {"B7", "B14"}
HEALTHY_IOT_BIN_IDS = IOT_BIN_IDS - FAULTY_BIN_IDS
NON_IOT_BIN_COUNT = len(_BT["bins"]) - len(IOT_BIN_IDS)


def _build_full_stack():
    """
    Builds a fresh clock/store/engine/observation_store stack directly
    from config, bypassing FastAPI entirely -- used for tests that need
    to inspect internal state unreachable through the HTTP API.
    """
    bt_config = settings.load_bins_trucks_config()
    bins = [BinPublic.from_config_entry(e) for e in bt_config["bins"]]
    ground_truth_store = GroundTruthStore.from_config(bt_config)
    clock = SimClock(
        start_datetime=settings.sim_start_datetime,
        tick_length_minutes=settings.tick_length_minutes,
    )
    observation_store = ObservationStore()
    sensor_engine = SensorEngine(ground_truth_store=ground_truth_store)
    engine = SimulationEngine(
        clock=clock,
        ground_truth_store=ground_truth_store,
        bins=bins,
        tick_length_minutes=settings.tick_length_minutes,
        sensor_engine=sensor_engine,
        observation_store=observation_store,
    )
    return engine, ground_truth_store, observation_store, bins, clock


# ---------------------------------------------------------------------------
# Test 1 -- observation generation
# ---------------------------------------------------------------------------


def test_observations_exist_after_tick():
    engine, gt_store, obs_store, bins, clock = _build_full_stack()
    assert obs_store.list_all() == []

    engine.tick()

    observations = obs_store.list_all()
    assert len(observations) == len(IOT_BIN_IDS)


def test_simulation_tick_endpoint_generates_observations():
    app = create_app()
    client = TestClient(app)

    before = client.get("/observations").json()
    assert before == []

    client.post("/simulation/tick")

    after = client.get("/observations").json()
    assert len(after) == len(IOT_BIN_IDS)


# ---------------------------------------------------------------------------
# Test 2 -- observation schema
# ---------------------------------------------------------------------------


def test_observation_response_shape():
    app = create_app()
    client = TestClient(app)
    client.post("/simulation/tick")

    body = client.get("/observations").json()
    for obs in body:
        assert set(obs.keys()) == {
            "observation_id",
            "timestamp",
            "bin_id",
            "sensor_reading_pct",
        }


# ---------------------------------------------------------------------------
# Test 3 -- hidden truth isolation
# ---------------------------------------------------------------------------


def test_observations_endpoint_contains_no_ground_truth():
    app = create_app()
    client = TestClient(app)
    client.post("/simulation/tick")
    client.post("/simulation/tick")

    body_text = client.get("/observations").text.lower()
    forbidden_terms = [
        "actual_fill",
        "actual_fill_pct",
        "actual_fill_kg",
        "actual_fill_rate",
        "actual_sensor_condition",
        "actual_last_collected_time",
        "sensor_is_faulty",
        "fault_type",
        "fault_probability",
        "sensor_confidence",
    ]
    for term in forbidden_terms:
        assert term not in body_text, (
            f"Ground truth / fault term '{term}' leaked into /observations"
        )


# ---------------------------------------------------------------------------
# Test 4 -- healthy sensor behavior
# ---------------------------------------------------------------------------


def test_healthy_sensor_reading_close_to_actual_but_not_exact():
    engine, gt_store, obs_store, bins, clock = _build_full_stack()
    engine.tick()

    gt = gt_store.get_bin_ground_truth("B1")  # B1 is HEALTHY (NORMAL)
    obs = [o for o in obs_store.list_all() if o.bin_id == "B1"][0]

    # Reading should be within the configured healthy noise band of actual.
    assert abs(obs.sensor_reading_pct - gt.actual_fill_pct) <= 2.0 + 0.01


def test_healthy_reading_deterministic_given_same_tick():
    """Same bin, same tick number, same actual fill -> same reading."""
    engine_a, gt_a, obs_a, bins_a, clock_a = _build_full_stack()
    engine_b, gt_b, obs_b, bins_b, clock_b = _build_full_stack()

    engine_a.tick()
    engine_b.tick()

    reading_a = [o for o in obs_a.list_all() if o.bin_id == "B1"][0]
    reading_b = [o for o in obs_b.list_all() if o.bin_id == "B1"][0]
    assert reading_a.sensor_reading_pct == reading_b.sensor_reading_pct


# ---------------------------------------------------------------------------
# Test 5 -- faulty sensor behavior
# ---------------------------------------------------------------------------


def test_faulty_sensor_reading_diverges_systematically_from_actual():
    engine, gt_store, obs_store, bins, clock = _build_full_stack()
    engine.tick()

    gt = gt_store.get_bin_ground_truth("B7")  # B7 is FAULTY (WRONG_READING)
    obs = [o for o in obs_store.list_all() if o.bin_id == "B7"][0]

    # Faulty reading must diverge well beyond the healthy noise band --
    # this only asserts the simulator PRODUCES divergence, never that
    # anything DETECTS it.
    divergence = abs(obs.sensor_reading_pct - gt.actual_fill_pct)
    assert divergence > 5.0


def test_faulty_bias_is_constant_across_ticks_for_same_bin():
    """A systematic bias, not per-tick random noise: the offset itself
    should be stable in direction/magnitude across ticks (allowing for the
    actual fill also changing slightly per tick)."""
    engine, gt_store, obs_store, bins, clock = _build_full_stack()

    engine.tick()
    gt1 = gt_store.get_bin_ground_truth("B7")
    obs1 = [o for o in obs_store.list_all() if o.bin_id == "B7"][-1]
    bias1 = obs1.sensor_reading_pct - gt1.actual_fill_pct

    engine.tick()
    gt2 = gt_store.get_bin_ground_truth("B7")
    obs2 = [o for o in obs_store.list_all() if o.bin_id == "B7"][-1]
    bias2 = obs2.sensor_reading_pct - gt2.actual_fill_pct

    assert abs(bias1 - bias2) < 0.5  # same systematic bias both ticks


# ---------------------------------------------------------------------------
# Test 6 -- mixed sensor population
# ---------------------------------------------------------------------------


def test_sensor_population_is_mixed_not_all_faulty():
    engine, gt_store, obs_store, bins, clock = _build_full_stack()
    engine.tick()

    healthy_count = 0
    faulty_count = 0
    for bin_id in IOT_BIN_IDS:
        gt = gt_store.get_bin_ground_truth(bin_id)
        obs = [o for o in obs_store.list_all() if o.bin_id == bin_id][0]
        divergence = abs(obs.sensor_reading_pct - gt.actual_fill_pct)
        if divergence > 5.0:
            faulty_count += 1
        else:
            healthy_count += 1

    assert faulty_count == len(FAULTY_BIN_IDS)
    assert healthy_count == len(HEALTHY_IOT_BIN_IDS)
    assert healthy_count > faulty_count  # most healthy, subset faulty


def test_non_iot_bins_produce_no_observations():
    engine, gt_store, obs_store, bins, clock = _build_full_stack()
    engine.tick()

    observed_bin_ids = {o.bin_id for o in obs_store.list_all()}
    assert observed_bin_ids == IOT_BIN_IDS


# ---------------------------------------------------------------------------
# Test 7 -- observation history
# ---------------------------------------------------------------------------


def test_multiple_ticks_produce_multiple_observations():
    engine, gt_store, obs_store, bins, clock = _build_full_stack()
    num_ticks = 4

    for _ in range(num_ticks):
        engine.tick()

    assert len(obs_store.list_all()) == len(IOT_BIN_IDS) * num_ticks


# ---------------------------------------------------------------------------
# Test 8 -- filtering by bin_id
# ---------------------------------------------------------------------------


def test_filter_observations_by_bin_id():
    app = create_app()
    client = TestClient(app)

    client.post("/simulation/tick")
    client.post("/simulation/tick")

    body = client.get("/observations", params={"bin_id": "B7"}).json()
    assert len(body) == 2
    for obs in body:
        assert obs["bin_id"] == "B7"


# ---------------------------------------------------------------------------
# Test 9 -- filtering by since timestamp
# ---------------------------------------------------------------------------


def test_filter_observations_since_timestamp():
    app = create_app()
    client = TestClient(app)

    client.post("/simulation/tick")  # tick 1
    tick2 = client.post("/simulation/tick").json()  # tick 2
    client.post("/simulation/tick")  # tick 3

    since_ts = tick2["sim_datetime"]
    body = client.get("/observations", params={"since": since_ts}).json()

    # Only observations from tick 2 and tick 3 should be included.
    assert len(body) == len(IOT_BIN_IDS) * 2
    for obs in body:
        assert obs["timestamp"] >= since_ts


# ---------------------------------------------------------------------------
# Test 10 -- deterministic behavior
# ---------------------------------------------------------------------------


def test_deterministic_observation_sequence_across_independent_runs():
    engine_a, _, obs_a, _, _ = _build_full_stack()
    engine_b, _, obs_b, _, _ = _build_full_stack()

    for _ in range(6):
        engine_a.tick()
        engine_b.tick()

    seq_a = [
        (o.observation_id, o.timestamp, o.bin_id, o.sensor_reading_pct)
        for o in obs_a.list_all()
    ]
    seq_b = [
        (o.observation_id, o.timestamp, o.bin_id, o.sensor_reading_pct)
        for o in obs_b.list_all()
    ]
    assert seq_a == seq_b


# ---------------------------------------------------------------------------
# Test 11 -- public API isolation / regression
# ---------------------------------------------------------------------------


def test_bins_trucks_city_state_unaffected_by_observation_generation():
    app = create_app()
    client = TestClient(app)

    bins_before = client.get("/bins").json()
    trucks_before = client.get("/trucks").json()

    client.post("/simulation/tick")
    client.post("/simulation/tick")

    bins_after = client.get("/bins").json()
    trucks_after = client.get("/trucks").json()
    city_state = client.get("/city/state").json()

    assert bins_before == bins_after
    assert trucks_before == trucks_after
    assert len(city_state["nodes"]) == len(_AREA["nodes"])
    assert len(city_state["roads"]) == len(_AREA["roads"])

    bins_text = client.get("/bins").text.lower()
    for term in ["actual_fill", "actual_sensor_condition", "sensor_reading"]:
        assert term not in bins_text


# ---------------------------------------------------------------------------
# Test 12 -- forbidden intelligence leakage
# ---------------------------------------------------------------------------


def test_observations_endpoint_has_no_forbidden_intelligence_fields():
    app = create_app()
    client = TestClient(app)
    client.post("/simulation/tick")

    body_text = client.get("/observations").text.lower()
    forbidden_terms = [
        "confidence",
        "estimated_fill",
        "predicted_fill",
        "risk",
        "priority",
        "candidate_bins",
        "assigned_truck",
        "optimized_route",
        "reroute_recommended",
        "sensor_confidence",
        "sensor_fault_detected",
    ]
    for term in forbidden_terms:
        assert term not in body_text, (
            f"Forbidden intelligence-layer term '{term}' leaked into /observations"
        )


def test_observations_router_does_not_import_ground_truth():
    router_source = Path("api/routers/observations_router.py").read_text()
    forbidden_import_patterns = ["import ground_truth", "from ground_truth"]
    for pattern in forbidden_import_patterns:
        assert pattern not in router_source, (
            f"observations_router.py contains a forbidden import pattern: '{pattern}'"
        )


def test_sensor_engine_has_no_intelligence_logic():
    """
    Static-analysis-style check: the sensor engine's source must never
    reference confidence/estimation/detection concepts as actual
    implementation. This test's own assertion strings are the only
    legitimate place those words may appear system-wide outside of
    docstrings explicitly disclaiming them.
    """
    source = Path("engines/sensor_engine.py").read_text().lower()
    forbidden_implementation_patterns = [
        "def estimate",
        "def predict",
        "def calculate_confidence",
        "def detect_fault",
        "def classify_fault",
        "confidence =",
        "risk =",
        "priority =",
    ]
    for pattern in forbidden_implementation_patterns:
        assert pattern not in source, (
            f"sensor_engine.py appears to implement forbidden logic: '{pattern}'"
        )


# ---------------------------------------------------------------------------
# Phase 1 / 2 / 3 regression check specific to Phase 4's main.py wiring
# ---------------------------------------------------------------------------


def test_phase1_2_3_endpoints_unaffected_by_phase4_wiring():
    app = create_app()
    client = TestClient(app)

    assert client.get("/health").status_code == 200

    city_state = client.get("/city/state").json()
    assert len(city_state["nodes"]) == len(_AREA["nodes"])
    assert len(city_state["roads"]) == len(_AREA["roads"])

    assert len(client.get("/bins").json()) == len(_BT["bins"])
    assert len(client.get("/trucks").json()) == len(_BT["trucks"])

    tick_resp = client.post("/simulation/tick").json()
    assert tick_resp["tick_number"] == 1
    assert set(tick_resp.keys()) == {"tick_number", "sim_datetime"}
