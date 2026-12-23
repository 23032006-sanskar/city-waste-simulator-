"""v1 decision-response command endpoint."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from api.schemas.v1_schemas import DecisionResponse, DecisionResultEnvelope

router = APIRouter()


@router.post(
    "/commands",
    response_model=DecisionResultEnvelope,
    responses={409: {"description": "State conflict"}, 422: {"description": "Invalid payload"}},
)
def post_commands(request: Request, decision: DecisionResponse):
    status, payload = request.app.state.contract_service.execute_decision(decision)
    if status != 200:
        return JSONResponse(status_code=status, content=payload)
    return payload
