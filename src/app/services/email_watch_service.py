"""
Email Watch Service (IMAP IDLE — real-time, KHÔNG cron/poll định kỳ)
======================================================================
Giữ 1 kết nối IMAP mở, dùng lệnh ``IDLE`` để server TỰ ĐẨY thông báo khi có thư
mới (untagged response ``EXISTS``) — đúng bản chất push, khác hẳn "sleep(N) rồi
hỏi lại" mà `docs/free_doc_upload_sources.md` gợi ý ban đầu (cron/Celery Beat).

Theo giao thức IMAP (RFC 2177), phiên IDLE cần được làm mới định kỳ (khuyến
nghị không quá ~29 phút) — cùng bản chất với việc kênh Drive cần renew trước
khi hết hạn, KHÔNG phải "polling nhanh hơn".

Mỗi khi IDLE báo có hoạt động: tìm UNSEEN, chỉ xử lý mail có
``EMAIL_SUBJECT_MARKER`` (mặc định "INGEST") trong TIÊU ĐỀ — bắt buộc vì hòm
mail thường là mail cá nhân (không phải hộp thư riêng cho doanh nghiệp), tránh
nạp nhầm email đời thường. Mail KHÔNG khớp bị bỏ qua HOÀN TOÀN: không đọc nội
dung, KHÔNG đánh dấu ``\\Seen`` — không đụng gì tới trạng thái đã đọc/chưa đọc
của hộp thư cá nhân.

Mail khớp marker mà tiêu đề còn chứa ``EMAIL_DELETE_KEYWORD`` (vd
"INGEST DELETE bao_cao.pdf") là lệnh XÓA: tra ngược ``source_path`` qua Qdrant
theo tên file (không thể dựng lại từ uid — xem ``_find_sources_by_filename``),
phát ``FileIngestEvent(change_type=REMOVED)``, KHÔNG nạp attachment kèm theo.

Với mail nạp bình thường: walk MIME parts lấy file đính kèm có extension hỗ trợ
(``SUPPORTED_EXTENSIONS``), ghi ra ``EMAIL_ARCHIVE_DIR``, phát
``FileIngestEvent(connector="email")`` — ``IngestWorker`` đọc file đã ghi sẵn ở
đây (KHÔNG cần nhánh fetch riêng như S3/Telegram, vì nội dung đã tải xong ngay
tại đây, không phải tham chiếu remote_ref). Đánh dấu ``\\Seen`` sau khi phát
event xong để không quét lại — dedup thật sự vẫn dựa vào content_hash ở
``process_document_file``, ``\\Seen`` chỉ để đỡ tải lại mail cũ mỗi vòng.
"""

from __future__ import annotations

import asyncio
import email
import logging
from email.header import decode_header
from email.message import Message
from pathlib import Path

from imapclient import IMAPClient

from app.clients.kafka_client import kafka_producer
from app.clients.qdrant_client import QdrantClient, make_doc_id
from app.core.config import settings
from app.schemas.streaming import ChangeType, FileIngestEvent
from app.services.reader_service import SUPPORTED_EXTENSIONS

logger = logging.getLogger(__name__)

# RFC 2177 khuyến nghị renew IDLE trước 30 phút — đây là giới hạn giao thức,
# không phải một chu kỳ polling tự chọn.
IDLE_TIMEOUT_SECONDS = 29 * 60


class EmailWatchService:
    """Giữ 1 phiên IMAP IDLE, xử lý mail mới bằng cách emit FileIngestEvent cho
    từng file đính kèm hỗ trợ."""

    def __init__(self) -> None:
        self.client: IMAPClient | None = None
        self.qdrant = QdrantClient()

    def connect(self) -> None:
        """Blocking — gọi qua asyncio.to_thread."""
        client = IMAPClient(
            settings.email_imap_host, port=settings.email_imap_port, ssl=True
        )
        client.login(settings.email_imap_username, settings.email_imap_app_password)
        client.select_folder(settings.email_folder)
        self.client = client

    def disconnect(self) -> None:
        """Blocking — gọi qua asyncio.to_thread. Best-effort, không raise."""
        if self.client is None:
            return
        try:
            self.client.logout()
        except Exception:  # noqa: BLE001
            pass
        self.client = None

    @staticmethod
    def _decode_subject(msg: Message) -> str:
        """Giải mã Subject — xử lý cả trường hợp RFC 2047 encoded-word (tiêu đề
        có dấu, vd tiếng Việt) mà mail client mã hóa thành
        ``=?utf-8?...?=``."""
        raw_subject = msg.get("Subject", "") or ""
        parts = decode_header(raw_subject)
        return "".join(
            (
                part.decode(encoding or "utf-8", errors="ignore")
                if isinstance(part, bytes)
                else part
            )
            for part, encoding in parts
        )

    @staticmethod
    def _parse_delete_target(subject: str) -> str | None:
        """Nếu tiêu đề là lệnh xóa (``<marker> <keyword> <tên file>``, vd
        "INGEST DELETE bao_cao.pdf"), trả tên file cần xóa; else None.

        So khớp không phân biệt hoa/thường, và giữ nguyên hoa/thường của TÊN FILE
        (phần sau keyword) vì tên file trên đĩa/Qdrant là case-sensitive."""
        marker = settings.email_subject_marker
        keyword = settings.email_delete_keyword
        upper = subject.upper()
        marker_pos = upper.find(marker.upper())
        if marker_pos == -1:
            return None

        after_marker = subject[marker_pos + len(marker) :]
        keyword_pos = after_marker.upper().find(keyword.upper())
        if keyword_pos == -1:
            return None

        target = after_marker[keyword_pos + len(keyword) :].strip()
        # Bỏ dấu phân cách hay gặp khi user gõ "INGEST DELETE: file.pdf".
        return target.lstrip(":-").strip() or None

    def _find_sources_by_filename(self, filename: str) -> list[str]:
        """Tìm source_path đã nạp khớp TÊN FILE trong namespace "email/".

        Cần thiết vì ``source_path = email/<uid>/<filename>`` mà ``uid`` do server
        IMAP cấp riêng cho TỪNG mail — mail ra lệnh xóa gửi sau có uid khác hẳn,
        nên không thể dựng lại key cũ từ tên file. Phải tra ngược qua Qdrant."""
        sources = self.qdrant.get_all_sources(prefix="email/")
        return sorted(src for src in sources if Path(src).name == filename)

    async def _emit_removed(self, source: str) -> None:
        event = FileIngestEvent(
            doc_id=make_doc_id(source),
            source_path=source,
            change_type=ChangeType.REMOVED,
            connector="email",
        )
        await kafka_producer.send_event(
            topic=settings.kafka_topic_file_events,
            value=event.to_kafka_value(),
            key=event.doc_id,
        )
        logger.info("EmailWatch phát REMOVED %s", source)

    async def _handle_delete_command(self, filename: str) -> int:
        """Phát REMOVED cho mọi tài liệu khớp tên file. Trả số event đã phát."""
        matches = await asyncio.to_thread(self._find_sources_by_filename, filename)
        if not matches:
            logger.warning(
                "EmailWatch: lệnh xóa '%s' nhưng không tìm thấy tài liệu nào khớp.",
                filename,
            )
            return 0
        for source in matches:
            await self._emit_removed(source)
        return len(matches)

    @staticmethod
    def _extract_attachments(raw: bytes) -> list[tuple[str, bytes]]:
        """Walk MIME parts -> [(filename, content), ...] cho file đính kèm có
        extension hỗ trợ. Thuần CPU, không I/O — gọi trực tiếp, không cần thread."""
        msg = email.message_from_bytes(raw)
        out: list[tuple[str, bytes]] = []
        for part in msg.walk():
            filename = part.get_filename()
            if not filename:
                continue
            suffix = Path(filename).suffix.lower()
            if suffix not in SUPPORTED_EXTENSIONS:
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            out.append((filename, payload))
        return out

    async def _process_new_messages(self) -> int:
        """Tìm UNSEEN, CHỈ xử lý mail có ``EMAIL_SUBJECT_MARKER`` trong tiêu đề
        (mail không khớp bị bỏ qua HOÀN TOÀN — không đánh dấu \\Seen, không
        đụng tới hộp thư cá nhân). Với mail khớp: phát event cho từng file đính
        kèm hỗ trợ rồi đánh dấu \\Seen. Trả số event đã phát."""
        assert self.client is not None
        uids = await asyncio.to_thread(self.client.search, ["UNSEEN"])
        if not uids:
            return 0

        count = 0
        response = await asyncio.to_thread(self.client.fetch, uids, ["RFC822"])
        for uid, data in response.items():
            raw = data.get(b"RFC822")
            if not raw:
                continue

            msg = email.message_from_bytes(raw)
            subject = self._decode_subject(msg)
            if settings.email_subject_marker.upper() not in subject.upper():
                logger.debug(
                    "EmailWatch: bỏ qua mail '%s' (thiếu marker '%s' trong tiêu "
                    "đề) — KHÔNG đánh dấu \\Seen.",
                    subject,
                    settings.email_subject_marker,
                )
                continue

            # Lệnh XÓA ("INGEST DELETE <tên file>") — xử lý rồi bỏ qua nhánh nạp
            # attachment bên dưới (1 mail chỉ làm 1 việc: nạp HOẶC xóa).
            delete_target = self._parse_delete_target(subject)
            if delete_target:
                count += await self._handle_delete_command(delete_target)
                await asyncio.to_thread(self.client.add_flags, uid, ["\\Seen"])
                continue

            for filename, content in self._extract_attachments(raw):
                source = f"email/{uid}/{filename}"
                doc_id = make_doc_id(source)
                # Lưu VĨNH VIỄN (không phải temp) — sibling của INGEST_FOLDER,
                # nằm NGOÀI vùng file_watcher watch nên không bị bắt lại.
                dest_dir = Path(settings.email_archive_dir) / str(uid)
                dest_dir.mkdir(parents=True, exist_ok=True)
                (dest_dir / filename).write_bytes(content)

                event = FileIngestEvent(
                    doc_id=doc_id,
                    source_path=source,
                    change_type=ChangeType.CREATED,
                    connector="email",
                )
                await kafka_producer.send_event(
                    topic=settings.kafka_topic_file_events,
                    value=event.to_kafka_value(),
                    key=event.doc_id,
                )
                logger.info("EmailWatch phát CREATED %s", source)
                count += 1
            await asyncio.to_thread(self.client.add_flags, uid, ["\\Seen"])
        return count

    async def idle_cycle(self) -> int:
        """1 vòng IDLE: block tới khi có phản hồi mới HOẶC hết ~29 phút (giới hạn
        RFC), rồi xử lý mail mới nếu có. Trả số event đã phát. Gọi lại NGAY sau
        khi return trong điều kiện bình thường — không sleep thêm. Lỗi giữa
        chừng → ngắt kết nối để vòng sau tự reconnect, rồi raise cho caller log."""
        if self.client is None:
            await asyncio.to_thread(self.connect)
            # Quét ngay email chưa đọc lúc vừa kết nối thành công (không chờ IDLE event)
            initial_count = await self._process_new_messages()
            if initial_count > 0:
                return initial_count
        assert self.client is not None

        try:
            await asyncio.to_thread(self.client.idle)
            try:
                responses = await asyncio.to_thread(
                    self.client.idle_check, IDLE_TIMEOUT_SECONDS
                )
            finally:
                await asyncio.to_thread(self.client.idle_done)

            if not responses:
                return 0
            return await self._process_new_messages()
        except Exception:
            await asyncio.to_thread(self.disconnect)
            raise
