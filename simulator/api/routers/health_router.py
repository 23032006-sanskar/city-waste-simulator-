from datetime import datetime, timezone

from fastapi import APIRouter

from api.schemas.city_schemas import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        service="simulator",
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
