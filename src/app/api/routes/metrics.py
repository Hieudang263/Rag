from fastapi import APIRouter, status

from app.controllers.metrics_controller import get_basic_metrics

router = APIRouter(tags=["system"])


@router.get("/metrics/basic", status_code=status.HTTP_200_OK)
def metrics_basic() -> dict[str, object]:
    return get_basic_metrics()