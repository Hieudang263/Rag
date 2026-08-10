"""
Unit tests for GDriveChangeDetector self-healing logic and reset_seen_state
"""

from unittest.mock import MagicMock

from app.services.gdrive_change_detector import GDriveChangeDetector


def _make_self_healing_detector(mocker, miss_count: int):
    """Detector với Qdrant RỖNG và file không đổi — chỉ self-healing mới phát lại.

    ``miss_count`` giả lập số vòng poll LIÊN TIẾP đã thấy file vắng trong Qdrant
    (giá trị Redis ``INCR`` trả về).
    """
    mocker.patch("app.services.gdrive_change_detector.get_redis_client")

    detector = GDriveChangeDetector(folder_id="fake_folder")
    detector.qdrant = MagicMock()
    detector.qdrant.get_all_sources.return_value = (
        set()
    )  # Qdrant empty (e.g. after make reindex)

    mocker.patch.object(
        detector,
        "_list_remote",
        return_value={"file1.pdf": "md5_hash_1", "file2.pdf": "md5_hash_2"},
    )
    detector.redis.hgetall.return_value = {
        b"file1.pdf": b"md5_hash_1",
        b"file2.pdf": b"md5_hash_2",
    }
    # exists=False → không in_flight, và cũng KHÔNG nằm trong grace period.
    detector.redis.exists.return_value = False
    detector.redis.incr.return_value = miss_count

    mocker.patch(
        "app.services.gdrive_change_detector.job_store.has_running_jobs",
        return_value=False,
    )
    return detector


def test_self_healing_waits_before_reemitting(mocker):
    """Vòng poll ĐẦU thấy file vắng trong Qdrant thì CHƯA phát lại.

    ``indexed_sources`` được chụp trước khi rclone chạy xong, nên một file vừa
    upsert xong có thể tạm thời vắng trong snapshot (TOCTOU). Phát lại ngay ở
    vòng đầu chính là nguyên nhân log lặp Processing→Skipped mỗi vòng poll.
    """
    detector = _make_self_healing_detector(mocker, miss_count=1)

    changed, _removed = detector.compute_changes()

    assert changed == []


def test_self_healing_emits_after_consecutive_misses(mocker):
    """Vắng đủ số vòng liên tiếp → self-healing phát lại (mất thật, không phải race)."""
    detector = _make_self_healing_detector(mocker, miss_count=2)

    changed, _removed = detector.compute_changes()

    assert len(changed) == 2
    changed_paths = [c.rel_path for c in changed]
    assert "file1.pdf" in changed_paths
    assert "file2.pdf" in changed_paths


def test_self_healing_skipped_during_grace_period(mocker):
    """Vừa phát event cho file (còn trong grace period) → KHÔNG xét self-heal,
    dù Qdrant rỗng và đã đủ số lần vắng."""
    detector = _make_self_healing_detector(mocker, miss_count=99)
    # exists=True cho MỌI key: vừa emit (gdrive:last_emit:*) → phải bỏ qua.
    # Lưu ý in_flight cũng exists=True, nên đây là kiểm tra "không phát lại", đúng
    # mục tiêu: file đang được xử lý hoặc vừa xử lý xong đều không bị phát lại.
    detector.redis.exists.return_value = True

    changed, _removed = detector.compute_changes()

    assert changed == []


def test_gdrive_change_detector_reset_seen_state(mocker):
    mocker.patch("app.services.gdrive_change_detector.get_redis_client")

    detector = GDriveChangeDetector(folder_id="fake_folder")
    detector.redis.exists.return_value = True

    # scan_iter trả key theo ĐÚNG pattern được hỏi (mock cũ trả cùng 1 list cho
    # mọi pattern nên đếm sai khi có thêm nhóm key).
    keys_by_pattern = {
        "gdrive:in_flight:*": [b"gdrive:in_flight:file1.pdf"],
        "gdrive:last_emit:*": [b"gdrive:last_emit:file1.pdf"],
        "gdrive:selfheal_miss:*": [],
    }
    detector.redis.scan_iter.side_effect = lambda p: iter(keys_by_pattern[p])

    deleted = detector.reset_seen_state()

    # 1 (gdrive:seen) + 1 in_flight + 1 last_emit + 0 selfheal_miss
    assert deleted == 3
    detector.redis.delete.assert_any_call("gdrive:seen")
    detector.redis.delete.assert_any_call(b"gdrive:in_flight:file1.pdf")
    detector.redis.delete.assert_any_call(b"gdrive:last_emit:file1.pdf")
