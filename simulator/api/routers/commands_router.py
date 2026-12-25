"""Thin command endpoints that execute caller-supplied instructions only."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from api.routers import benchmark_router
from api.schemas.command_schemas import (
    CollectRequest,
    CommandResponse,
    DispatchRequest,
    MoveRequest,
    ReturnToDepotRequest,
    RouteRequest,
)
from commands.command_engine import CommandResult

router = APIRouter()


def _http_response(result: CommandResult) -> CommandResponse | JSONResponse:
    response = CommandResponse(
        accepted=result.accepted,
        command_id=result.command_id,
        command_type=result.command_type,
        detail=result.detail,
        reason_code=result.reason_code,
        path=result.path,
        collected_weight_kg=result.collected_weight_kg,
    )
    if result.accepted:
        return response
    return JSONResponse(status_code=409, content=response.model_dump(mode="json"))


@router.post("/dispatch", response_model=CommandResponse)
def post_dispatch(request: Request, body: DispatchRequest) -> CommandResponse | JSONResponse:
    with request.app.state.run_lock:
        return _http_response(
            request.app.state.command_engine.dispatch(body.truck_id, body.target_node_id)
        )


@router.post("/route", response_model=CommandResponse)
def post_route(request: Request, body: RouteRequest) -> CommandResponse | JSONResponse:
    with request.app.state.run_lock:
        return _http_response(request.app.state.command_engine.route(body.truck_id, body.path))


@router.post("/move", response_model=CommandResponse)
def post_move(request: Request, body: MoveRequest) -> CommandResponse | JSONResponse:
    with request.app.state.run_lock:
        return _http_response(request.app.state.command_engine.move(body.truck_id))


@router.post("/collect", response_model=CommandResponse)
def post_collect(request: Request, body: CollectRequest) -> CommandResponse | JSONResponse:
    with request.app.state.run_lock:
        result = request.app.state.command_engine.collect(body.truck_id, body.bin_id)
        if result.accepted:
            benchmark_router.maybe_finish_manual_run(request.app)
        return _http_response(result)


@router.post("/return-to-depot", response_model=CommandResponse)
def post_return_to_depot(
    request: Request, body: ReturnToDepotRequest
) -> CommandResponse | JSONResponse:
    with request.app.state.run_lock:
        return _http_response(
            request.app.state.command_engine.return_to_depot(body.truck_id, body.path)
        )
