"""
Telegram Bot API Client
=======================
Client REST đồng bộ (httpx) cho Telegram Bot API — dùng chung bởi
``TelegramWatchService`` (đăng ký webhook, phản hồi ack ngay khi nhận file) và
``IngestWorker`` (tải file đính kèm, phản hồi hoàn tất sau khi nạp xong).

Đồng bộ (không async), giống style ``qdrant_client.py``: các hàm blocking gọi
trực tiếp, caller ở ngữ cảnh async (webhook route, scheduler loop) tự bọc
``asyncio.to_thread`` khi cần — ``IngestWorker._handle_telegram`` đã chạy trong
``asyncio.to_thread`` nên gọi thẳng không cần bọc thêm.
"""

from __future__ import annotations

import logging
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

_API_BASE = "https://api.telegram.org"


def _api_url(token: str, method: str) -> str:
    return f"{_API_BASE}/bot{token}/{method}"


def set_webhook(token: str, url: str, secret: str) -> bool:
    """Đăng ký webhook Telegram. Trả True nếu Telegram xác nhận ``ok``."""
    resp = httpx.post(
        _api_url(token, "setWebhook"),
        json={"url": url, "secret_token": secret},
        timeout=10.0,
    )
    resp.raise_for_status()
    data = resp.json()
    if not data.get("ok"):
        logger.error("TelegramClient: setWebhook thất bại: %s", data)
        return False
    return True


def download_file(token: str, file_id: str, dest: Path) -> None:
    """``getFile`` lấy ``file_path`` rồi tải nội dung xuống ``dest``. Raise nếu
    Telegram trả lỗi (caller — ``IngestWorker`` — coi đây là lỗi hạ tầng, retry)."""
    with httpx.Client(timeout=30.0) as client:
        resp = client.get(_api_url(token, "getFile"), params={"file_id": file_id})
        resp.raise_for_status()
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram getFile thất bại: {data}")
        file_path = data["result"]["file_path"]
        download_url = f"{_API_BASE}/file/bot{token}/{file_path}"
        file_resp = client.get(download_url)
        file_resp.raise_for_status()
        dest.write_bytes(file_resp.content)


def send_message(token: str, chat_id: int, text: str) -> None:
    """Phản hồi trạng thái vào đúng chat. Best-effort — lỗi chỉ log, KHÔNG raise
    (không được làm chết luồng ingest chính vì 1 tin nhắn UX phụ)."""
    try:
        resp = httpx.post(
            _api_url(token, "sendMessage"),
            json={"chat_id": chat_id, "text": text},
            timeout=10.0,
        )
        resp.raise_for_status()
    except Exception:  # noqa: BLE001
        logger.warning("TelegramClient: gửi tin nhắn tới chat %s thất bại.", chat_id)
