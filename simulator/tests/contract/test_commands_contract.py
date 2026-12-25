"""v1 command contract: validation, idempotency, stale versions and physical rules."""

import json

from tests.v1_helpers import (
    PATH_T1_TO_B1,
    make_app_client,
    make_command,
    make_decision,
    send_decision,
    snapshot,
    start_v1_run,
    tick,
    walk_t1_to_b1,
)


def _setup(tmp_path, monkeypatch, scenario_name=None):
    app, client = make_app_client(tmp_path, monkeypatch)
    run = start_v1_run(client, scenario_name=scenario_name)
    return app, client, run


def test_valid_contract_flow_dispatch_route_move_collect(tmp_path, monkeypatch):
    app, client, run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    response = send_decision(client, snap, [
        make_command(snap, "C-DISPATCH", "DISPATCH_TRUCK", target_node_id="N2"),
        make_command(snap, "C-ROUTE", "SET_ROUTE", route={"stop_ids": ["B1"], "road_node_path": PATH_T1_TO_B1}),
    ], decision_id="DEC-A")
    assert response.status_code == 200
    body = response.json()
    assert body["summary"] == {"received": 2, "accepted": 2, "rejected": 0, "executed": 2, "replayed": 0}
    route_result = body["results"][1]
    assert route_result["command_id"] == "C-ROUTE"
    assert route_result["type"] == "SET_ROUTE"
    assert route_result["accepted"] is True and route_result["executed"] is True
    assert route_result["resulting_route_version"] == 1
    assert route_result["resulting_truck_state"]["status"] == "MOVING"
    assert route_result["event_sequence"] >= 1
    assert route_result["sim_time"].endswith("+05:30")

    moves = 0
    while True:
        snap = snapshot(client)
        truck = next(t for t in snap["trucks"] if t["truck_id"] == "T1")
        if truck["status"] == "AVAILABLE":
            break
        move = send_decision(client, snap, [
            make_command(snap, f"C-MOVE-{moves}", "MOVE_ONE_STEP"),
        ], decision_id=f"DEC-MOVE-{moves}")
        assert move.status_code == 200
        assert move.json()["results"][0]["accepted"] is True
        moves += 1
        tick(client)
        assert moves <= 10
    assert moves == len(PATH_T1_TO_B1) - 1
    snap = snapshot(client)
    truck = next(t for t in snap["trucks"] if t["truck_id"] == "T1")
    assert truck["current_location"]["node_id"] == "N2"
    assert truck["route_version"] == 2  # route commit + path completion
    collect = send_decision(client, snap, [
        make_command(snap, "C-COLLECT", "COLLECT_BIN", bin_id="B1"),
    ], decision_id="DEC-COLLECT", done=True)
    assert collect.status_code == 200
    result = collect.json()["results"][0]
    assert result["accepted"] is True and result["executed"] is True
    assert result["reason_code"] is None
    load = result["resulting_truck_state"]["current_load_kg"]
    assert load > 0
    events = client.get("/api/v1/events").json()
    assert any(e["event_type"] == "COLLECT_COMPLETED" and e["raw_data"]["command_id"] == "C-COLLECT" for e in events)


def test_duplicate_collect_retry_does_not_collect_twice(tmp_path, monkeypatch):
    app, client, run = _setup(tmp_path, monkeypatch)
    walk_t1_to_b1(client)
    snap = snapshot(client)
    command = make_command(snap, "C-COLLECT-DUP", "COLLECT_BIN", bin_id="B1")
    decision = make_decision(snap, [command], decision_id="DEC-DUP", done=True)
    first = client.post("/api/v1/commands", json=decision)
    assert first.status_code == 200
    first_result = first.json()["results"][0]
    assert first_result["accepted"] is True and first_result["idempotent_replay"] is False
    load_after_first = first_result["resulting_truck_state"]["current_load_kg"]
    events_after_first = len(client.get("/api/v1/events").json())
    bin_kg_after_first = app.state.ground_truth_store.get_bin_ground_truth("B1").actual_fill_kg
    assert bin_kg_after_first == 0

    second = client.post("/api/v1/commands", json=decision)
    assert second.status_code == 200
    second_result = second.json()["results"][0]
    assert second_result["idempotent_replay"] is True
    assert second_result["accepted"] is True
    assert second_result["resulting_truck_state"]["current_load_kg"] == load_after_first
    assert len(client.get("/api/v1/events").json()) == events_after_first
    collects = [
        e for e in client.get("/api/v1/events").json()
        if e["event_type"] == "COLLECT_COMPLETED" and e["raw_data"]["command_id"] == "C-COLLECT-DUP"
    ]
    assert len(collects) == 1


def test_duplicate_move_retry_does_not_move_twice_even_after_tick(tmp_path, monkeypatch):
    _app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    send_decision(client, snap, [
        make_command(snap, "M-ROUTE", "SET_ROUTE", route={"stop_ids": [], "road_node_path": PATH_T1_TO_B1}),
    ], decision_id="DEC-ROUTE")
    snap = snapshot(client)
    move_decision = make_decision(snap, [make_command(snap, "M-MOVE", "MOVE_ONE_STEP")], decision_id="DEC-MOVE")
    first = client.post("/api/v1/commands", json=move_decision)
    assert first.json()["results"][0]["accepted"] is True
    node_after_first = first.json()["results"][0]["resulting_truck_state"]["current_node_id"]
    assert node_after_first == "N11"
    tick(client)
    retry = client.post("/api/v1/commands", json=move_decision)
    assert retry.status_code == 200
    assert retry.json()["results"][0]["idempotent_replay"] is True
    assert retry.json()["results"][0]["resulting_truck_state"]["current_node_id"] == node_after_first
    assert snapshot(client)["trucks"][0]["current_location"]["node_id"] == node_after_first


def test_command_id_conflict_is_rejected(tmp_path, monkeypatch):
    _app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    first = send_decision(client, snap, [
        make_command(snap, "C-1", "DISPATCH_TRUCK", target_node_id="N4"),
    ], decision_id="DEC-1")
    assert first.json()["results"][0]["accepted"] is True
    snap = snapshot(client)
    conflict = send_decision(client, snap, [
        make_command(snap, "C-1", "DISPATCH_TRUCK", target_node_id="N5"),
    ], decision_id="DEC-2")
    assert conflict.status_code == 200
    result = conflict.json()["results"][0]
    assert result["accepted"] is False
    assert result["reason_code"] == "COMMAND_ID_CONFLICT"


def test_idempotency_key_conflict_is_rejected(tmp_path, monkeypatch):
    _app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    first = send_decision(client, snap, [
        make_command(snap, "C-1", "DISPATCH_TRUCK", target_node_id="N4", idempotency_key="SAME-KEY"),
    ], decision_id="DEC-1")
    assert first.json()["results"][0]["accepted"] is True
    snap = snapshot(client)
    second = send_decision(client, snap, [
        make_command(snap, "C-2", "DISPATCH_TRUCK", target_node_id="N4", idempotency_key="SAME-KEY"),
    ], decision_id="DEC-2")
    result = second.json()["results"][0]
    assert result["accepted"] is False
    assert result["reason_code"] == "IDEMPOTENCY_KEY_CONFLICT"


def test_stale_decision_and_run_mismatch_return_409(tmp_path, monkeypatch):
    _app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    decision = make_decision(snap, [make_command(snap, "C-1", "DISPATCH_TRUCK", target_node_id="N4")])
    tick(client)
    stale = client.post("/api/v1/commands", json=decision)
    assert stale.status_code == 409
    assert stale.json()["reason_code"] == "STALE_DECISION"
    snap = snapshot(client)
    mismatch = send_decision(client, snap, [
        make_command(snap, "C-2", "DISPATCH_TRUCK", target_node_id="N4"),
    ], run_id="RUN-999999", decision_id="DEC-MISMATCH")
    assert mismatch.status_code == 409
    assert mismatch.json()["reason_code"] == "RUN_MISMATCH"
    assert not any(
        e["raw_data"].get("command_id") == "C-2" for e in client.get("/api/v1/events").json()
    )


def test_commands_require_active_run(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    snap = snapshot(client)
    response = client.post("/api/v1/commands", json=make_decision(snap, [
        make_command(snap, "C-1", "DISPATCH_TRUCK", target_node_id="N4"),
    ]))
    assert response.status_code == 409
    assert response.json()["reason_code"] == "NO_ACTIVE_RUN"


def test_unsupported_contract_version_and_malformed_payload(tmp_path, monkeypatch):
    _app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    bad_version = send_decision(client, snap, [
        make_command(snap, "C-1", "DISPATCH_TRUCK", target_node_id="N4"),
    ], contract_version="9.9")
    assert bad_version.status_code == 422
    assert bad_version.json()["reason_code"] == "UNSUPPORTED_CONTRACT_VERSION"

    missing_bin = send_decision(client, snap, [
        {k: v for k, v in make_command(snap, "C-2", "COLLECT_BIN").items()},
    ])
    assert missing_bin.status_code == 422
    missing_field = send_decision(client, snap, [
        {k: v for k, v in make_command(snap, "C-3", "DISPATCH_TRUCK", target_node_id="N4").items() if k != "expected_route_version"},
    ])
    assert missing_field.status_code == 422
    unknown_command = send_decision(client, snap, [
        {**make_command(snap, "C-4", "MOVE_ONE_STEP"), "type": "TELEPORT_TRUCK"},
    ])
    assert unknown_command.status_code == 422
    bad_tick = send_decision(client, snap, [
        make_command(snap, "C-5", "DISPATCH_TRUCK", target_node_id="N4"),
    ], based_on_tick=-1)
    assert bad_tick.status_code == 422


def test_stale_route_version_is_rejected(tmp_path, monkeypatch):
    _app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    routed = send_decision(client, snap, [
        make_command(snap, "C-ROUTE", "SET_ROUTE", route={"stop_ids": [], "road_node_path": PATH_T1_TO_B1}),
    ], decision_id="DEC-ROUTE")
    assert routed.json()["results"][0]["resulting_route_version"] == 1
    snap = snapshot(client)
    stale = send_decision(client, snap, [
        make_command(snap, "C-MOVE", "MOVE_ONE_STEP", expected_route_version=0),
    ], decision_id="DEC-MOVE")
    result = stale.json()["results"][0]
    assert result["accepted"] is False
    assert result["reason_code"] == "STALE_ROUTE_VERSION"
    assert snapshot(client)["trucks"][0]["current_location"]["node_id"] == "N10"


def test_invalid_path_and_unknown_ids_are_rejected(tmp_path, monkeypatch):
    _app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    bad_edge = send_decision(client, snap, [
        make_command(snap, "C-1", "SET_ROUTE", route={"stop_ids": [], "road_node_path": ["N10", "N7"]}),
    ], decision_id="DEC-1")
    assert bad_edge.json()["results"][0]["reason_code"] == "INVALID_PATH"
    snap = snapshot(client)
    wrong_start = send_decision(client, snap, [
        make_command(snap, "C-2", "SET_ROUTE", route={"stop_ids": [], "road_node_path": ["N4", "N3"]}),
    ], decision_id="DEC-2")
    assert wrong_start.json()["results"][0]["reason_code"] == "TRUCK_NOT_AT_LOCATION"
    unknown_truck = send_decision(client, snapshot(client), [
        make_command(snapshot(client), "C-3", "DISPATCH_TRUCK", truck_id="T999", target_node_id="N4"),
    ], decision_id="DEC-3")
    assert unknown_truck.json()["results"][0]["reason_code"] == "TRUCK_NOT_FOUND"
    snap = snapshot(client)
    unknown_target = send_decision(client, snap, [
        make_command(snap, "C-4", "DISPATCH_TRUCK", target_node_id="N999"),
    ], decision_id="DEC-4")
    assert unknown_target.json()["results"][0]["reason_code"] == "INVALID_PATH"


def test_blocked_and_flooded_roads_reject_new_paths(tmp_path, monkeypatch):
    app, client, _run = _setup(tmp_path, monkeypatch)
    app.state.world_event_engine.block_road("R9", "ACCIDENT")
    snap = snapshot(client)
    blocked = send_decision(client, snap, [
        make_command(snap, "C-BLOCK", "SET_ROUTE", route={"stop_ids": [], "road_node_path": ["N10", "N4"]}),
    ], decision_id="DEC-BLOCK")
    assert blocked.json()["results"][0]["reason_code"] == "ROAD_BLOCKED"

    app.state.world_event_engine.flood_road("R11", "HEAVY_RAIN")
    snap = snapshot(client)
    road = next(r for r in snap["city"]["roads"] if r["road_id"] == "R11")
    assert road["road_status"] == "WATERLOGGED"
    flooded = send_decision(client, snap, [
        make_command(snap, "C-FLOOD", "SET_ROUTE", route={"stop_ids": [], "road_node_path": PATH_T1_TO_B1}),
    ], decision_id="DEC-FLOOD")
    assert flooded.json()["results"][0]["reason_code"] == "ROAD_IMPASSABLE"


def test_flood_invalidates_active_path_without_rerouting(tmp_path, monkeypatch):
    app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    send_decision(client, snap, [
        make_command(snap, "C-ROUTE", "SET_ROUTE", route={"stop_ids": [], "road_node_path": PATH_T1_TO_B1}),
    ], decision_id="DEC-ROUTE")
    app.state.world_event_engine.flood_road("R11", "HEAVY_RAIN")
    events = client.get("/api/v1/events").json()
    invalidation = [e for e in events if e["event_type"] == "COMMAND_INVALIDATED"]
    assert invalidation and invalidation[-1]["raw_data"]["blocked_edge"] == ["N10", "N11"]
    snap = snapshot(client)
    truck = next(t for t in snap["trucks"] if t["truck_id"] == "T1")
    assert truck["status"] == "BLOCKED_ON_ROUTE"
    assert truck["remaining_route"] == []
    move = send_decision(client, snap, [
        make_command(snap, "C-MOVE", "MOVE_ONE_STEP"),
    ], decision_id="DEC-MOVE")
    assert move.json()["results"][0]["accepted"] is False
    assert move.json()["results"][0]["reason_code"] == "TRUCK_UNAVAILABLE"


def test_one_way_road_rejects_wrong_direction(tmp_path, monkeypatch):
    app, client, _run = _setup(tmp_path, monkeypatch)
    app.state.world_event_engine.set_road_one_way("R9", True, "SCENARIO")  # R9: N4 -> N10 only
    snap = snapshot(client)
    road = next(r for r in snap["city"]["roads"] if r["road_id"] == "R9")
    assert road["one_way"] is True
    wrong = send_decision(client, snap, [
        make_command(snap, "C-WRONG", "SET_ROUTE", route={"stop_ids": [], "road_node_path": ["N10", "N4"]}),
    ], decision_id="DEC-WRONG")
    assert wrong.json()["results"][0]["reason_code"] == "WRONG_WAY"
    snap = snapshot(client)
    right = send_decision(client, snap, [
        make_command(snap, "C-RIGHT", "SET_ROUTE", route={"stop_ids": [], "road_node_path": ["N10", "N4"]}),
    ], decision_id="DEC-RIGHT")
    # still wrong way because the road starts at N4; N10->N4 is reverse
    assert right.json()["results"][0]["reason_code"] == "WRONG_WAY"


def test_capacity_location_access_and_compatibility_checks(tmp_path, monkeypatch):
    app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    wrong_location = send_decision(client, snap, [
        make_command(snap, "C-COLLECT", "COLLECT_BIN", bin_id="B1"),
    ], decision_id="DEC-COLLECT")
    assert wrong_location.json()["results"][0]["reason_code"] == "TRUCK_NOT_AT_LOCATION"

    # Capacity: drive to B1, fill truck almost to capacity first.
    walk_t1_to_b1(client)
    app.state.trucks[0].current_load_kg = app.state.trucks[0].capacity_kg - 1
    snap = snapshot(client)
    capacity = send_decision(client, snap, [
        make_command(snap, "C-CAP", "COLLECT_BIN", bin_id="B1"),
    ], decision_id="DEC-CAP")
    assert capacity.json()["results"][0]["reason_code"] == "CAPACITY_EXCEEDED"

    # Bin accessibility.
    app.state.trucks[0].current_load_kg = 0
    app.state.world_event_engine.set_bin_accessibility("B1", "INACCESSIBLE", "LOCKED")
    snap = snapshot(client)
    inaccessible = send_decision(client, snap, [
        make_command(snap, "C-INACCESS", "COLLECT_BIN", bin_id="B1"),
    ], decision_id="DEC-INACCESS")
    assert inaccessible.json()["results"][0]["reason_code"] == "BIN_INACCESSIBLE"
    app.state.world_event_engine.set_bin_accessibility("B1", "ACCESSIBLE", "OPEN")

    # Vehicle compatibility.
    app.state.trucks[0].allowed_waste_types = ["ORGANIC"]
    snap = snapshot(client)
    incompatible = send_decision(client, snap, [
        make_command(snap, "C-COMPAT", "COLLECT_BIN", bin_id="B1"),
    ], decision_id="DEC-COMPAT")
    assert incompatible.json()["results"][0]["reason_code"] == "INCOMPATIBLE_VEHICLE"
    app.state.trucks[0].allowed_waste_types = None
    collected = send_decision(client, snapshot(client), [
        make_command(snapshot(client), "C-OK", "COLLECT_BIN", bin_id="B1"),
    ], decision_id="DEC-OK")
    assert collected.json()["results"][0]["accepted"] is True


def test_delayed_maintenance_broken_and_depot_closed(tmp_path, monkeypatch):
    app, client, _run = _setup(tmp_path, monkeypatch)
    for status in ("DELAYED", "MAINTENANCE", "UNAVAILABLE"):
        app.state.world_event_engine.set_truck_status("T2", status, "TEST")
        snap = snapshot(client)
        response = send_decision(client, snap, [
            make_command(snap, f"C-D-{status}", "DISPATCH_TRUCK", truck_id="T2", target_node_id="N4"),
        ], decision_id=f"DEC-{status}")
        assert response.json()["results"][0]["accepted"] is False
        assert response.json()["results"][0]["reason_code"] == "TRUCK_UNAVAILABLE"
    app.state.world_event_engine.break_truck("T2", "ENGINE")
    snap = snapshot(client)
    broken = send_decision(client, snap, [
        make_command(snap, "C-BROKEN", "DISPATCH_TRUCK", truck_id="T2", target_node_id="N4"),
    ], decision_id="DEC-BROKEN")
    assert broken.json()["results"][0]["reason_code"] == "TRUCK_BROKEN"

    app.state.world_event_engine.set_depot_status("CLOSED", "MAINTENANCE")
    snap = snapshot(client)
    assert snap["depots"][0]["status"] == "CLOSED"
    closed = send_decision(client, snap, [
        make_command(snap, "C-DEPOT", "RETURN_TO_DEPOT"),
    ], decision_id="DEC-DEPOT")
    assert closed.json()["results"][0]["reason_code"] == "DEPOT_CLOSED"


def test_cancel_unstarted_task_only_before_first_move(tmp_path, monkeypatch):
    _app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    send_decision(client, snap, [
        make_command(snap, "C-ROUTE", "SET_ROUTE", route={"stop_ids": [], "road_node_path": PATH_T1_TO_B1}),
    ], decision_id="DEC-ROUTE")
    snap = snapshot(client)
    cancelled = send_decision(client, snap, [
        make_command(snap, "C-CANCEL", "CANCEL_UNSTARTED_TASK"),
    ], decision_id="DEC-CANCEL")
    result = cancelled.json()["results"][0]
    assert result["accepted"] is True and result["executed"] is True
    assert result["resulting_truck_state"]["status"] == "AVAILABLE"
    assert result["resulting_truck_state"]["remaining_route"] == []

    snap = snapshot(client)
    send_decision(client, snap, [
        make_command(snap, "C-ROUTE-2", "SET_ROUTE", route={"stop_ids": [], "road_node_path": PATH_T1_TO_B1}),
    ], decision_id="DEC-ROUTE-2")
    snap = snapshot(client)
    send_decision(client, snap, [
        make_command(snap, "C-MOVE", "MOVE_ONE_STEP"),
    ], decision_id="DEC-MOVE")
    snap = snapshot(client)
    too_late = send_decision(client, snap, [
        make_command(snap, "C-CANCEL-2", "CANCEL_UNSTARTED_TASK"),
    ], decision_id="DEC-CANCEL-2")
    assert too_late.json()["results"][0]["reason_code"] == "TASK_ALREADY_STARTED"


def test_command_results_contain_no_hidden_fields(tmp_path, monkeypatch):
    _app, client, _run = _setup(tmp_path, monkeypatch)
    walk_t1_to_b1(client)
    snap = snapshot(client)
    response = send_decision(client, snap, [
        make_command(snap, "C-COLLECT", "COLLECT_BIN", bin_id="B1"),
    ], decision_id="DEC-COLLECT")
    text = json.dumps(response.json()).lower() + client.get("/api/v1/world/snapshot").text.lower()
    for term in ["actual_fill", "actual_sensor_condition", "ground_truth", "confidence", "priority", "estimated_fill", "predicted_fill"]:
        assert term not in text


def test_stale_route_version_rejected_for_dispatch_and_collect(tmp_path, monkeypatch):
    _app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    stale_dispatch = send_decision(client, snap, [
        make_command(snap, "C-STALE-DISPATCH", "DISPATCH_TRUCK", target_node_id="N4", expected_route_version=1),
    ], decision_id="DEC-STALE-D")
    assert stale_dispatch.json()["results"][0]["reason_code"] == "STALE_ROUTE_VERSION"

    walk_t1_to_b1(client)
    snap = snapshot(client)
    truck = next(t for t in snap["trucks"] if t["truck_id"] == "T1")
    assert truck["route_version"] >= 1
    stale_collect = send_decision(client, snap, [
        make_command(snap, "C-STALE-COLLECT", "COLLECT_BIN", bin_id="B1", expected_route_version=0),
    ], decision_id="DEC-STALE-C")
    assert stale_collect.json()["results"][0]["reason_code"] == "STALE_ROUTE_VERSION"


def test_truck_status_change_clears_active_route(tmp_path, monkeypatch):
    app, client, _run = _setup(tmp_path, monkeypatch)
    snap = snapshot(client)
    send_decision(client, snap, [
        make_command(snap, "C-ROUTE", "SET_ROUTE", route={"stop_ids": [], "road_node_path": PATH_T1_TO_B1}),
    ], decision_id="DEC-ROUTE")
    app.state.world_event_engine.set_truck_status("T1", "BROKEN", "ENGINE")
    snap = snapshot(client)
    truck = next(t for t in snap["trucks"] if t["truck_id"] == "T1")
    assert truck["status"] == "BROKEN"
    assert truck["remaining_route"] == []
    invalidations = [e for e in client.get("/api/v1/events").json() if e["event_type"] == "COMMAND_INVALIDATED"]
    assert invalidations and invalidations[-1]["raw_data"]["reason_code"] == "TRUCK_UNAVAILABLE"
