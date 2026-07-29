"""
Unit tests cho nhánh Email của IngestWorker (_handle_email): đọc file ĐÃ được
EmailWatchService ghi sẵn vào EMAIL_ARCHIVE_DIR (KHÔNG tự tải), dispatch qua
connector, bỏ qua an toàn khi file không tồn tại (race hoặc archive khác
container chưa kịp đồng bộ volume).
"""

from __future__ import annotations

import dataclasses
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.config import settings
from app.schemas.streaming import ChangeType, FileIngestEvent
from app.workers.ingest_worker import IngestWorker


def _patch_archive_dir(mocker, tmp_path) -> None:
    mocker.patch(
        "app.workers.ingest_worker.settings",
        dataclasses.replace(settings, email_archive_dir=str(tmp_path)),
    )


def _email_event(**kw) -> FileIngestEvent:
    base = dict(
        doc_id="doc:email/101/hop_dong.txt",
        source_path="email/101/hop_dong.txt",
        change_type=ChangeType.CREATED,
        connector="email",
    )
    base.update(kw)
    return FileIngestEvent(**base)


def test_handle_created_modified_dispatches_to_email(mocker, tmp_path):
    _patch_archive_dir(mocker, tmp_path)
    worker = IngestWorker.__new__(IngestWorker)
    handle_email = mocker.patch.object(
        worker, "_handle_email", return_value={"action": "created"}
    )
    handle_s3 = mocker.patch.object(worker, "_handle_s3")
    handle_telegram = mocker.patch.object(worker, "_handle_telegram")
    handle_remote = mocker.patch.object(worker, "_handle_remote")

    result = worker._handle_created_modified(_email_event())

    handle_email.assert_called_once()
    handle_s3.assert_not_called()
    handle_telegram.assert_not_called()
    handle_remote.assert_not_called()
    assert result == {"action": "created"}


def test_handle_email_reads_existing_file_and_processes(mocker, tmp_path):
    _patch_archive_dir(mocker, tmp_path)
    worker = IngestWorker.__new__(IngestWorker)
    (tmp_path / "101").mkdir()
    (tmp_path / "101" / "hop_dong.txt").write_text("nội dung hóa đơn test")

    process_doc = mocker.patch.object(
        worker, "_process_doc", return_value={"action": "created", "chunks_count": 1}
    )

    result = worker._handle_email(_email_event())

    process_doc.assert_called_once()
    call_args = process_doc.call_args.args
    assert call_args[0] == "email/101/hop_dong.txt"
    assert call_args[1] == "nội dung hóa đơn test"
    assert result == {"action": "created", "chunks_count": 1}


def test_handle_email_skips_when_file_missing(mocker, tmp_path):
    """File chưa xuất hiện (race giữa 2 container qua volume, hoặc đã bị dọn) ->
    coi như bỏ qua, KHÔNG raise (khớp hành vi generic fallback branch)."""
    _patch_archive_dir(mocker, tmp_path)
    worker = IngestWorker.__new__(IngestWorker)
    process_doc = mocker.patch.object(worker, "_process_doc")

    result = worker._handle_email(_email_event())

    assert result == {"action": "skipped_empty"}
    process_doc.assert_not_called()


# ── Xóa (REMOVED) qua luồng _process_one đầy đủ ──────────────────────────────


def _msg(event: FileIngestEvent, offset: int = 1):
    m = MagicMock()
    m.value = json.dumps(event.to_kafka_value()).encode("utf-8")
    m.offset = offset
    m.topic = "document-file-events"
    m.key = event.doc_id.encode("utf-8")
    return m


@pytest.mark.asyncio
async def test_removed_event_deletes_vectors_and_archived_file(mocker, tmp_path):
    """Luồng đầy đủ: REMOVED -> xóa vector Qdrant VÀ file gốc trên đĩa."""
    mocker.patch(
        "app.workers.ingest_worker.settings",
        dataclasses.replace(settings, email_archive_dir=str(tmp_path)),
    )
    (tmp_path / "4888").mkdir()
    archived = tmp_path / "4888" / "MLP.pdf"
    archived.write_text("noi dung cu")

    worker = IngestWorker()
    worker.consumer = AsyncMock()
    delete_by_source = mocker.patch.object(worker.qdrant, "delete_by_source")

    event = _email_event(
        doc_id="doc:email/4888/MLP.pdf",
        source_path="email/4888/MLP.pdf",
        change_type=ChangeType.REMOVED,
    )
    await worker.process_message(_msg(event))

    delete_by_source.assert_called_once_with("email/4888/MLP.pdf")
    assert not archived.exists()  # file gốc bị xóa luôn, không chỉ vector
    worker.consumer.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_removed_event_for_telegram_sends_confirmation(mocker, tmp_path):
    mocker.patch(
        "app.workers.ingest_worker.settings",
        dataclasses.replace(settings, telegram_archive_dir=str(tmp_path)),
    )
    worker = IngestWorker()
    worker.consumer = AsyncMock()
    mocker.patch.object(worker.qdrant, "delete_by_source")
    send_message = mocker.patch(
        "app.workers.ingest_worker.telegram_client.send_message"
    )

    event = FileIngestEvent(
        doc_id="doc:telegram/42/lab1.pdf",
        source_path="telegram/42/lab1.pdf",
        change_type=ChangeType.REMOVED,
        connector="telegram",
    )
    await worker.process_message(_msg(event))

    send_message.assert_called_once()
    assert "Đã xóa" in send_message.call_args.args[2]


@pytest.mark.asyncio
async def test_removed_event_for_email_sends_no_telegram_message(mocker, tmp_path):
    """Email KHÔNG tự nhắn lại gì (theo yêu cầu) — chỉ Telegram mới phản hồi."""
    mocker.patch(
        "app.workers.ingest_worker.settings",
        dataclasses.replace(settings, email_archive_dir=str(tmp_path)),
    )
    worker = IngestWorker()
    worker.consumer = AsyncMock()
    mocker.patch.object(worker.qdrant, "delete_by_source")
    send_message = mocker.patch(
        "app.workers.ingest_worker.telegram_client.send_message"
    )

    await worker.process_message(_msg(_email_event(change_type=ChangeType.REMOVED)))

    send_message.assert_not_called()
