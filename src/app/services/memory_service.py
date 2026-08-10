"""
Memory Service
==============
Quản lý lịch sử hội thoại (chat session) trên Redis List.

Contract:
  - Mỗi session có key ``session:{id}:history``, TTL được reset mỗi lần thêm.
  - Lưu tối đa ``MAX_TURNS`` lượt (mỗi lượt = 1 user + 1 assistant message).
  - ``get_window()`` trả WINDOW_SIZE lượt gần nhất để đưa vào prompt LLM.
  - Session hết hạn (TTL expire) → ``get_history()`` trả ``[]``.
"""

from __future__ import annotations

import json
import logging
import os

import redis

from app.core.config import settings

logger = logging.getLogger(__name__)


_global_redis_client: redis.Redis | None = None


def _get_redis_client() -> redis.Redis:
    """Tạo Redis client (tái sử dụng pool kết nối chung)."""
    global _global_redis_client
    if _global_redis_client is None:
        redis_url = os.environ.get("CELERY_BROKER_URL", settings.redis_url)
        # timeout bắt buộc — xem ghi chú trong job_store.get_redis_client(), cùng
        # lỗi: thiếu timeout khiến lệnh Redis treo vô thời hạn khi Redis chết.
        _global_redis_client = redis.from_url(
            redis_url,
            decode_responses=True,
            socket_timeout=3,
            socket_connect_timeout=3,
        )
    return _global_redis_client


class MemoryService:
    """Lưu/đọc lịch sử hội thoại trên Redis."""

    def __init__(self, redis_client: redis.Redis | None = None) -> None:
        self.redis = redis_client or _get_redis_client()
        self.session_ttl = settings.chat_session_ttl
        self.max_turns = settings.chat_max_turns
        self.window_size = settings.chat_window_size

    def _key(self, session_id: str) -> str:
        return f"session:{session_id}:history"

    def add_turn(self, session_id: str, user_msg: str, ai_msg: str) -> None:
        """
        Lưu 1 lượt hội thoại (user + assistant) vào Redis List.

        - RPUSH 2 messages (user, assistant).
        - Nếu list > max_turns * 2 → LTRIM giữ N lượt gần nhất.
        - Reset TTL mỗi lần add.
        """
        key = self._key(session_id)
        user_entry = json.dumps(
            {"role": "user", "content": user_msg}, ensure_ascii=False
        )
        ai_entry = json.dumps(
            {"role": "assistant", "content": ai_msg}, ensure_ascii=False
        )

        pipe = self.redis.pipeline()
        pipe.rpush(key, user_entry, ai_entry)
        # Trim: giữ max_turns * 2 messages gần nhất (mỗi turn = 2 messages)
        pipe.ltrim(key, -(self.max_turns * 2), -1)
        pipe.expire(key, self.session_ttl)
        pipe.execute()

        logger.debug(
            "Session '%s': added turn (total after trim ≤ %d messages)",
            session_id,
            self.max_turns * 2,
        )

    def get_history(self, session_id: str) -> list[dict]:
        """
        Lấy toàn bộ lịch sử của session.

        Returns
        -------
        list[dict]: [{"role": "user"/"assistant", "content": "..."}].
        Session không tồn tại hoặc hết hạn → [].
        """
        key = self._key(session_id)
        raw_list = self.redis.lrange(key, 0, -1)
        if not raw_list:
            return []

        messages: list[dict] = []
        for raw in raw_list:
            try:
                messages.append(json.loads(raw))
            except json.JSONDecodeError:
                logger.warning(
                    "Session '%s': corrupt message skipped: %s", session_id, raw[:100]
                )
                continue
        return messages

    def get_window(self, session_id: str) -> list[dict]:
        """
        Lấy WINDOW_SIZE lượt gần nhất để đưa vào prompt.

        Mỗi lượt = 2 messages (user + assistant), nên lấy window_size * 2 messages cuối.
        """
        key = self._key(session_id)
        msg_count = self.window_size * 2
        raw_list = self.redis.lrange(key, -msg_count, -1)
        if not raw_list:
            return []

        messages: list[dict] = []
        for raw in raw_list:
            try:
                messages.append(json.loads(raw))
            except json.JSONDecodeError:
                continue
        return messages

    def clear_session(self, session_id: str) -> None:
        """Xóa session thủ công."""
        self.redis.delete(self._key(session_id))
        logger.info("Session '%s': cleared.", session_id)
