"""
Unit tests cho nhánh S3 của IngestWorker (_handle_s3, dispatch qua connector) và
cho việc dispatch có điều kiện của _clear_in_flight theo connector.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.config import settings
from app.schemas.streaming import ChangeType, FileIngestEvent
from app.workers.ingest_worker import IngestWorker


def _patch_temp_dir(mocker, tmp_path) -> None:
    """Settings là frozen dataclass -> không patch.object trực tiếp được. Thay
    reference `settings` trong module ingest_worker bằng 1 bản copy override
    ingest_temp_dir + s3_archive_dir (dataclasses.replace), scope tự restore
    sau test. Cần override cả s3_archive_dir vì _handle_s3 giờ lưu thêm 1 bản
    sao vĩnh viễn ra đó (ngoài đường temp) trước khi xóa temp."""
    mocker.patch(
        "app.workers.ingest_worker.settings",
        dataclasses.replace(
            settings,
            ingest_temp_dir=str(tmp_path / "tmp"),
            s3_archive_dir=str(tmp_path / "archive"),
        ),
    )


def _msg(event: FileIngestEvent, offset: int = 1) -> MagicMock:
    m = MagicMock()
    m.value = json.dumps(event.to_kafka_value()).encode("utf-8")
    m.offset = offset
    m.topic = "document-file-events"
    m.key = event.doc_id.encode("utf-8")
    return m


def _s3_event(**kw) -> FileIngestEvent:
    base = dict(
        doc_id="doc:s3/documents/a.txt",
        source_path="s3/documents/a.txt",
        change_type=ChangeType.CREATED,
        remote_ref="s3://documents/a.txt",
        connector="s3",
    )
    base.update(kw)
    return FileIngestEvent(**base)


def test_handle_created_modified_dispatches_to_s3(mocker, tmp_path):
    _patch_temp_dir(mocker, tmp_path)
    worker = IngestWorker.__new__(
        IngestWorker
    )  # bỏ qua __init__ (không cần Qdrant/Ollama thật)
    handle_s3 = mocker.patch.object(
        worker, "_handle_s3", return_value={"action": "created"}
    )
    handle_remote = mocker.patch.object(worker, "_handle_remote")

    result = worker._handle_created_modified(_s3_event())

    handle_s3.assert_called_once()
    handle_remote.assert_not_called()
    assert result == {"action": "created"}


def test_handle_s3_downloads_processes_and_cleans_temp(mocker, tmp_path):
    _patch_temp_dir(mocker, tmp_path)
    worker = IngestWorker.__new__(IngestWorker)

    def _fake_download(bucket, key, dest):
        Path(dest).write_text("nội dung test S3")

    fake_s3_client = MagicMock()
    fake_s3_client.download_file.side_effect = _fake_download
    mocker.patch("app.workers.ingest_worker.get_s3_client", return_value=fake_s3_client)
    process_doc = mocker.patch.object(
        worker, "_process_doc", return_value={"action": "created", "chunks_count": 1}
    )

    event = _s3_event()
    result = worker._handle_s3(event)

    fake_s3_client.download_file.assert_called_once_with(
        "documents", "a.txt", mocker.ANY
    )
    process_doc.assert_called_once()
    call_args = process_doc.call_args.args
    assert (
        call_args[0] == "s3/documents/a.txt"
    )  # source = khóa logic, KHÔNG phải path temp
    assert result == {"action": "created", "chunks_count": 1}
    # Temp dir keyed theo doc_id phải bị xóa sau khi xử lý xong.
    assert not (tmp_path / event.doc_id).exists()


def test_handle_s3_cleans_temp_even_on_error(mocker, tmp_path):
    _patch_temp_dir(mocker, tmp_path)
    worker = IngestWorker.__new__(IngestWorker)

    fake_s3_client = MagicMock()
    fake_s3_client.download_file.side_effect = RuntimeError("S3 unreachable")
    mocker.patch("app.workers.ingest_worker.get_s3_client", return_value=fake_s3_client)

    event = _s3_event()
    try:
        worker._handle_s3(event)
    except RuntimeError:
        pass

    assert not (tmp_path / event.doc_id).exists()


@pytest.mark.asyncio
async def test_process_one_clears_in_flight_only_for_gdrive_connector(mocker):
    """_process_one CHỈ gọi _clear_in_flight khi connector == 'gdrive' — S3 không
    có cơ chế in-flight tương đương (xem docstring _clear_in_flight): SQS
    notification tự nó đã là diff, không cần tự re-scan để phát hiện đổi."""
    worker = IngestWorker()
    worker.consumer = AsyncMock()
    clear = mocker.patch.object(worker, "_clear_in_flight")
    mocker.patch.object(
        worker, "_handle_created_modified", return_value={"action": "created"}
    )

    s3_event = FileIngestEvent(
        doc_id="doc:s3/documents/a.txt",
        source_path="s3/documents/a.txt",
        change_type=ChangeType.CREATED,
        remote_ref="s3://documents/a.txt",
        connector="s3",
    )
    await worker.process_message(_msg(s3_event))
    clear.assert_not_called()

    gdrive_event = FileIngestEvent(
        doc_id="doc:gdrive/a.txt",
        source_path="gdrive/a.txt",
        change_type=ChangeType.CREATED,
        connector="gdrive",
    )
    await worker.process_message(_msg(gdrive_event, offset=2))
    clear.assert_called_once_with("gdrive/a.txt")
