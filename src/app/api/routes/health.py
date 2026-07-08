from fastapi import APIRouter, HTTPException, status

from app.controllers.health_controller import (
    get_detailed_health,
    get_liveness,
    get_readiness,
)

router = APIRouter(tags=["system"])


@router.get("/health", status_code=status.HTTP_200_OK)
def health() -> dict[str, str]:
    return get_liveness()


@router.get("/health/detailed", status_code=status.HTTP_200_OK)
def health_detailed() -> dict[str, object]:
    return get_detailed_health()


@router.get("/ready", status_code=status.HTTP_200_OK)
def ready() -> dict[str, object]:
    payload = get_readiness()
    if payload["status"] != "ok":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=payload
        )
    return payload
