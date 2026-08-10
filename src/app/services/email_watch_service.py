"""
Email Watch Service (IMAP IDLE — real-time, KHÔNG cron/poll định kỳ)
======================================================================
Giữ 1 kết nối IMAP mở, dùng lệnh ``IDLE`` để server TỰ ĐẨY thông báo khi có thư
mới (untagged response ``EXISTS``) — đúng bản chất push, khác hẳn "sleep(N) rồi
hỏi lại" mà `docs/free_doc_upload_sources.md` gợi ý ban đầu (cron/Celery Beat).

Theo giao thức IMAP (RFC 2177), phiên IDLE cần được làm mới định kỳ (khuyến
nghị không quá ~29 phút) — cùng bản chất với việc kênh Drive cần renew trước
khi hết hạn, KHÔNG phải "polling nhanh hơn".

Mỗi khi IDLE báo có hoạt động: tìm mail có UID mới hơn cursor đã lưu trong Redis
(``email:watch:cursor``) — KHÔNG dùng ``\\Seen``/``UNSEEN`` để phát hiện mail
mới, vì nhiều webmail (Yahoo/Gmail) tự đánh dấu ``\\Seen`` phía server cho mail
vừa rơi vào 1 thread đang mở (đúng tình huống ngay sau khi user bấm Reply vào
thread đó) — khiến UNSEEN bỏ sót mail thật sự mới, im lặng không log gì. Trong
số mail mới đó, chỉ xử lý mail có ``EMAIL_SUBJECT_MARKER`` (mặc định "INGEST")
trong TIÊU ĐỀ — bắt buộc vì hòm mail thường là mail cá nhân (không phải hộp thư
riêng cho doanh nghiệp), tránh nạp nhầm email đời thường. Mail KHÔNG khớp bị bỏ
qua HOÀN TOÀN: không đọc nội dung, KHÔNG đánh dấu ``\\Seen`` — không đụng gì tới
trạng thái đã đọc/chưa đọc của hộp thư cá nhân (cursor Redis vẫn tiến qua UID đó
để không quét lại mỗi vòng, tách biệt hoàn toàn với trạng thái mailbox thật).

Mail trùng ``Message-ID`` (SMTP client retry gửi trùng, hoặc rule mail tự
copy/forward về lại chính INBOX — cả 2 đều là nguyên nhân NGOÀI tầm kiểm soát
của app) bị chặn bằng key Redis theo hash Message-ID trước khi ghi đĩa/emit
event, tránh lưu trùng file trên đĩa dưới 2 UID khác nhau cho cùng 1 tài liệu.

Dedup dùng **two-phase state** (``HSETNX`` atomic, field ``state`` +
``uid`` + ``attempts``) thay vì claim boolean 1-lần: nếu Kafka chết giữa
chừng lúc gửi 1 mail nhiều đính kèm, key giữ ``state=in_progress`` và
``uid`` = UID của chính mail đó; lần quét sau (CÙNG uid) coi đây là "lần thử
trước thất bại" và thử lại NGAY, khác với mail thật sự trùng (UID KHÁC) thì
mới bỏ qua. Cursor KHÔNG được tiến qua UID còn dang dở (``stalled_uids`` trong
``_process_new_messages``) — nếu không, mail lỗi sẽ không bao giờ được quét
lại dù dedup key đã cho phép retry. Sau ``_EMAIL_MAX_ATTEMPTS`` lần vẫn lỗi,
mail bị bỏ hẳn (log ERROR, cursor được vượt) để không kẹt head-of-line mãi.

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
import hashlib
import logging
import unicodedata
from email.header import decode_header
from email.message import Message
from pathlib import Path

from imapclient import IMAPClient

from app.clients.kafka_client import kafka_producer
from app.clients.qdrant_client import QdrantClient, make_doc_id
from app.core.config import settings
from app.core.job_store import get_redis_client
from app.schemas.streaming import ChangeType, FileIngestEvent
from app.services.reader_service import SUPPORTED_EXTENSIONS

logger = logging.getLogger(__name__)

# RFC 2177 khuyến nghị renew IDLE trước 30 phút — đây là giới hạn giao thức,
# không phải một chu kỳ polling tự chọn.
IDLE_TIMEOUT_SECONDS = 29 * 60

# Cursor UID (thay cho phụ thuộc \Seen — xem docstring _process_new_messages).
_CURSOR_KEY = "email:watch:cursor"

# TTL của trạng thái "in_progress" trong two-phase dedup Message-ID — lưới an
# toàn CHỈ cho trường hợp tiến trình chết hẳn giữa chừng (không phải đường hồi
# phục chính — đường chính là cursor giữ lại UID dang dở, retry ngay vòng sau).
_EMAIL_INFLIGHT_TTL_SECONDS = 600

# Số lần thử tối đa cho 1 mail trước khi bỏ hẳn (coi như mất, log ERROR).
_EMAIL_MAX_ATTEMPTS = 3


class EmailWatchService:
    """Giữ 1 phiên IMAP IDLE, xử lý mail mới bằng cách emit FileIngestEvent cho
    từng file đính kèm hỗ trợ."""

    def __init__(self) -> None:
        self.client: IMAPClient | None = None
        self.qdrant = QdrantClient()
        self.redis = get_redis_client()
        self._current_uidvalidity: int | None = None

    def connect(self) -> None:
        """Blocking — gọi qua asyncio.to_thread."""
        client = IMAPClient(
            settings.email_imap_host, port=settings.email_imap_port, ssl=True
        )
        client.login(settings.email_imap_username, settings.email_imap_app_password)
        client.select_folder(settings.email_folder)
        self.client = client
        status = client.folder_status(settings.email_folder, ["UIDVALIDITY"])
        self._current_uidvalidity = status[b"UIDVALIDITY"]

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
    def _decode_rfc2047(value: str) -> str:
        """Giải mã 1 header value có thể chứa RFC 2047 encoded-word (vd tiêu đề
        hoặc filename có dấu tiếng Việt mà mail client mã hóa thành
        ``=?utf-8?...?=``). Value KHÔNG mã hóa (ASCII thường) đi qua nguyên
        vẹn — ``decode_header`` tự nhận biết.

        Chuẩn hóa NFC sau khi giải mã — 1 số mail client (vd Apple Mail) mã hóa
        chữ có dấu ở dạng NFD (tổ hợp ký tự gốc + dấu rời), khác NFC mà phần còn
        lại của hệ thống dùng (xem ``reader_service.py``) — không chuẩn hóa thì
        2 tên file "giống hệt" khi hiển thị lại lệch nhau ở tầng byte, gây so
        khớp sai (vd lệnh xóa qua tên file, hoặc content-hash theo path)."""
        parts = decode_header(value)
        decoded = "".join(
            (
                part.decode(encoding or "utf-8", errors="ignore")
                if isinstance(part, bytes)
                else part
            )
            for part, encoding in parts
        )
        return unicodedata.normalize("NFC", decoded)

    @staticmethod
    def _decode_subject(msg: Message) -> str:
        """Giải mã Subject — xem ``_decode_rfc2047``."""
        return EmailWatchService._decode_rfc2047(msg.get("Subject", "") or "")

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

    def _load_cursor(self) -> tuple[int, int] | None:
        """Đọc (last_uid, uidvalidity) đã lưu; None nếu chưa từng lưu (lần đầu)."""
        raw = self.redis.hgetall(_CURSOR_KEY)
        if not raw or b"last_uid" not in raw or b"uidvalidity" not in raw:
            return None
        return int(raw[b"last_uid"]), int(raw[b"uidvalidity"])

    def _save_cursor(self, last_uid: int, uidvalidity: int) -> None:
        self.redis.hset(
            _CURSOR_KEY, mapping={"last_uid": last_uid, "uidvalidity": uidvalidity}
        )

    def _bootstrap_cursor(self, reason: str) -> int:
        """Đặt cursor = UID lớn nhất hiện có (bỏ qua lịch sử cũ) — dùng khi chưa
        từng lưu cursor, hoặc UIDVALIDITY đổi (mailbox bị reset). Trả last_uid
        mới."""
        assert self.client is not None
        status = self.client.folder_status(settings.email_folder, ["UIDNEXT"])
        last_uid = status[b"UIDNEXT"] - 1
        logger.warning(
            "EmailWatch: bootstrap cursor (%s) → last_uid=%d.", reason, last_uid
        )
        self._save_cursor(last_uid, self._current_uidvalidity or 0)
        return last_uid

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
            # Giải mã RFC 2047 TRƯỚC khi lấy suffix — filename có dấu tiếng Việt
            # thường bị mail client mã hóa thành "=?UTF-8?B?...?=" ngay trong
            # Content-Disposition, nên đuôi file thật sự nằm trong phần mã hóa
            # (suffix lấy trên chuỗi chưa giải mã sẽ sai/không khớp
            # SUPPORTED_EXTENSIONS, khiến file bị bỏ qua trong im lặng).
            filename = EmailWatchService._decode_rfc2047(filename)

            suffix = Path(filename).suffix.lower()
            if suffix not in SUPPORTED_EXTENSIONS:
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            out.append((filename, payload))
        return out

    async def _process_new_messages(self) -> int:
        """Tìm mail có UID mới hơn cursor đã lưu (KHÔNG dùng \\Seen/UNSEEN —
        nhiều webmail tự đánh dấu \\Seen phía server cho mail vừa rơi vào 1
        thread đang mở, vd reply — khiến UNSEEN bỏ sót mail thật sự mới), CHỈ
        xử lý mail có ``EMAIL_SUBJECT_MARKER`` trong tiêu đề (mail không khớp
        bị bỏ qua HOÀN TOÀN — không đánh dấu \\Seen, không đụng tới hộp thư cá
        nhân — nhưng cursor vẫn tiến qua để không quét lại mỗi vòng). Với mail
        khớp: phát event cho từng file đính kèm hỗ trợ rồi đánh dấu \\Seen. Mail
        trùng Message-ID (do SMTP retry hoặc rule tự copy-về-INBOX) bị chặn
        trước khi ghi đĩa. Trả số event đã phát."""
        assert self.client is not None

        cursor = self._load_cursor()
        if cursor is None or cursor[1] != (self._current_uidvalidity or 0):
            reason = "lần đầu" if cursor is None else "UIDVALIDITY đổi"
            last_uid = self._bootstrap_cursor(reason)
        else:
            last_uid = cursor[0]

        uids = await asyncio.to_thread(self.client.search, ["UID", f"{last_uid + 1}:*"])
        uids = [u for u in uids if u > last_uid]
        if not uids:
            logger.debug("EmailWatch: không có UID mới (last_uid=%d).", last_uid)
            return 0

        count = 0
        # UID mà lệnh xóa/nạp lỗi giữa chừng (vd Kafka chết) — cursor KHÔNG
        # được vượt qua uid nhỏ nhất trong đây, nếu không mail lỗi sẽ không
        # bao giờ được quét lại (xem tính safe_uid cuối hàm).
        stalled_uids: list[int] = []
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

            message_id = msg.get("Message-ID")
            dedup_key = None
            if message_id:
                dedup_key = (
                    f"email:msgid:{hashlib.sha256(message_id.encode()).hexdigest()}"
                )
                # HSETNX atomic — chỉ 1 bên set được field 'state' khi key CHƯA
                # tồn tại (khác SET NX boolean cũ: ở đây cần lưu kèm uid/attempts).
                if self.redis.hsetnx(dedup_key, "state", "in_progress"):
                    self.redis.hset(dedup_key, mapping={"uid": uid, "attempts": 1})
                    self.redis.expire(dedup_key, _EMAIL_INFLIGHT_TTL_SECONDS)
                else:
                    info = self.redis.hgetall(dedup_key)
                    state = info.get(b"state", b"")
                    owner_uid = int(info.get(b"uid", 0) or 0)
                    attempts = int(info.get(b"attempts", 0) or 0)

                    if state == b"done" or owner_uid != uid:
                        # Đã xử lý xong THẬT, hoặc là bản trùng giao từ UID khác
                        # (SMTP retry / rule copy-về-INBOX) -> bỏ qua an toàn,
                        # cursor được vượt bình thường (không thêm stalled_uids).
                        logger.info(
                            "EmailWatch: bỏ qua mail trùng/đang xử lý '%s' (uid=%s).",
                            message_id,
                            uid,
                        )
                        await asyncio.to_thread(self.client.add_flags, uid, ["\\Seen"])
                        continue

                    # CÙNG uid + đang in_progress = lần thử TRƯỚC của chính mail
                    # này đã thất bại giữa chừng -> thử lại NGAY.
                    if attempts >= _EMAIL_MAX_ATTEMPTS:
                        logger.error(
                            "EmailWatch: mail uid=%s ('%s') thất bại %d lần — BỎ "
                            "QUA HẲN, người gửi cần gửi lại.",
                            uid,
                            message_id,
                            attempts,
                        )
                        self.redis.hset(dedup_key, "state", "done")
                        self.redis.expire(dedup_key, settings.email_dedup_ttl_seconds)
                        await asyncio.to_thread(self.client.add_flags, uid, ["\\Seen"])
                        continue

                    self.redis.hincrby(dedup_key, "attempts", 1)
                    self.redis.expire(dedup_key, _EMAIL_INFLIGHT_TTL_SECONDS)

            try:
                # Lệnh XÓA ("INGEST DELETE <tên file>") — xử lý rồi bỏ qua nhánh
                # nạp attachment bên dưới (1 mail chỉ làm 1 việc: nạp HOẶC xóa).
                delete_target = self._parse_delete_target(subject)
                if delete_target:
                    count += await self._handle_delete_command(delete_target)
                else:
                    for filename, content in self._extract_attachments(raw):
                        source = f"email/{uid}/{filename}"
                        doc_id = make_doc_id(source)
                        # Lưu VĨNH VIỄN (không phải temp) — sibling của
                        # INGEST_FOLDER, nằm NGOÀI vùng file_watcher watch nên
                        # không bị bắt lại.
                        dest_dir = Path(settings.email_archive_dir) / str(uid)
                        dest_dir.mkdir(parents=True, exist_ok=True)
                        (dest_dir / filename).write_bytes(content)

                        event = FileIngestEvent(
                            doc_id=doc_id,
                            source_path=source,
                            change_type=ChangeType.CREATED,
                            connector="email",
                        )
                        # Nếu send_event raise ở đây (Kafka chết giữa chừng mail
                        # nhiều đính kèm), except bên dưới bắt lại: dedup_key giữ
                        # 'in_progress', uid vào stalled_uids -> vòng sau (CÙNG
                        # uid) tự thử lại toàn bộ mail, kể cả đính kèm đã gửi
                        # thành công trước đó (an toàn: doc_id xác định, upsert
                        # Qdrant idempotent).
                        await kafka_producer.send_event(
                            topic=settings.kafka_topic_file_events,
                            value=event.to_kafka_value(),
                            key=event.doc_id,
                        )
                        logger.info("EmailWatch phát CREATED %s", source)
                        count += 1

                if dedup_key:
                    self.redis.hset(dedup_key, "state", "done")
                    self.redis.expire(dedup_key, settings.email_dedup_ttl_seconds)
                await asyncio.to_thread(self.client.add_flags, uid, ["\\Seen"])
            except Exception as exc:  # noqa: BLE001 - Kafka/đĩa lỗi giữa chừng
                logger.error(
                    "EmailWatch: mail uid=%s lỗi giữa chừng (%s) — giữ lại để thử "
                    "lại, KHÔNG đánh dấu \\Seen.",
                    uid,
                    exc,
                )
                stalled_uids.append(uid)  # dedup_key giữ 'in_progress' -> retry
                continue

        # Chỉ tiến cursor tới NGAY TRƯỚC uid dang dở nhỏ nhất; mọi uid từ đó
        # trở đi sẽ được quét lại vòng sau. Không có gì dang dở -> tiến bình
        # thường như trước.
        safe_uid = (min(stalled_uids) - 1) if stalled_uids else max(uids)
        if safe_uid > last_uid:
            self._save_cursor(safe_uid, self._current_uidvalidity or 0)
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
