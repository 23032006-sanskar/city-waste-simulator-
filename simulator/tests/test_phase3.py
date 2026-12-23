"""
Phase 3 test suite.

Covers the 9 tests specified in the Phase 3 requirements:
  1. clock advances
  2. fill increases per configured rate
  3. kilogram/percentage consistency
  4. 100% / capacity ceiling
  5. collection reset
  6. accumulation restarts from zero after collection
  7. historical record count
  8. ground-truth isolation (existing public endpoints unaffected)
  9. deterministic behavior across repeated runs

This file is a sibling to tests/test_phase1.py and tests/test_phase2.py,
neither of which is modified.

Each test that needs a fresh, isolated app instance builds one directly
(via main.create_app()) rather than reusing a single shared app across
tests, since Phase 3 introduces mutable state (the clock advances, ground
truth accumulates) that must not leak between test cases.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from config.settings import settings  # noqa: E402
from domain.bin import BinPublic  # noqa: E402
from engines.clock import SimClock  # noqa: E402
from engines.simulation_engine import SimulationEngine  # noqa: E402
from ground_truth.ground_truth_store import GroundTruthStore  # noqa: E402
from main import create_app  # noqa: E402

TOLERANCE = 0.01  # rounding tolerance for kg/pct cross-checks


def _build_engine_and_store():
    """
    Builds a fresh SimulationEngine + GroundTruthStore + bin list directly
    from config, bypassing the FastAPI app entirely. Used for tests that
    need to inspect internal ground-truth state, which is intentionally
    unreachable through the HTTP API.
    """
    bt_config = settings.load_bins_trucks_config()
    bins = [BinPublic.from_config_entry(e) for e in bt_config["bins"]]
    store = GroundTruthStore.from_config(bt_config)
    clock = SimClock(
        start_datetime=settings.sim_start_datetime,
        tick_length_minutes=settings.tick_length_minutes,
    )
    engine = SimulationEngine(
        clock=clock,
        ground_truth_store=store,
        bins=bins,
        tick_length_minutes=settings.tick_length_minutes,
    )
    return engine, store, bins, clock


# ---------------------------------------------------------------------------
# Test 1 -- clock advances
# ---------------------------------------------------------------------------


def test_clock_advances_on_tick():
    engine, store, bins, clock = _build_engine_and_store()

    assert clock.tick_number == 0
    initial_datetime = clock.sim_datetime

    engine.tick()

    assert clock.tick_number == 1
    elapsed = clock.sim_datetime - initial_datetime
    assert elapsed.total_seconds() == settings.tick_length_minutes * 60


def test_simulation_tick_endpoint_advances_clock():
    app = create_app()
    client = TestClient(app)

    before = client.get("/city/state").json()["clock"]["tick_number"]
    assert before == 0

    resp = client.post("/simulation/tick")
    assert resp.status_code == 200
    body = resp.json()
    assert body["tick_number"] == 1

    after = client.get("/city/state").json()["clock"]["tick_number"]
    assert after == 1


# ---------------------------------------------------------------------------
# Test 2 -- fill increases according to configured rate
# ---------------------------------------------------------------------------


def test_fill_increases_by_rate_times_elapsed_minutes():
    engine, store, bins, clock = _build_engine_and_store()

    bin_id = "B1"  # rate 0.03 %/min, initial 22%, capacity 300 kg
    gt_before = store.get_bin_ground_truth(bin_id)
    initial_pct = gt_before.actual_fill_pct
    rate = gt_before.actual_fill_rate_pct_per_min
    elapsed_minutes = settings.tick_length_minutes

    engine.tick()

    gt_after = store.get_bin_ground_truth(bin_id)
    expected_pct = min(100.0, initial_pct + rate * elapsed_minutes)
    assert abs(gt_after.actual_fill_pct - expected_pct) < TOLERANCE


# ---------------------------------------------------------------------------
# Test 3 -- kilogram / percentage consistency
# ---------------------------------------------------------------------------


def test_fill_kg_and_pct_remain_consistent_after_accumulation():
    engine, store, bins, clock = _build_engine_and_store()
    capacity_by_id = {b.bin_id: b.capacity_kg for b in bins}

    for _ in range(3):
        engine.tick()

    for gt in store.list_bin_ground_truth():
        capacity_kg = capacity_by_id[gt.bin_id]
        derived_pct = (gt.actual_fill_kg / capacity_kg) * 100.0
        assert abs(derived_pct - gt.actual_fill_pct) < TOLERANCE


# ---------------------------------------------------------------------------
# Test 4 -- 100% / capacity ceiling
# ---------------------------------------------------------------------------


def test_fill_never_exceeds_ceiling_after_many_ticks():
    engine, store, bins, clock = _build_engine_and_store()
    capacity_by_id = {b.bin_id: b.capacity_kg for b in bins}

    # Enough ticks to guarantee every bin saturates, given the highest
    # configured rate (0.14 %/min on B2) and the configured tick length.
    for _ in range(2000):
        engine.tick()

    for gt in store.list_bin_ground_truth():
        capacity_kg = capacity_by_id[gt.bin_id]
        assert gt.actual_fill_pct <= 100.0 + TOLERANCE
        assert gt.actual_fill_kg <= capacity_kg + TOLERANCE


# ---------------------------------------------------------------------------
# Test 5 -- collection reset
# ---------------------------------------------------------------------------


def test_collection_resets_fill_to_zero_and_stamps_time():
    engine, store, bins, clock = _build_engine_and_store()

    engine.tick()  # move time forward a bit first
    engine.collect("B2")

    gt = store.get_bin_ground_truth("B2")
    assert gt.actual_fill_pct == 0
    assert gt.actual_fill_kg == 0
    assert gt.actual_last_collected_time == clock.sim_datetime.isoformat()


# ---------------------------------------------------------------------------
# Test 6 -- accumulation restarts from zero after collection
# ---------------------------------------------------------------------------


def test_accumulation_restarts_from_zero_after_collection():
    engine, store, bins, clock = _build_engine_and_store()
    capacity_by_id = {b.bin_id: b.capacity_kg for b in bins}

    engine.collect("B2")
    gt_after_collection = store.get_bin_ground_truth("B2")
    assert gt_after_collection.actual_fill_kg == 0

    engine.tick()

    gt_after_tick = store.get_bin_ground_truth("B2")
    rate = gt_after_tick.actual_fill_rate_pct_per_min
    capacity_kg = capacity_by_id["B2"]
    expected_kg = (rate / 100.0) * capacity_kg * settings.tick_length_minutes
    assert abs(gt_after_tick.actual_fill_kg - expected_kg) < TOLERANCE


# ---------------------------------------------------------------------------
# Test 7 -- historical record count
# ---------------------------------------------------------------------------


def test_history_contains_one_record_per_bin_per_tick():
    engine, store, bins, clock = _build_engine_and_store()
    num_bins = len(bins)
    num_ticks = 5

    for _ in range(num_ticks):
        engine.tick()

    history = store.list_history()
    assert len(history) == num_bins * num_ticks


def test_history_records_have_correct_shape():
    engine, store, bins, clock = _build_engine_and_store()
    engine.tick()

    history = store.list_history()
    record = history[0]
    assert record.tick_number == 1
    assert record.sim_datetime == clock.sim_datetime.isoformat()
    assert record.bin_id in {b.bin_id for b in bins}
    assert isinstance(record.actual_fill_pct, float)
    assert isinstance(record.actual_fill_kg, float)


# ---------------------------------------------------------------------------
# Test 8 -- ground-truth isolation preserved
# ---------------------------------------------------------------------------


def test_bins_endpoint_still_exposes_no_ground_truth_after_ticks():
    app = create_app()
    client = TestClient(app)

    client.post("/simulation/tick")
    client.post("/simulation/tick")
    client.post("/simulation/tick")

    body_text = client.get("/bins").text.lower()
    forbidden_terms = [
        "actual_fill",
        "actual_fill_pct",
        "actual_fill_kg",
        "actual_fill_rate",
        "actual_sensor_condition",
        "actual_last_collected_time",
    ]
    for term in forbidden_terms:
        assert term not in body_text, (
            f"Ground truth term '{term}' leaked into /bins after ticking"
        )


def test_trucks_endpoint_unaffected_by_ticks():
    app = create_app()
    client = TestClient(app)

    before = client.get("/trucks").json()
    client.post("/simulation/tick")
    after = client.get("/trucks").json()

    assert before == after


def test_simulation_tick_response_contains_only_clock_fields():
    app = create_app()
    client = TestClient(app)

    resp = client.post("/simulation/tick")
    body = resp.json()
    assert set(body.keys()) == {"tick_number", "sim_datetime"}


def test_simulation_router_does_not_import_ground_truth():
    router_source = Path("api/routers/simulation_router.py").read_text()
    forbidden_import_patterns = ["import ground_truth", "from ground_truth"]
    for pattern in forbidden_import_patterns:
        assert pattern not in router_source, (
            f"simulation_router.py contains a forbidden import pattern: '{pattern}'"
        )


# ---------------------------------------------------------------------------
# Test 9 -- deterministic behavior
# ---------------------------------------------------------------------------


def test_deterministic_tick_sequence_produces_identical_history():
    engine_a, store_a, _, _ = _build_engine_and_store()
    engine_b, store_b, _, _ = _build_engine_and_store()

    for _ in range(7):
        engine_a.tick()
        engine_b.tick()

    history_a = [
        (r.tick_number, r.sim_datetime, r.bin_id, r.actual_fill_pct, r.actual_fill_kg)
        for r in store_a.list_history()
    ]
    history_b = [
        (r.tick_number, r.sim_datetime, r.bin_id, r.actual_fill_pct, r.actual_fill_kg)
        for r in store_b.list_history()
    ]

    assert history_a == history_b


def test_deterministic_sequence_with_collection_interleaved():
    engine_a, store_a, _, _ = _build_engine_and_store()
    engine_b, store_b, _, _ = _build_engine_and_store()

    def run(engine):
        engine.tick()
        engine.tick()
        engine.collect("B10")
        engine.tick()

    run(engine_a)
    run(engine_b)

    gt_a = store_a.get_bin_ground_truth("B10")
    gt_b = store_b.get_bin_ground_truth("B10")
    assert gt_a.actual_fill_kg == gt_b.actual_fill_kg
    assert gt_a.actual_fill_pct == gt_b.actual_fill_pct
    assert gt_a.actual_last_collected_time == gt_b.actual_last_collected_time


# ---------------------------------------------------------------------------
# Phase 1 / Phase 2 regression check specific to Phase 3's main.py wiring
# ---------------------------------------------------------------------------


def test_phase1_and_phase2_endpoints_unaffected_by_phase3_wiring():
    app = create_app()
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200

    area = settings.load_area_config()
    bt = settings.load_bins_trucks_config()
    city_state = client.get("/city/state").json()
    assert len(city_state["nodes"]) == len(area["nodes"])
    assert len(city_state["roads"]) == len(area["roads"])

    bins = client.get("/bins").json()
    assert len(bins) == len(bt["bins"])

    trucks = client.get("/trucks").json()
    assert len(trucks) == len(bt["trucks"])
