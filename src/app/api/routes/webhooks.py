"""
Webhooks Router — nhận push notification từ nguồn ngoài (Google Drive, Telegram).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Header, Request, Response, status

from app.services.gdrive_watch_service import GDriveWatchService
from app.services.telegram_watch_service import TelegramWatchService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


async def _process_in_background() -> None:
    try:
        await GDriveWatchService().process_notification()
    except Exception:  # noqa: BLE001 - best-effort, không được làm chết worker
        logger.exception("Webhook GDrive: xử lý notification nền lỗi.")


@router.post(
    "/gdrive",
    status_code=status.HTTP_200_OK,
    summary="Nhận push notification từ Google Drive (changes.watch)",
    description=(
        "Google gọi endpoint này (header-only, KHÔNG có body) mỗi khi có thay đổi "
        "trong phạm vi Service Account thấy được. Ta xác thực qua "
        "X-Goog-Channel-Token, rồi xử lý NGẦM (trả 200 ngay để Google không retry/"
        "backoff) bằng cách gọi changes.list() lấy diff thật."
    ),
)
async def gdrive_webhook(
    background_tasks: BackgroundTasks,
    x_goog_channel_token: str | None = Header(default=None),
    x_goog_resource_state: str | None = Header(default=None),
    x_goog_channel_id: str | None = Header(default=None),
) -> Response:
    watch = GDriveWatchService()

    if not x_goog_channel_token or not watch.verify_token(x_goog_channel_token):
        logger.warning(
            "Webhook GDrive: token không khớp hoặc thiếu [channel=%s] — bỏ qua.",
            x_goog_channel_id,
        )
        # Vẫn trả 200 (không tiết lộ lý do cho bên gọi giả mạo), chỉ không xử lý.
        return Response(status_code=status.HTTP_200_OK)

    if x_goog_resource_state == "sync":
        # Ping xác nhận lúc vừa đăng ký kênh — chưa có thay đổi thật nào, chỉ ACK.
        logger.info("Webhook GDrive: nhận sync ping [channel=%s]", x_goog_channel_id)
        return Response(status_code=status.HTTP_200_OK)

    logger.info(
        "Webhook GDrive: nhận notification [channel=%s, state=%s] → xử lý nền.",
        x_goog_channel_id,
        x_goog_resource_state,
    )
    background_tasks.add_task(_process_in_background)
    return Response(status_code=status.HTTP_200_OK)


async def _process_telegram_in_background(payload: dict) -> None:
    try:
        await TelegramWatchService().handle_update(payload)
    except Exception:  # noqa: BLE001 - best-effort, không được làm chết worker
        logger.exception("Webhook Telegram: xử lý update nền lỗi.")


@router.post(
    "/telegram",
    status_code=status.HTTP_200_OK,
    summary="Nhận update từ Telegram Bot (webhook)",
    description=(
        "Telegram gọi endpoint này (JSON body chứa update) mỗi khi có tin nhắn mới "
        "gửi tới bot. Xác thực qua header X-Telegram-Bot-Api-Secret-Token, rồi xử "
        "lý NGẦM (trả 200 ngay để Telegram không retry)."
    ),
)
async def telegram_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> Response:
    watch = TelegramWatchService()

    if not watch.verify_token(x_telegram_bot_api_secret_token):
        logger.warning("Webhook Telegram: secret token không khớp hoặc thiếu — bỏ qua.")
        # Vẫn trả 200 (không tiết lộ lý do cho bên gọi giả mạo), chỉ không xử lý.
        return Response(status_code=status.HTTP_200_OK)

    payload = await request.json()
    background_tasks.add_task(_process_telegram_in_background, payload)
    return Response(status_code=status.HTTP_200_OK)
