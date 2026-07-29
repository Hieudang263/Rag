"""
Unit tests cho nhánh Telegram của IngestWorker (_handle_telegram, dispatch qua
connector, lưu vĩnh viễn vào TELEGRAM_ARCHIVE_DIR, phản hồi hoàn tất vào đúng
chat).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from app.core.config import settings
from app.schemas.streaming import ChangeType, FileIngestEvent
from app.workers.ingest_worker import IngestWorker


def _patch_archive_dir(mocker, tmp_path) -> None:
    """Settings là frozen dataclass -> không patch.object trực tiếp được. Thay
    reference `settings` trong module ingest_worker bằng 1 bản copy override
    telegram_archive_dir (dataclasses.replace), scope tự restore sau test."""
    mocker.patch(
        "app.workers.ingest_worker.settings",
        dataclasses.replace(settings, telegram_archive_dir=str(tmp_path)),
    )


def _telegram_event(**kw) -> FileIngestEvent:
    base = dict(
        doc_id="doc:telegram/42/hop_dong.pdf",
        source_path="telegram/42/hop_dong.pdf",
        change_type=ChangeType.CREATED,
        remote_ref="telegram:FILE123",
        connector="telegram",
    )
    base.update(kw)
    return FileIngestEvent(**base)


def test_handle_created_modified_dispatches_to_telegram(mocker, tmp_path):
    _patch_archive_dir(mocker, tmp_path)
    worker = IngestWorker.__new__(IngestWorker)
    handle_telegram = mocker.patch.object(
        worker, "_handle_telegram", return_value={"action": "created"}
    )
    handle_s3 = mocker.patch.object(worker, "_handle_s3")
    handle_remote = mocker.patch.object(worker, "_handle_remote")

    result = worker._handle_created_modified(_telegram_event())

    handle_telegram.assert_called_once()
    handle_s3.assert_not_called()
    handle_remote.assert_not_called()
    assert result == {"action": "created"}


def test_handle_telegram_downloads_processes_and_persists(mocker, tmp_path):
    _patch_archive_dir(mocker, tmp_path)
    worker = IngestWorker.__new__(IngestWorker)

    def _fake_download(token, file_id, dest):
        Path(dest).write_text("nội dung hợp đồng test")

    download = mocker.patch(
        "app.workers.ingest_worker.telegram_client.download_file",
        side_effect=_fake_download,
    )
    send_message = mocker.patch(
        "app.workers.ingest_worker.telegram_client.send_message"
    )
    process_doc = mocker.patch.object(
        worker, "_process_doc", return_value={"action": "created", "chunks_count": 2}
    )

    # .txt (không phải .pdf) để FolderReader đọc như plain text, không cần parse
    # PDF thật — nội dung file ở đây chỉ là chuỗi giả cho mục đích test.
    event = _telegram_event(
        doc_id="doc:telegram/42/hop_dong.txt",
        source_path="telegram/42/hop_dong.txt",
    )
    result = worker._handle_telegram(event)

    download.assert_called_once()
    assert download.call_args.args[1] == "FILE123"
    process_doc.assert_called_once()
    assert process_doc.call_args.args[0] == "telegram/42/hop_dong.txt"
    assert result == {"action": "created", "chunks_count": 2}
    # Phản hồi hoàn tất phải đi đúng chat_id parse từ source_path.
    send_message.assert_called_once()
    assert send_message.call_args.args[1] == 42
    assert "Đã nạp xong" in send_message.call_args.args[2]
    # File PHẢI được lưu vĩnh viễn ở TELEGRAM_ARCHIVE_DIR/<chat_id>/<filename>,
    # KHÔNG bị xóa (khác S3/Drive — đây là archive, không phải temp).
    persisted = tmp_path / "42" / "hop_dong.txt"
    assert persisted.exists()
    assert persisted.read_text() == "nội dung hợp đồng test"


def test_handle_telegram_notifies_duplicate(mocker, tmp_path):
    _patch_archive_dir(mocker, tmp_path)
    worker = IngestWorker.__new__(IngestWorker)
    mocker.patch(
        "app.workers.ingest_worker.telegram_client.download_file",
        side_effect=lambda token, fid, dest: Path(dest).write_text("x"),
    )
    send_message = mocker.patch(
        "app.workers.ingest_worker.telegram_client.send_message"
    )
    mocker.patch.object(
        worker, "_process_doc", return_value={"action": "skipped_duplicate"}
    )

    event = _telegram_event(
        doc_id="doc:telegram/42/hop_dong.txt",
        source_path="telegram/42/hop_dong.txt",
    )
    worker._handle_telegram(event)

    assert "đã có sẵn" in send_message.call_args.args[2]
    # Vẫn giữ file đã tải kể cả khi trùng — archive không xóa bao giờ.
    assert (tmp_path / "42" / "hop_dong.txt").exists()


def test_handle_telegram_propagates_download_error_for_retry(mocker, tmp_path):
    """Lỗi tải phải raise ra ngoài (KHÔNG nuốt) để _process_with_retry ở tầng
    trên retry đúng — không có finally/cleanup nào được nuốt exception nữa vì
    đây là archive, không phải temp."""
    _patch_archive_dir(mocker, tmp_path)
    worker = IngestWorker.__new__(IngestWorker)
    mocker.patch(
        "app.workers.ingest_worker.telegram_client.download_file",
        side_effect=RuntimeError("Telegram unreachable"),
    )

    with pytest.raises(RuntimeError):
        worker._handle_telegram(_telegram_event())


def test_notify_telegram_done_ignores_malformed_source_path(mocker):
    worker = IngestWorker.__new__(IngestWorker)
    send_message = mocker.patch(
        "app.workers.ingest_worker.telegram_client.send_message"
    )
    worker._notify_telegram_done("not-a-telegram-path", "x.pdf", {"action": "created"})
    send_message.assert_not_called()


# ── Xóa (REMOVED): vector + file gốc trên đĩa ────────────────────────────────


def test_delete_archived_file_removes_telegram_file(mocker, tmp_path):
    _patch_archive_dir(mocker, tmp_path)
    (tmp_path / "42").mkdir()
    target = tmp_path / "42" / "lab1.pdf"
    target.write_text("noi dung")

    event = _telegram_event(
        doc_id="doc:telegram/42/lab1.pdf",
        source_path="telegram/42/lab1.pdf",
        change_type=ChangeType.REMOVED,
        remote_ref=None,
    )
    IngestWorker._delete_archived_file(event)

    assert not target.exists()
    # Thư mục chat rỗng thì dọn luôn, nhưng KHÔNG xóa thư mục archive gốc.
    assert not (tmp_path / "42").exists()
    assert tmp_path.exists()


def test_delete_archived_file_keeps_dir_with_other_files(mocker, tmp_path):
    _patch_archive_dir(mocker, tmp_path)
    (tmp_path / "42").mkdir()
    (tmp_path / "42" / "lab1.pdf").write_text("xoa")
    keep = tmp_path / "42" / "giu_lai.pdf"
    keep.write_text("giu")

    event = _telegram_event(
        source_path="telegram/42/lab1.pdf", change_type=ChangeType.REMOVED
    )
    IngestWorker._delete_archived_file(event)

    assert not (tmp_path / "42" / "lab1.pdf").exists()
    assert keep.exists()  # file khác trong cùng chat không bị đụng


def test_delete_archived_file_ignores_other_connectors(mocker, tmp_path):
    """gdrive mirror do rclone sync tự quản — worker KHÔNG được tự xóa, sẽ đá
    nhau với vòng sync. s3/gdrive-stream vốn ephemeral, không có archive."""
    _patch_archive_dir(mocker, tmp_path)
    stray = tmp_path / "gdrive" / "a.pdf"
    stray.parent.mkdir()
    stray.write_text("khong duoc dung toi")

    event = FileIngestEvent(
        doc_id="doc:gdrive/a.pdf",
        source_path="gdrive/a.pdf",
        change_type=ChangeType.REMOVED,
        connector="gdrive",
    )
    IngestWorker._delete_archived_file(event)

    assert stray.exists()


def test_delete_archived_file_missing_file_is_not_an_error(mocker, tmp_path):
    """File đã bị xóa tay trước đó -> không được raise (vector vẫn phải xóa xong)."""
    _patch_archive_dir(mocker, tmp_path)
    event = _telegram_event(
        source_path="telegram/42/khong_co.pdf", change_type=ChangeType.REMOVED
    )
    IngestWorker._delete_archived_file(event)  # không raise là đạt


def test_notify_telegram_deleted_sends_confirmation(mocker):
    send_message = mocker.patch(
        "app.workers.ingest_worker.telegram_client.send_message"
    )
    IngestWorker._notify_telegram_deleted("telegram/42/lab1.pdf")

    assert send_message.call_args.args[1] == 42
    assert "Đã xóa" in send_message.call_args.args[2]
    assert "lab1.pdf" in send_message.call_args.args[2]


def test_notify_telegram_done_for_cross_source_duplicate(mocker):
    worker = IngestWorker.__new__(IngestWorker)
    send_message = mocker.patch(
        "app.workers.ingest_worker.telegram_client.send_message"
    )
    worker._notify_telegram_done(
        "telegram/42/report.pdf",
        "report.pdf",
        {"action": "skipped_duplicate_content"},
    )
    text = send_message.call_args.args[2]
    assert "nguồn khác" in text
    assert "report.pdf" in text
