from fastapi import APIRouter, status

from app.controllers.metrics_controller import get_basic_metrics
from app.services import dlq_store

router = APIRouter(tags=["system"])


@router.get("/metrics/basic", status_code=status.HTTP_200_OK)
def metrics_basic() -> dict[str, object]:
    return get_basic_metrics()


@router.get("/metrics/dlq", status_code=status.HTTP_200_OK)
def metrics_dlq(limit: int = 50) -> dict[str, object]:
    """Số file 'chết hẳn' (đẩy DLQ) + danh sách gần nhất cho dashboard."""
    return dlq_store.get_snapshot(limit)