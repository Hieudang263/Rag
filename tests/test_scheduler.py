"""Unit test cho logic thuần trong scheduler.py — hiện chỉ có
`_renew_delay_seconds()` (tính chu kỳ gia hạn kênh GDrive push notification
động theo `expiration` THẬT Google trả về, thay vì hardcode
`GDRIVE_CHANNEL_RENEW_HOURS` làm chu kỳ cứng — xem gdrive_watch_service.py).
"""

from __future__ import annotations

from app.workers.scheduler import (
    _GDRIVE_RENEW_MIN_SECONDS,
    _renew_delay_seconds,
)

CEILING = 12 * 3600.0  # gdrive_channel_renew_hours=12 mặc định


def test_renew_delay_falls_back_to_ceiling_when_expiration_unknown(mocker):
    """expiration_ms=None (chưa từng đăng ký / đọc lỗi) → dùng nguyên ceiling,
    khớp hành vi cũ trước khi có fix — không hồi quy."""
    assert _renew_delay_seconds(None, CEILING) == CEILING


def test_renew_delay_caps_at_ceiling_when_google_grants_very_long(mocker):
    """Google cấp cực dài (vd 100h) → 80% của nó (80h) vẫn bị kẹp lại ở ceiling
    (12h) — cấu hình GDRIVE_CHANNEL_RENEW_HOURS vẫn có ý nghĩa như trần trên."""
    now = 1_700_000_000.0
    mocker.patch("app.workers.scheduler.time.time", return_value=now)
    expiration_ms = int((now + 100 * 3600) * 1000)
    assert _renew_delay_seconds(expiration_ms, CEILING) == CEILING


def test_renew_delay_uses_80_percent_of_remaining_when_shorter_than_ceiling():
    """Đúng bug case thật: Google chỉ cấp ~1h (3600s) — 80% = 2880s, ngắn hơn
    ceiling 12h rất nhiều → phải gia hạn lại sau ~48 phút, không phải 12h."""
    import time as time_module

    now = time_module.time()
    expiration_ms = int((now + 3600) * 1000)
    delay = _renew_delay_seconds(expiration_ms, CEILING)
    assert 2800 < delay < 2900  # ~2880s = 80% * 3600s, cho phép sai số vài giây


def test_renew_delay_floors_when_expiration_already_passed():
    """Kênh coi như đã hết hạn (hoặc gần như hết) lúc đọc lại → không sleep âm
    hay gần 0 (dội API liên tục) — trả về sàn tối thiểu."""
    import time as time_module

    now = time_module.time()
    expiration_ms = int((now - 10) * 1000)  # đã hết hạn 10s trước
    assert _renew_delay_seconds(expiration_ms, CEILING) == _GDRIVE_RENEW_MIN_SECONDS


def test_renew_delay_floors_when_remaining_extremely_short():
    import time as time_module

    now = time_module.time()
    expiration_ms = int((now + 5) * 1000)  # còn 5s, 80% = 4s < sàn 60s
    assert _renew_delay_seconds(expiration_ms, CEILING) == _GDRIVE_RENEW_MIN_SECONDS
