from __future__ import annotations

from app.core.config import Settings, settings
from app.core.config_redact import redact_settings


def get_effective_config(config: Settings = settings) -> dict[str, object]:
    """Config runtime thật sự đang chạy, đã che secret — đúng mục "F.
    Configuration Management" của đề bài (`GET /config/effective`).

    Trả dict PHẲNG, khớp `Settings` field-cho-field, để `curl | jq '.chunk_size'`
    tra thẳng được — việc nhóm theo danh mục (hạ tầng/chunking/...) là chuyện
    trình bày, để phía UI tự làm.
    """
    return redact_settings(config)
