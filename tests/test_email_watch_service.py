"""
Unit tests cho EmailWatchService: parse MIME attachment (lọc extension hỗ trợ),
xử lý mail mới (emit FileIngestEvent + đánh dấu \\Seen), và vòng idle_cycle
(connect lazy, xử lý khi có phản hồi, disconnect khi lỗi).
"""

from __future__ import annotations

import dataclasses
import email
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from unittest.mock import AsyncMock, MagicMock

import fakeredis
import pytest

from app.core.config import settings
from app.services.email_watch_service import EmailWatchService


@pytest.fixture(autouse=True)
def fake_redis_client(mocker):
    """Fake Redis cho toàn bộ test trong file — seed sẵn cursor (last_uid=0,
    uidvalidity=0) để test hiện có KHÔNG chạm nhánh bootstrap (vốn cần
    `folder_status` thật trên `self.client`, thứ mà các test dùng MagicMock
    trực tiếp không cấu hình)."""
    fake = fakeredis.FakeRedis(decode_responses=False)
    fake.hset("email:watch:cursor", mapping={"last_uid": 0, "uidvalidity": 0})
    mocker.patch("app.services.email_watch_service.get_redis_client", return_value=fake)
    return fake


def _build_email_bytes(
    attachments: list[tuple[str, bytes]],
    subject: str = "INGEST hop dong moi",
    message_id: str | None = None,
) -> bytes:
    msg = MIMEMultipart()
    msg["Subject"] = subject
    if message_id:
        msg["Message-ID"] = message_id
    msg.attach(MIMEText("Xin chào, đính kèm tài liệu.", "plain"))
    for filename, content in attachments:
        part = MIMEApplication(content, _subtype="octet-stream")
        part.add_header("Content-Disposition", "attachment", filename=filename)
        msg.attach(part)
    return msg.as_bytes()


# ── _extract_attachments ─────────────────────────────────────────────────────


def test_extract_attachments_filters_by_supported_extension():
    raw = _build_email_bytes(
        [("hop_dong.pdf", b"%PDF-fake"), ("virus.exe", b"MZ-fake")]
    )
    out = EmailWatchService._extract_attachments(raw)
    names = [name for name, _ in out]
    assert names == ["hop_dong.pdf"]


def test_extract_attachments_ignores_inline_text_body():
    raw = _build_email_bytes([])
    out = EmailWatchService._extract_attachments(raw)
    assert out == []


def test_extract_attachments_multiple_supported_files():
    raw = _build_email_bytes([("a.pdf", b"AAA"), ("b.docx", b"BBB")])
    out = EmailWatchService._extract_attachments(raw)
    assert {name for name, _ in out} == {"a.pdf", "b.docx"}


def test_extract_attachments_decodes_rfc2047_encoded_filename():
    """Nhiều mail client mã hóa filename có dấu tiếng Việt thành RFC 2047
    encoded-word NGAY TRONG Content-Disposition (vd
    ``filename="=?UTF-8?B?...?="``) — nếu không giải mã trước khi lấy suffix,
    ``Path(...).suffix`` sẽ sai và file bị lọc bỏ trong im lặng (đây là bug
    thật đã gặp: upload file tiếng Việt qua email không được nạp, không log
    gì cả)."""
    raw = (
        b"From: a@b.com\r\n"
        b"To: c@d.com\r\n"
        b"Subject: INGEST test\r\n"
        b'Content-Type: multipart/mixed; boundary="XXX"\r\n'
        b"MIME-Version: 1.0\r\n"
        b"\r\n"
        b"--XXX\r\n"
        b"Content-Type: text/plain\r\n"
        b"\r\n"
        b"noi dung\r\n"
        b"--XXX\r\n"
        b"Content-Type: application/pdf\r\n"
        b'Content-Disposition: attachment; filename="=?UTF-8?B?Q2h1zJtvzJtuZyAyICgyKS5wZGY=?="\r\n'
        b"Content-Transfer-Encoding: base64\r\n"
        b"\r\n"
        b"ZmFrZSBwZGYgY29udGVudA==\r\n"
        b"--XXX--\r\n"
    )
    out = EmailWatchService._extract_attachments(raw)
    names = [name for name, _ in out]
    assert names == ["Chương 2 (2).pdf"]


# ── _decode_subject ──────────────────────────────────────────────────────────


def test_decode_subject_plain_ascii():
    raw = _build_email_bytes([], subject="INGEST bao cao thang")
    msg = email.message_from_bytes(raw)
    assert EmailWatchService._decode_subject(msg) == "INGEST bao cao thang"


def test_decode_subject_handles_rfc2047_encoded_vietnamese():
    """Tiêu đề có dấu tiếng Việt bị mail client mã hóa RFC 2047 — phải giải mã
    đúng để so khớp marker, không được để nguyên dạng =?utf-8?...?=."""
    raw = _build_email_bytes([], subject="INGEST hợp đồng công ty")
    msg = email.message_from_bytes(raw)
    decoded = EmailWatchService._decode_subject(msg)
    assert "INGEST" in decoded
    assert "hợp đồng" in decoded


# ── _process_new_messages ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_process_new_messages_no_unseen_returns_zero(mocker):
    service = EmailWatchService()
    service.client = MagicMock()
    service.client.search.return_value = []

    count = await service._process_new_messages()

    assert count == 0
    service.client.fetch.assert_not_called()


@pytest.mark.asyncio
async def test_process_new_messages_emits_event_and_marks_seen(mocker, tmp_path):
    mocker.patch(
        "app.services.email_watch_service.settings",
        dataclasses.replace(settings, email_archive_dir=str(tmp_path)),
    )
    send_event = mocker.patch(
        "app.services.email_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )

    service = EmailWatchService()
    service.client = MagicMock()
    service.client.search.return_value = [101]
    raw = _build_email_bytes([("hop_dong.pdf", b"noi dung test")])
    service.client.fetch.return_value = {101: {b"RFC822": raw}}

    count = await service._process_new_messages()

    assert count == 1
    send_event.assert_awaited_once()
    event_value = send_event.call_args.kwargs["value"]
    assert event_value["source_path"] == "email/101/hop_dong.pdf"
    assert event_value["connector"] == "email"
    assert event_value["change_type"] == "created"
    service.client.add_flags.assert_called_once_with(101, ["\\Seen"])
    # File phải được lưu VĨNH VIỄN ở EMAIL_ARCHIVE_DIR/<uid>/<filename> — KHÔNG
    # phải temp, không bị xóa (sibling của data/inbox, ngoài vùng file_watcher).
    assert (tmp_path / "101" / "hop_dong.pdf").read_text() == "noi dung test"


@pytest.mark.asyncio
async def test_process_new_messages_ignores_mail_without_subject_marker(mocker):
    """Mail cá nhân bình thường (không có 'INGEST' trong tiêu đề) PHẢI bị bỏ qua
    HOÀN TOÀN — không emit event, KHÔNG đánh dấu \\Seen (không đụng gì tới hộp
    thư cá nhân), dù có đính kèm hợp lệ."""
    send_event = mocker.patch(
        "app.services.email_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    service = EmailWatchService()
    service.client = MagicMock()
    service.client.search.return_value = [77]
    raw = _build_email_bytes(
        [("hop_dong.pdf", b"noi dung")], subject="Re: cuoi tuan di dau choi"
    )
    service.client.fetch.return_value = {77: {b"RFC822": raw}}

    count = await service._process_new_messages()

    assert count == 0
    send_event.assert_not_awaited()
    service.client.add_flags.assert_not_called()


@pytest.mark.asyncio
async def test_process_new_messages_marker_check_is_case_insensitive(mocker, tmp_path):
    mocker.patch(
        "app.services.email_watch_service.settings",
        dataclasses.replace(settings, email_archive_dir=str(tmp_path)),
    )
    send_event = mocker.patch(
        "app.services.email_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    service = EmailWatchService()
    service.client = MagicMock()
    service.client.search.return_value = [88]
    raw = _build_email_bytes([("a.pdf", b"noi dung")], subject="ingest - bao cao quy")
    service.client.fetch.return_value = {88: {b"RFC822": raw}}

    count = await service._process_new_messages()

    assert count == 1
    send_event.assert_awaited_once()


@pytest.mark.asyncio
async def test_process_new_messages_skips_message_without_supported_attachment(
    mocker,
):
    send_event = mocker.patch(
        "app.services.email_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    service = EmailWatchService()
    service.client = MagicMock()
    service.client.search.return_value = [55]
    raw = _build_email_bytes([("virus.exe", b"MZ")])
    service.client.fetch.return_value = {55: {b"RFC822": raw}}

    count = await service._process_new_messages()

    assert count == 0
    send_event.assert_not_awaited()
    # Vẫn đánh dấu \Seen dù không có file hỗ trợ nào (mail đã được xem xét).
    service.client.add_flags.assert_called_once_with(55, ["\\Seen"])


# ── UID watermark cursor (thay \\Seen/UNSEEN) + Message-ID dedup ────────────


@pytest.mark.asyncio
async def test_process_new_messages_bootstraps_cursor_on_first_run(
    mocker, fake_redis_client
):
    """Chưa từng lưu cursor (lần đầu chạy) -> lấy UIDNEXT hiện tại làm mốc, chỉ
    tìm UID mới hơn mốc đó (KHÔNG backscan toàn bộ lịch sử mailbox)."""
    fake_redis_client.delete("email:watch:cursor")
    send_event = mocker.patch(
        "app.services.email_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    service = EmailWatchService()
    service.client = MagicMock()
    service.client.folder_status.return_value = {b"UIDNEXT": 500}
    service.client.search.return_value = []

    count = await service._process_new_messages()

    assert count == 0
    service.client.search.assert_called_once_with(["UID", "500:*"])
    cursor = fake_redis_client.hgetall("email:watch:cursor")
    assert int(cursor[b"last_uid"]) == 499
    send_event.assert_not_awaited()


@pytest.mark.asyncio
async def test_process_new_messages_finds_reply_even_if_provider_marked_seen(
    mocker, tmp_path, fake_redis_client
):
    """Regression test cho bug 'reply Re:INGEST không được nạp': mail có thể đã
    bị provider tự đánh dấu \\Seen (thread đang mở) trước khi watcher quét tới —
    nhưng vì phát hiện dựa vào UID > cursor (KHÔNG dùng UNSEEN), mail vẫn phải
    được tìm thấy và nạp bình thường."""
    mocker.patch(
        "app.services.email_watch_service.settings",
        dataclasses.replace(settings, email_archive_dir=str(tmp_path)),
    )
    fake_redis_client.hset(
        "email:watch:cursor", mapping={"last_uid": 200, "uidvalidity": 0}
    )
    send_event = mocker.patch(
        "app.services.email_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    service = EmailWatchService()
    service.client = MagicMock()
    service.client.search.return_value = [201]
    raw = _build_email_bytes(
        [("them_tai_lieu.pdf", b"noi dung moi")], subject="Re: INGEST hop dong"
    )
    service.client.fetch.return_value = {201: {b"RFC822": raw}}

    count = await service._process_new_messages()

    assert count == 1
    send_event.assert_awaited_once()
    service.client.search.assert_called_once_with(["UID", "201:*"])
    cursor = fake_redis_client.hgetall("email:watch:cursor")
    assert int(cursor[b"last_uid"]) == 201


@pytest.mark.asyncio
async def test_process_new_messages_skips_duplicate_message_id(
    mocker, tmp_path, fake_redis_client
):
    """2 UID khác nhau nhưng CÙNG Message-ID (SMTP retry / rule tự copy-về-
    INBOX) -> chỉ ghi đĩa + emit đúng 1 lần, UID thứ 2 vẫn được \\Seen."""
    mocker.patch(
        "app.services.email_watch_service.settings",
        dataclasses.replace(settings, email_archive_dir=str(tmp_path)),
    )
    send_event = mocker.patch(
        "app.services.email_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    service = EmailWatchService()
    service.client = MagicMock()
    service.client.search.return_value = [4889, 4890]
    raw = _build_email_bytes(
        [("A.pdf", b"noi dung A")], message_id="<same-msg@example.com>"
    )
    service.client.fetch.return_value = {
        4889: {b"RFC822": raw},
        4890: {b"RFC822": raw},
    }

    count = await service._process_new_messages()

    assert count == 1
    send_event.assert_awaited_once()
    assert (tmp_path / "4889" / "A.pdf").exists()
    assert not (tmp_path / "4890").exists()
    assert service.client.add_flags.call_count == 2
    seen_uids = {c.args[0] for c in service.client.add_flags.call_args_list}
    assert seen_uids == {4889, 4890}


@pytest.mark.asyncio
async def test_process_new_messages_missing_message_id_still_processed(
    mocker, tmp_path
):
    """Mail hỏng định dạng thiếu Message-ID -> fail-open, vẫn nạp bình thường
    (bỏ sót 1 trùng lặp hiếm còn hơn bỏ sót 1 mail hợp lệ thật)."""
    mocker.patch(
        "app.services.email_watch_service.settings",
        dataclasses.replace(settings, email_archive_dir=str(tmp_path)),
    )
    send_event = mocker.patch(
        "app.services.email_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    service = EmailWatchService()
    service.client = MagicMock()
    service.client.search.return_value = [301]
    raw = _build_email_bytes([("a.pdf", b"noi dung")])  # không set Message-ID
    service.client.fetch.return_value = {301: {b"RFC822": raw}}

    count = await service._process_new_messages()

    assert count == 1
    send_event.assert_awaited_once()


# ── idle_cycle ───────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_idle_cycle_connects_lazily(mocker):
    service = EmailWatchService()
    assert service.client is None

    def _fake_connect():
        service.client = MagicMock()
        service.client.idle_check.return_value = []

    mocker.patch.object(service, "connect", side_effect=_fake_connect)

    count = await service.idle_cycle()

    assert count == 0
    service.client.idle.assert_called_once()
    service.client.idle_done.assert_called_once()


@pytest.mark.asyncio
async def test_idle_cycle_processes_when_responses_present(mocker):
    service = EmailWatchService()
    service.client = MagicMock()
    service.client.idle_check.return_value = [(1, b"EXISTS")]
    process = mocker.patch.object(
        service, "_process_new_messages", new_callable=AsyncMock, return_value=3
    )

    count = await service.idle_cycle()

    assert count == 3
    process.assert_awaited_once()


@pytest.mark.asyncio
async def test_idle_cycle_disconnects_and_reraises_on_error(mocker):
    service = EmailWatchService()
    service.client = MagicMock()
    service.client.idle.side_effect = RuntimeError("connection reset")
    disconnect = mocker.patch.object(service, "disconnect")

    with pytest.raises(RuntimeError):
        await service.idle_cycle()

    disconnect.assert_called_once()


# ── Lệnh xóa qua tiêu đề ("INGEST DELETE <tên file>") ────────────────────────


def test_parse_delete_target_recognises_delete_command():
    assert (
        EmailWatchService._parse_delete_target("INGEST DELETE bao_cao.pdf")
        == "bao_cao.pdf"
    )


def test_parse_delete_target_is_case_insensitive_but_keeps_filename_case():
    """Marker/keyword không phân biệt hoa thường, nhưng TÊN FILE phải giữ nguyên
    (tên file trên đĩa và trong Qdrant là case-sensitive)."""
    assert (
        EmailWatchService._parse_delete_target("ingest delete BaoCao_Q3.PDF")
        == "BaoCao_Q3.PDF"
    )


def test_parse_delete_target_strips_separator():
    assert EmailWatchService._parse_delete_target("INGEST DELETE: a.pdf") == "a.pdf"


def test_parse_delete_target_returns_none_for_normal_ingest_subject():
    assert EmailWatchService._parse_delete_target("INGEST hop dong moi") is None


def test_parse_delete_target_returns_none_without_filename():
    assert EmailWatchService._parse_delete_target("INGEST DELETE") is None


@pytest.mark.asyncio
async def test_delete_subject_emits_removed_and_skips_attachments(mocker):
    """Mail lệnh xóa: phát REMOVED cho source tra được qua Qdrant, và KHÔNG nạp
    file đính kèm kèm theo (1 mail chỉ làm 1 việc)."""
    send_event = mocker.patch(
        "app.services.email_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    service = EmailWatchService()
    service.qdrant = MagicMock()
    # uid của mail RA LỆNH (999) khác hẳn uid của mail đã nạp trước đó (4888) —
    # đây chính là lý do phải tra ngược qua Qdrant theo tên file.
    service.qdrant.get_all_sources.return_value = {
        "email/4888/2. MLP.pdf",
        "email/4321/khac.pdf",
    }
    service.client = MagicMock()
    service.client.search.return_value = [999]
    raw = _build_email_bytes(
        [("dinh_kem_thua.pdf", b"khong duoc nap")],
        subject="INGEST DELETE 2. MLP.pdf",
    )
    service.client.fetch.return_value = {999: {b"RFC822": raw}}

    count = await service._process_new_messages()

    assert count == 1
    send_event.assert_awaited_once()
    event_value = send_event.call_args.kwargs["value"]
    assert event_value["source_path"] == "email/4888/2. MLP.pdf"
    assert event_value["change_type"] == "removed"
    assert event_value["connector"] == "email"
    service.client.add_flags.assert_called_once_with(999, ["\\Seen"])


@pytest.mark.asyncio
async def test_delete_subject_with_no_match_emits_nothing_but_marks_seen(mocker):
    send_event = mocker.patch(
        "app.services.email_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    service = EmailWatchService()
    service.qdrant = MagicMock()
    service.qdrant.get_all_sources.return_value = {"email/1/khac.pdf"}
    service.client = MagicMock()
    service.client.search.return_value = [999]
    raw = _build_email_bytes([], subject="INGEST DELETE khong_ton_tai.pdf")
    service.client.fetch.return_value = {999: {b"RFC822": raw}}

    count = await service._process_new_messages()

    assert count == 0
    send_event.assert_not_awaited()
    # Vẫn \Seen để không quét lại mail lệnh đã xử lý xong.
    service.client.add_flags.assert_called_once_with(999, ["\\Seen"])


@pytest.mark.asyncio
async def test_delete_removes_every_uid_sharing_the_filename(mocker):
    """Cùng 1 tên file gửi qua nhiều mail khác nhau -> xóa hết mọi bản."""
    send_event = mocker.patch(
        "app.services.email_watch_service.kafka_producer.send_event",
        new_callable=AsyncMock,
    )
    service = EmailWatchService()
    service.qdrant = MagicMock()
    service.qdrant.get_all_sources.return_value = {
        "email/100/trung_ten.pdf",
        "email/200/trung_ten.pdf",
    }
    service.client = MagicMock()
    service.client.search.return_value = [999]
    raw = _build_email_bytes([], subject="INGEST DELETE trung_ten.pdf")
    service.client.fetch.return_value = {999: {b"RFC822": raw}}

    count = await service._process_new_messages()

    assert count == 2
    assert send_event.await_count == 2
