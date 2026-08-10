from fastapi import APIRouter, HTTPException, status

from app.controllers.health_controller import (
    get_detailed_health,
    get_liveness,
    get_readiness,
)
from app.services import connector_status
from app.services.health_monitor import get_latest_snapshot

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


@router.get("/health/services", status_code=status.HTTP_200_OK)
def health_services() -> dict[str, object]:
    """Snapshot sức khỏe hạ tầng (Qdrant/Ollama/Redis/Kafka) cho dashboard.

    WebSocket đẩy delta khi ĐỔI trạng thái; endpoint này cấp trạng thái hiện tại
    lúc client mới mở trang / reconnect."""
    return get_latest_snapshot()


@router.get("/health/connectors", status_code=status.HTTP_200_OK)
def health_connectors() -> dict[str, object]:
    """Snapshot sức khỏe các nguồn nạp (Inbox/GDrive/S3/Email/Telegram)."""
    return connector_status.get_snapshot()
