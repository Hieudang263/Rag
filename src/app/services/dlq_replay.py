"""DLQ Replay — retry dài hạn CHỈ cho lỗi 'Qdrant sập' (qdrant_unavailable).

Khác ``_process_with_retry`` trong ``ingest_worker`` (retry ngắn, trong-tiến-
trình, tối đa ~13s): đây là retry NGOÀI, lịch hẹn giờ theo phút, sống qua
nhiều tick scheduler — vì Qdrant sập thật (bảo trì/hết đĩa/restart lâu) kéo
dài hơn 13s rất nhiều.

Sau ``_MAX_ATTEMPTS`` lần vẫn lỗi Qdrant -> DỪNG HẲN, coi như MẤT FILE, log
ERROR; người dùng phải tự gửi/nạp lại. Không giữ vô thời hạn, không phí tài
nguyên.

Ghi (``register_for_replay``/``clear``) chạy ở container ``ingest-worker``;
đọc + phát lại (``due``/``mark_replayed``) chạy ở container ``scheduler``. Hai
bên chỉ gặp nhau qua Redis, không gọi trực tiếp nhau.
"""

from __future__ import annotations

import logging
import time

from app.core.job_store import job_store

logger = logging.getLogger(__name__)

_QUEUE_KEY = "dlq_replay:queue"  # ZSET: member=doc_id, score=next_retry_at (unix ts)
_ITEM_KEY = "dlq_replay:item:{doc_id}"  # HASH: raw_payload/retry_count/last_error
_MAX_ATTEMPTS = 3
_BACKOFF_MINUTES = {1: 3, 2: 6, 3: 12}  # lần thứ N -> chờ bấy nhiêu phút rồi mới thử
_ITEM_TTL_SECONDS = 6 * 3600  # lưới dọn rác, KHÔNG phải lịch retry (đã bounded ~21')


def _key(doc_id: str) -> str:
    return _ITEM_KEY.format(doc_id=doc_id)


def register_for_replay(doc_id: str, raw_payload: str, error_msg: str) -> None:
    """Gọi mỗi khi 1 file rơi DLQ với reason='qdrant_unavailable'. Tự đọc lại
    retry_count cũ (lần rơi DLQ thứ 2+ của CÙNG file = lần replay trước cũng
    hỏng) để tính lần kế, hoặc dừng hẳn nếu hết lượt."""
    key = _key(doc_id)
    try:
        existing = job_store.redis.hget(key, "retry_count")
        attempt = (int(existing) + 1) if existing else 1
    except Exception as exc:  # noqa: BLE001 - Redis lỗi -> best-effort, coi lần đầu
        logger.warning("dlq_replay: đọc retry_count lỗi cho '%s': %s", doc_id, exc)
        attempt = 1

    if attempt > _MAX_ATTEMPTS:
        logger.error(
            "dlq_replay: '%s' đã retry đủ %d lần vẫn lỗi Qdrant — DỪNG HẲN, coi "
            "như MẤT FILE. Người dùng cần tự gửi/nạp lại. Lỗi cuối: %s",
            doc_id,
            _MAX_ATTEMPTS,
            error_msg,
        )
        clear(doc_id)
        return

    wait_minutes = _BACKOFF_MINUTES[attempt]
    try:
        job_store.redis.hset(
            key,
            mapping={
                "raw_payload": raw_payload,
                "retry_count": attempt,
                "last_error": (error_msg or "")[:500],
                "last_attempt_at": time.time(),
            },
        )
        job_store.redis.expire(key, _ITEM_TTL_SECONDS)
        job_store.redis.zadd(_QUEUE_KEY, {doc_id: time.time() + wait_minutes * 60})
    except Exception as exc:  # noqa: BLE001
        logger.error("dlq_replay: không ghi được lịch retry '%s': %s", doc_id, exc)
        return

    logger.warning(
        "dlq_replay: '%s' lỗi Qdrant (lần %d/%d) — thử lại sau %d phút.",
        doc_id,
        attempt,
        _MAX_ATTEMPTS,
        wait_minutes,
    )


def due(now: float | None = None) -> list[tuple[str, dict]]:
    """Các item ĐÃ tới hạn retry. KHÔNG xoá khỏi ZSET ở đây — nếu Kafka lỗi lúc
    scheduler phát lại thì item vẫn còn trong hàng đợi để tick sau tự thử lại,
    không mất và cũng không tiêu phí 1 lượt retry Qdrant. Chỉ ``mark_replayed``
    (gọi SAU KHI phát Kafka thành công) mới xoá khỏi ZSET."""
    now = now if now is not None else time.time()
    out: list[tuple[str, dict]] = []
    try:
        ids = job_store.redis.zrangebyscore(_QUEUE_KEY, 0, now)
    except Exception as exc:  # noqa: BLE001
        logger.warning("dlq_replay: đọc hàng đợi lỗi: %s", exc)
        return out
    for raw_id in ids:
        doc_id = raw_id.decode() if isinstance(raw_id, bytes) else raw_id
        try:
            item = job_store.redis.hgetall(_key(doc_id))
        except Exception as exc:  # noqa: BLE001
            logger.warning("dlq_replay: đọc item '%s' lỗi: %s", doc_id, exc)
            continue
        if item:
            out.append(
                (doc_id, {k.decode(): v.decode() for k, v in item.items()})
            )
        else:
            # HASH đã hết TTL nhưng ZSET còn sót (lệch TTL do race hiếm) -> dọn.
            try:
                job_store.redis.zrem(_QUEUE_KEY, doc_id)
            except Exception:  # noqa: BLE001
                pass
    return out


def mark_replayed(doc_id: str) -> None:
    """Đã phát lại vào Kafka thành công -> gỡ khỏi hàng đợi. GIỮ lại HASH
    (retry_count) để nếu lần nạp này vẫn lỗi Qdrant thì register_for_replay
    biết đây là lần thứ mấy."""
    try:
        job_store.redis.zrem(_QUEUE_KEY, doc_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("dlq_replay: gỡ '%s' khỏi hàng đợi lỗi: %s", doc_id, exc)


def clear(doc_id: str) -> None:
    """Xoá sạch state (gọi khi nạp THÀNH CÔNG, hoặc khi hết lượt retry)."""
    try:
        job_store.redis.delete(_key(doc_id))
        job_store.redis.zrem(_QUEUE_KEY, doc_id)
    except Exception as exc:  # noqa: BLE001
        logger.debug("dlq_replay: clear '%s' lỗi: %s", doc_id, exc)
