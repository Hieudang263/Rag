"""Che các field nhạy cảm trước khi trả `Settings` ra ngoài qua API.

Dùng chung cho `GET /ready` (field `config`) và `GET /config/effective` — CHỈ
định nghĩa 1 nơi để 2 endpoint không lệch nhau (thêm 1 secret mới vào
`config.py` mà quên cập nhật 1 trong 2 chỗ).

Best-effort theo hướng "fail safe": liệt kê trắng những gì được che (không
phải liệt kê đen những gì được lộ) — field mới thêm vào `Settings` mặc định
LỘ NGUYÊN GIÁ TRỊ trừ khi được thêm vào ``SENSITIVE_KEYS`` bên dưới. Ai thêm
field bí mật mới vào `config.py` phải nhớ thêm tên field vào đây.
"""

from __future__ import annotations

from dataclasses import asdict

from app.core.config import Settings

# Mọi field kiểu API key / token / mật khẩu trong Settings — che khi trả ra
# ngoài, dù `/ready` và `/config/effective` không yêu cầu đăng nhập.
SENSITIVE_KEYS = frozenset(
    {
        "cohere_api_key",
        "telegram_bot_token",
        "telegram_webhook_secret",
        "email_imap_app_password",
        "admin_password",
        "openai_compat_api_key",
        "s3_secret_access_key",
        "gdrive_webhook_token",
        "gdrive_service_account_json",
    }
)


def redact_settings(config: Settings) -> dict[str, object]:
    """Trả `asdict(config)` với các field trong `SENSITIVE_KEYS` đã bị che.

    Rỗng → "(chưa đặt)"; có giá trị → "•••• (đã đặt)" (không lộ độ dài/nội
    dung thật). Các field khác giữ nguyên.
    """
    raw = asdict(config)
    for key in SENSITIVE_KEYS:
        if key not in raw:
            continue
        value = raw[key]
        raw[key] = "•••• (đã đặt)" if value else "(chưa đặt)"
    return raw
