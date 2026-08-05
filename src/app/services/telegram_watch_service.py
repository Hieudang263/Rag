"""
Telegram Bot Watch Service (webhook — real-time, tái dùng hạ tầng webhook Drive)
================================================================================
Đăng ký webhook Telegram (``setWebhook``) trỏ vào CÙNG ``webhook-receiver`` +
``cloudflared`` tunnel đã build cho Google Drive — KHÔNG cần container/hạ tầng
mới. Telegram tự POST update vào ``/webhooks/telegram`` mỗi khi có tin nhắn mới
gửi tới bot (real-time, cùng bản chất push với Drive channel).

Khác với Drive: webhook Telegram KHÔNG có hạn — không cần vòng renew định kỳ,
chỉ cần đăng ký lại khi URL tunnel đổi (xem ``scheduler._telegram_watch_loop``).

Khác với S3/Drive stream mode: service này KHÔNG tự tải file — chỉ lọc + phát
``FileIngestEvent`` kèm ``remote_ref="telegram:<file_id>"`` tham chiếu.
``IngestWorker._handle_telegram`` (chạy ở container ``ingest-worker``, không
phải ``webhook-receiver``) mới là bên tải file thật — giữ đúng nguyên tắc "webhook
chỉ phát hiện, worker mới xử lý nặng" như Drive/S3.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path

from app.clients import telegram_client
from app.clients.kafka_client import kafka_producer
from app.clients.qdrant_client import QdrantClient, make_doc_id
from app.core.config import settings
from app.core.job_store import get_redis_client
from app.schemas.streaming import ChangeType, FileIngestEvent
from app.services.reader_service import SUPPORTED_EXTENSIONS

logger = logging.getLogger(__name__)

_SECRET_KEY = "telegram:watch:secret"

_HELP_TEXT = (
    "Gửi thẳng file (.pdf, .docx, .txt, ảnh...) vào chat này để nạp vào hệ thống.\n\n"
    "Lệnh:\n"
    "/list — xem các tài liệu đã nạp từ chat này\n"
    "/delete <tên file> — xóa 1 tài liệu (khỏi cả kho vector lẫn file gốc)\n"
    "/help — xem lại hướng dẫn này"
)


class TelegramWatchService:
    """Đăng ký webhook + xử lý update đến (gọi từ route webhook)."""

    def __init__(self) -> None:
        self.redis = get_redis_client()
        self.token = settings.telegram_bot_token
        self.qdrant = QdrantClient()

    def _resolve_base_url(self) -> str:
        """Tái dùng CÙNG URL tunnel với Drive (``tunnel_registrar`` ghi 1 lần vào
        Redis, dùng chung cho MỌI webhook trên cùng ``webhook-receiver``, không
        riêng Drive dù tên key còn mang tiền tố lịch sử "gdrive:")."""
        raw = self.redis.get("gdrive:watch:base_url")
        dynamic = raw.decode() if isinstance(raw, bytes) else raw
        return dynamic or settings.gdrive_webhook_base_url

    def _resolve_secret(self) -> str:
        stored = self.redis.get(_SECRET_KEY)
        if stored:
            return stored.decode() if isinstance(stored, bytes) else stored
        secret = settings.telegram_webhook_secret or uuid.uuid4().hex
        self.redis.set(_SECRET_KEY, secret)
        return secret

    def register_webhook(self) -> bool:
        """Đăng ký webhook Telegram. Trả False nếu thiếu điều kiện (token/base_url)
        — log rõ lý do, KHÔNG raise (best-effort, giống ``GDriveWatchService``)."""
        if not self.token:
            logger.error(
                "TelegramWatch: thiếu TELEGRAM_BOT_TOKEN, không đăng ký được webhook."
            )
            return False
        base_url = self._resolve_base_url()
        if not base_url:
            logger.error(
                "TelegramWatch: chưa có URL webhook (Redis lẫn GDRIVE_WEBHOOK_BASE_URL "
                "đều trống) — chờ tunnel_registrar dò được URL."
            )
            return False

        secret = self._resolve_secret()
        url = f"{base_url.rstrip('/')}/webhooks/telegram"
        try:
            ok = telegram_client.set_webhook(self.token, url, secret)
        except Exception:  # noqa: BLE001
            logger.exception("TelegramWatch: đăng ký webhook thất bại.")
            return False
        if ok:
            logger.info("TelegramWatch: đăng ký webhook OK [url=%s]", url)
        return ok

    def verify_token(self, token: str | None) -> bool:
        """Kiểm tra header ``X-Telegram-Bot-Api-Secret-Token`` khớp secret đã
        đăng ký."""
        return bool(token) and token == self._resolve_secret()

    # ── Xử lý update đến (gọi từ route webhook) ─────────────────────────────

    @staticmethod
    def _extract_document(update: dict) -> tuple[dict, int | None] | None:
        message = update.get("message") or update.get("channel_post")
        if not message:
            return None
        document = message.get("document")
        if not document:
            return None
        return document, (message.get("chat") or {}).get("id")

    async def _reply(self, chat_id: int | None, text: str) -> None:
        """Gửi tin nhắn best-effort (no-op nếu không xác định được chat). Lỗi gọi
        Telegram API bị nuốt (chỉ log) — tránh traceback thừa khi hàm này được
        gọi ngay trên đường xử lý lỗi khác (vd Kafka chết) mà bản thân Telegram
        API cũng đang chập chờn cùng lúc."""
        if chat_id is None:
            return
        try:
            await asyncio.to_thread(telegram_client.send_message, self.token, chat_id, text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("TelegramWatch: gửi reply lỗi cho chat %s: %s", chat_id, exc)

    def _list_sources(self, chat_id: int) -> list[str]:
        """Tên các file đã nạp từ CHAT NÀY (mỗi chat chỉ thấy tài liệu của mình).
        ``get_all_sources`` scroll toàn collection — chấp nhận được vì chỉ chạy
        khi user gõ lệnh, không phải trong vòng lặp nền."""
        prefix = f"telegram/{chat_id}/"
        sources = self.qdrant.get_all_sources(prefix=prefix)
        return sorted(src[len(prefix) :] for src in sources)

    async def _handle_command(self, message: dict, chat_id: int | None) -> None:
        """Xử lý lệnh dạng ``/lenh [tham số]``.

        Hỗ trợ tính năng Reply: Nếu user vuốt reply một tin nhắn có file đính kèm
        và gõ ``/delete``, tự động lấy tên file đó làm tham số."""
        text = (message.get("text") or "").strip()
        parts = text.split(maxsplit=1)
        command = parts[0].lower().lstrip("/")
        # Telegram cho phép gọi lệnh kèm tên bot (vd "/delete@my_bot") khi ở group.
        command = command.split("@", 1)[0]
        argument = parts[1].strip() if len(parts) > 1 else ""

        if command == "delete" and not argument:
            reply_to = message.get("reply_to_message")
            if reply_to and "document" in reply_to:
                doc = reply_to["document"]
                argument = doc.get("file_name") or f"{doc['file_id']}.bin"

        if command in ("start", "help"):
            await self._reply(chat_id, _HELP_TEXT)
            return

        if command == "list":
            if chat_id is None:
                return
            names = await asyncio.to_thread(self._list_sources, chat_id)
            if not names:
                await self._reply(chat_id, "Chưa có tài liệu nào được nạp từ chat này.")
            else:
                listing = "\n".join(f"• {name}" for name in names)
                await self._reply(
                    chat_id, f"Tài liệu đã nạp ({len(names)}):\n{listing}"
                )
            return

        if command == "delete":
            await self._handle_delete(argument, chat_id)
            return

        await self._reply(chat_id, f"Không hiểu lệnh '/{command}'. Gõ /help để xem.")

    async def _handle_delete(self, filename: str, chat_id: int | None) -> None:
        """Phát event REMOVED cho 1 file của chat này. Xác nhận cuối cùng do
        ``IngestWorker`` gửi SAU KHI xóa thật (vector + file gốc) — ở đây chỉ
        kiểm tra tồn tại rồi phát event, không tự khẳng định đã xóa."""
        if chat_id is None:
            return
        if not filename:
            await self._reply(chat_id, "Thiếu tên file. Cú pháp: /delete <tên file>")
            return

        names = await asyncio.to_thread(self._list_sources, chat_id)
        if filename not in names:
            hint = "\nGõ /list để xem danh sách." if names else ""
            await self._reply(chat_id, f"Không tìm thấy '{filename}'.{hint}")
            return

        source = f"telegram/{chat_id}/{filename}"
        event = FileIngestEvent(
            doc_id=make_doc_id(source),
            source_path=source,
            change_type=ChangeType.REMOVED,
            connector="telegram",
        )
        try:
            await kafka_producer.send_event(
                topic=settings.kafka_topic_file_events,
                value=event.to_kafka_value(),
                key=event.doc_id,
            )
        except Exception as exc:  # noqa: BLE001 - Kafka lỗi, báo NGAY thay vì im lặng
            logger.error(
                "TelegramWatch: gửi Kafka lỗi cho lệnh xóa '%s': %s", filename, exc
            )
            await self._reply(
                chat_id, f"⚠️ Lỗi hệ thống, chưa xóa được '{filename}'. Vui lòng thử lại."
            )
            return
        logger.info("TelegramWatch phát REMOVED %s", source)

    async def handle_update(self, update: dict) -> None:
        """Xử lý 1 update Telegram: lệnh text (``/list``, ``/delete``...) hoặc
        file đính kèm (lọc extension + phát ``FileIngestEvent`` tham chiếu, KHÔNG
        tải file ở đây). Phản hồi ack ngay trong chat."""
        message = update.get("message") or update.get("channel_post")
        if message:
            text = (message.get("text") or "").strip()
            if text.startswith("/"):
                await self._handle_command(
                    message, (message.get("chat") or {}).get("id")
                )
                return

        extracted = self._extract_document(update)
        if extracted is None:
            return
        document, chat_id = extracted
        filename = document.get("file_name") or f"{document['file_id']}.bin"
        suffix = Path(filename).suffix.lower()

        if suffix not in SUPPORTED_EXTENSIONS:
            await self._reply(chat_id, f"Không hỗ trợ định dạng '{filename}'.")
            return

        source = f"telegram/{chat_id}/{filename}"
        event = FileIngestEvent(
            doc_id=make_doc_id(source),
            source_path=source,
            change_type=ChangeType.CREATED,
            remote_ref=f"telegram:{document['file_id']}",
            connector="telegram",
        )
        try:
            await kafka_producer.send_event(
                topic=settings.kafka_topic_file_events,
                value=event.to_kafka_value(),
                key=event.doc_id,
            )
        except Exception as exc:  # noqa: BLE001 - Kafka lỗi, báo NGAY thay vì im lặng
            logger.error("TelegramWatch: gửi Kafka lỗi cho '%s': %s", filename, exc)
            await self._reply(
                chat_id,
                f"⚠️ Lỗi hệ thống, chưa nhận được '{filename}'. Vui lòng gửi lại.",
            )
            return
        logger.info("TelegramWatch phát CREATED %s", source)
        await self._reply(chat_id, f"Đã nhận '{filename}', đang xử lý...")
