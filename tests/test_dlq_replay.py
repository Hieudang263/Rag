"""Unit test cho app.services.dlq_replay: đếm lần retry, lịch backoff 3'/6'/12',
dừng hẳn sau lần thứ 3, và cơ chế due()/mark_replayed()/clear() không làm mất
item khi Kafka lỗi lúc phát lại (xem docstring module cho lý do due() không
tự xoá ZSET).
"""

from __future__ import annotations

import fakeredis
import pytest

from app.services import dlq_replay


@pytest.fixture(autouse=True)
def fake_job_store(mocker):
    """Thay job_store.redis bằng fakeredis — dlq_replay chỉ đụng tới
    ``job_store.redis``, không cần mock các method khác của JobStore."""
    fake = fakeredis.FakeRedis(decode_responses=False)
    stub = mocker.MagicMock()
    stub.redis = fake
    mocker.patch("app.services.dlq_replay.job_store", stub)
    return fake


@pytest.fixture(autouse=True)
def fixed_time(mocker):
    """Cố định time.time() để tính chính xác score ZSET (3'/6'/12' phút)."""
    holder = {"now": 1_700_000_000.0}
    mocker.patch(
        "app.services.dlq_replay.time.time", side_effect=lambda: holder["now"]
    )
    return holder


# ── register_for_replay: đếm lần + lịch backoff ─────────────────────────────


def test_register_for_replay_first_attempt_schedules_3_minutes(fake_job_store, fixed_time):
    dlq_replay.register_for_replay("doc-1", '{"source_path": "a.pdf"}', "Qdrant unavailable")

    score = fake_job_store.zscore(dlq_replay._QUEUE_KEY, "doc-1")
    assert score == fixed_time["now"] + 3 * 60

    item = fake_job_store.hgetall(dlq_replay._key("doc-1"))
    assert item[b"retry_count"] == b"1"
    assert item[b"raw_payload"] == b'{"source_path": "a.pdf"}'


def test_register_for_replay_second_attempt_schedules_6_minutes(fake_job_store, fixed_time):
    dlq_replay.register_for_replay("doc-1", "{}", "err 1")
    dlq_replay.register_for_replay("doc-1", "{}", "err 2")  # lần rơi DLQ thứ 2

    score = fake_job_store.zscore(dlq_replay._QUEUE_KEY, "doc-1")
    assert score == fixed_time["now"] + 6 * 60
    assert fake_job_store.hget(dlq_replay._key("doc-1"), "retry_count") == b"2"


def test_register_for_replay_third_attempt_schedules_12_minutes(fake_job_store, fixed_time):
    dlq_replay.register_for_replay("doc-1", "{}", "err 1")
    dlq_replay.register_for_replay("doc-1", "{}", "err 2")
    dlq_replay.register_for_replay("doc-1", "{}", "err 3")

    score = fake_job_store.zscore(dlq_replay._QUEUE_KEY, "doc-1")
    assert score == fixed_time["now"] + 12 * 60
    assert fake_job_store.hget(dlq_replay._key("doc-1"), "retry_count") == b"3"


def test_register_for_replay_gives_up_after_third_attempt(fake_job_store, fixed_time, caplog):
    dlq_replay.register_for_replay("doc-1", "{}", "err 1")
    dlq_replay.register_for_replay("doc-1", "{}", "err 2")
    dlq_replay.register_for_replay("doc-1", "{}", "err 3")

    with caplog.at_level("ERROR"):
        dlq_replay.register_for_replay("doc-1", "{}", "err 4 - vẫn lỗi Qdrant")

    # Hết lượt -> DỪNG HẲN: không còn trong ZSET lẫn HASH.
    assert fake_job_store.zscore(dlq_replay._QUEUE_KEY, "doc-1") is None
    assert fake_job_store.hgetall(dlq_replay._key("doc-1")) == {}
    assert any("DỪNG HẲN" in rec.message for rec in caplog.records)


def test_register_for_replay_independent_doc_ids_dont_interfere(fake_job_store, fixed_time):
    dlq_replay.register_for_replay("doc-1", "{}", "err")
    dlq_replay.register_for_replay("doc-2", "{}", "err")

    assert fake_job_store.hget(dlq_replay._key("doc-1"), "retry_count") == b"1"
    assert fake_job_store.hget(dlq_replay._key("doc-2"), "retry_count") == b"1"


# ── due() / mark_replayed() / clear() ────────────────────────────────────────


def test_due_returns_only_items_past_score(fake_job_store, fixed_time):
    dlq_replay.register_for_replay("doc-1", '{"a": 1}', "err")  # due sau 3'

    # Chưa tới hạn.
    assert dlq_replay.due(now=fixed_time["now"]) == []

    # Tới hạn (đúng lúc hoặc sau 3').
    result = dlq_replay.due(now=fixed_time["now"] + 3 * 60)
    assert len(result) == 1
    doc_id, item = result[0]
    assert doc_id == "doc-1"
    assert item["raw_payload"] == '{"a": 1}'


def test_due_does_not_remove_from_queue(fake_job_store, fixed_time):
    """Kafka lỗi lúc phát lại (scheduler không gọi mark_replayed) -> item PHẢI
    còn nguyên trong ZSET để tick sau tự thử lại, KHÔNG tiêu phí 1 lượt retry
    Qdrant (khác v1: due() cũ xoá trước, mất item nếu Kafka lỗi giữa chừng)."""
    dlq_replay.register_for_replay("doc-1", "{}", "err")
    due_at = fixed_time["now"] + 3 * 60

    dlq_replay.due(now=due_at)
    # Gọi lại lần nữa (giả lập tick kế tiếp sau khi Kafka lỗi) -> vẫn thấy item.
    result = dlq_replay.due(now=due_at)
    assert len(result) == 1
    assert fake_job_store.zscore(dlq_replay._QUEUE_KEY, "doc-1") is not None


def test_mark_replayed_removes_from_queue_but_keeps_hash(fake_job_store, fixed_time):
    dlq_replay.register_for_replay("doc-1", "{}", "err")

    dlq_replay.mark_replayed("doc-1")

    assert fake_job_store.zscore(dlq_replay._QUEUE_KEY, "doc-1") is None
    # HASH giữ lại retry_count -> nếu lần nạp lại NÀY vẫn lỗi Qdrant,
    # register_for_replay kế tiếp biết đây là lần thứ 2, không phải lần 1.
    assert fake_job_store.hget(dlq_replay._key("doc-1"), "retry_count") == b"1"


def test_clear_removes_both_hash_and_queue(fake_job_store, fixed_time):
    dlq_replay.register_for_replay("doc-1", "{}", "err")

    dlq_replay.clear("doc-1")

    assert fake_job_store.zscore(dlq_replay._QUEUE_KEY, "doc-1") is None
    assert fake_job_store.hgetall(dlq_replay._key("doc-1")) == {}
