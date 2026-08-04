from fastapi import APIRouter, status

from app.controllers.config_controller import get_effective_config

router = APIRouter(tags=["system"])


@router.get("/config/effective", status_code=status.HTTP_200_OK)
def config_effective() -> dict[str, object]:
    """Config runtime hiện hành, đã che secret — mục F đề bài yêu cầu."""
    return get_effective_config()
