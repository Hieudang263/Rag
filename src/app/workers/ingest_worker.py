"""
Ingest Worker (Kafka-native, per-file streaming)
================================================
Consumer bất đồng bộ tiêu thụ topic ``document-file-events`` — mỗi message = 1 file.
Thay thế đường Celery ``ingest_task`` (folder-level ``read_all`` → chord). Đặc điểm:

  - **Per-file, RAM bounded:** gọi thẳng ``process_document_file()`` cho RIÊNG 1 file,
    không nạp cả folder vào RAM.
  - **At-Least-Once + Manual Commit:** chỉ commit offset SAU KHI upsert Qdrant + cập
    nhật job-state xong → Qdrant chết giữa chừng thì Kafka redeliver, upsert lại
    idempotent (deterministic point-id).
  - **Backpressure PULL:** ``getmany`` số bản ghi nhỏ, xử lý tuần tự → tự điều tiết theo
    sức chứa Ollama/Qdrant, không bị dội khi initial snapshot. Cũng tự pause/resume
    partition theo sức khỏe Redis (xem ``_apply_redis_backpressure``) — KHÔNG ngừng
    gọi ``getmany`` (nếu không consumer bị group coi là chết sau
    ``max_poll_interval_ms`` và bị kick → rebalance storm).
  - **Retry + DLQ:** lỗi hạ tầng (Ollama/Qdrant) retry tại chỗ ``INGEST_MAX_RETRIES``
    lần; file corrupt (ParserError) hoặc quá số lần → đẩy ``document-file-dlq`` kèm
    nhãn ``reason`` (xem ``_classify_dlq_reason``) rồi vẫn commit offset gốc để giải
    phóng partition. Nhãn ``qdrant_unavailable`` được đăng ký vào
    ``app.services.dlq_replay`` để retry dài hạn (3'/6'/12', tối đa 3 lần).
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import signal
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Any

from aiokafka import AIOKafkaConsumer

from app.clients import telegram_client
from app.clients.kafka_client import kafka_producer
from app.clients.qdrant_client import (
    QdrantClient,
    QdrantConnectionError,
    QdrantRequestError,
)
from app.clients.s3_client import get_s3_client
from app.core.config import settings
from app.core.job_store import job_store
from app.schemas.streaming import ChangeType, FileIngestEvent
from app.services.embedding_service import OllamaEmbedder
from app.services.ingest_pipeline import process_document_file
from app.services.parser_service import ParserError
from app.services.reader_service import FolderReader

logger = logging.getLogger(__name__)

# Lỗi KHÔNG nên retry: file hỏng/không đọc được → embed lại cũng vô ích, đẩy thẳng DLQ.
# QdrantRequestError (payload/schema sai) vào chung nhóm này — retry ngắn hạn cũng
# không nên phí lượt. KHÁC QdrantConnectionError (Qdrant sập thật, vẫn đáng retry).
_NON_RETRYABLE = (ParserError, OSError, UnicodeDecodeError, ValueError, QdrantRequestError)

# Nhãn lý do DLQ được phép đưa vào replay dài hạn (xem app.services.dlq_replay).
# Tách hằng số để mở rộng sau (vd Ollama) chỉ cần thêm 1 phần tử.
_REPLAYABLE_REASONS = frozenset({"qdrant_unavailable"})

# Nhịp probe Redis trong run_forever — không cần probe mỗi vòng getmany (~1s).
_REDIS_PROBE_INTERVAL_SECONDS = 3.0


def _classify_dlq_reason(exc: Exception) -> str:
    """Dán nhãn lý do rơi DLQ. Thứ tự isinstance QUAN TRỌNG: hai lớp Qdrant đều
    kế thừa RuntimeError và QdrantRequestError nằm trong _NON_RETRYABLE."""
    if isinstance(exc, QdrantConnectionError):
        return "qdrant_unavailable"
    if isinstance(exc, QdrantRequestError):
        return "qdrant_rejected"
    if isinstance(exc, _NON_RETRYABLE):
        return "file_corrupt"
    return "other_infra_error"  # vd Ollama chết — ngoài phạm vi replay hiện tại


class IngestWorker:
    """Tiêu thụ per-file event và nạp vào Qdrant."""

    def __init__(
        self,
        bootstrap_servers: str | None = None,
        topic: str | None = None,
        dlq_topic: str | None = None,
        group_id: str | None = None,
    ) -> None:
        self.bootstrap_servers = bootstrap_servers or settings.kafka_bootstrap_servers
        self.topic = topic or settings.kafka_topic_file_events
        self.dlq_topic = dlq_topic or settings.kafka_topic_file_dlq
        self.group_id = group_id or settings.ingest_consumer_group
        self.consumer: AIOKafkaConsumer | None = None
        self._running = False
        # Singleton per-process — khởi tạo 1 lần, tái dùng cho mọi message.
        self.qdrant = QdrantClient()
        self.embedder = OllamaEmbedder()
        # Semaphore giới hạn số file xử lý SONG SONG (tạo trong start() để bám loop).
        self.sem: asyncio.Semaphore | None = None
        # State cho _apply_redis_backpressure (xem run_forever).
        self._last_redis_probe = 0.0
        self._redis_down_logged = False

    def _sweep_temp_dir(self) -> None:
        """Xóa mọi temp mồ côi từ lần crash trước (đảm bảo đĩa sạch khi khởi động)."""
        temp_root = Path(settings.ingest_temp_dir)
        if temp_root.exists():
            shutil.rmtree(temp_root, ignore_errors=True)
        temp_root.mkdir(parents=True, exist_ok=True)

    async def start(self) -> None:
        self.consumer = AIOKafkaConsumer(
            self.topic,
            bootstrap_servers=self.bootstrap_servers,
            group_id=self.group_id,
            enable_auto_commit=False,  # At-Least-Once: commit thủ công sau khi xử lý
            auto_offset_reset="earliest",
        )
        await self.consumer.start()
        self._running = True
        self.sem = asyncio.Semaphore(settings.ingest_max_concurrency)
        self._sweep_temp_dir()  # dọn temp mồ côi trước khi tiêu thụ
        # Đảm bảo collection tồn tại trước khi xử lý (idempotent).
        try:
            await asyncio.to_thread(self.qdrant.ensure_collection)
        except Exception as exc:  # noqa: BLE001 - không được chết lúc bootstrap
            logger.warning("ensure_collection lúc start thất bại (sẽ thử lại): %s", exc)
        logger.info(
            "IngestWorker khởi chạy [topic=%s, group=%s, concurrency=%d]",
            self.topic,
            self.group_id,
            settings.ingest_max_concurrency,
        )

    async def stop(self) -> None:
        self._running = False
        if self.consumer:
            await self.consumer.stop()
            self.consumer = None
            logger.info("IngestWorker đã dừng.")

    # ── Xử lý 1 file (chạy trong thread vì process_document_file là sync + blocking) ──
    def _handle_created_modified(self, event: FileIngestEvent) -> dict:
        """Đọc 1 file + nạp Qdrant. Trả dict có 'action'. Raise nếu lỗi.

        Năm đường dữ liệu, dispatch theo ``event.connector`` (tường minh, không suy
        luận qua tiền tố ``source_path``):
          - ``connector="s3"``: boto3 tải-tạm từ S3 → xử lý → xóa temp.
          - ``connector="telegram"``: Bot API tải file đính kèm → xử lý → phản hồi
            hoàn tất vào đúng chat (file lưu vĩnh viễn ở TELEGRAM_ARCHIVE_DIR).
          - ``connector="email"``: file đã được ``EmailWatchService`` ghi sẵn vào
            EMAIL_ARCHIVE_DIR (container ``scheduler``) → đọc trực tiếp (KHÔNG
            qua INGEST_FOLDER, vì đây là folder sibling riêng).
          - ``connector="gdrive"`` (có ``remote_ref``, stream mode): ``rclone copyto``
            tải-tạm từ Drive → xử lý → xóa temp.
          - còn lại: file đã nằm sẵn trên đĩa local (watcher / mirror) → đọc trực tiếp.
        """
        logger.info(
            "Bắt đầu đọc/parse '%s' [connector=%s]",
            event.source_path,
            event.connector or "local",
        )
        if event.connector == "s3":
            return self._handle_s3(event)

        if event.connector == "telegram":
            return self._handle_telegram(event)

        if event.connector == "email":
            return self._handle_email(event)

        if event.remote_ref:
            return self._handle_remote(event)

        abs_path = Path(settings.ingest_folder) / event.source_path
        if not abs_path.exists():
            # File đã biến mất (race với removed) → coi như bỏ qua, không phải lỗi.
            return {"action": "skipped_empty"}

        reader = FolderReader(settings.ingest_folder)
        doc = reader.read_one(abs_path)  # ParserError/OSError → non-retryable
        if doc is None:
            return {"action": "skipped_empty"}

        return self._process_doc(doc.source, doc.content, doc.identity)

    def _handle_remote(self, event: FileIngestEvent) -> dict:
        """Stream mode (Drive): ``rclone copyto`` file về temp riêng → đọc → nạp Qdrant
        → lưu bản sao vĩnh viễn vào GDRIVE_ARCHIVE_DIR (ngoài data/inbox)."""
        tmp_dir = Path(settings.ingest_temp_dir) / event.doc_id
        filename = Path(event.source_path).name
        tmp = tmp_dir / filename
        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            cmd = ["rclone", "copyto", event.remote_ref, str(tmp)]
            if settings.gdrive_folder_id:
                cmd += ["--drive-root-folder-id", settings.gdrive_folder_id]
            cmd += ["--drive-export-formats", "pdf,docx,xlsx,csv"]
            subprocess.run(cmd, capture_output=True, text=True, check=True)

            # Lưu bản sao vĩnh viễn vào data/gdrive (ngoài data/inbox)
            if tmp.exists():
                archive_dir = Path(settings.gdrive_archive_dir)
                archive_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(tmp, archive_dir / filename)

            doc = FolderReader(str(tmp_dir)).read_one(tmp)
            if doc is None:
                return {"action": "skipped_empty"}
            return self._process_doc(event.source_path, doc.content, doc.identity)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _handle_s3(self, event: FileIngestEvent) -> dict:
        """Connector S3: boto3 ``download_file`` về temp riêng → đọc → nạp Qdrant
        → lưu bản sao vĩnh viễn vào S3_ARCHIVE_DIR (ngoài data/inbox)."""
        parsed = urllib.parse.urlparse(event.remote_ref)
        bucket, key = parsed.netloc, parsed.path.lstrip("/")
        filename = Path(key).name
        tmp_dir = Path(settings.ingest_temp_dir) / event.doc_id
        tmp = tmp_dir / filename
        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            get_s3_client().download_file(bucket, key, str(tmp))

            # Lưu bản sao vĩnh viễn vào data/s3 (ngoài data/inbox)
            if tmp.exists():
                archive_dir = Path(settings.s3_archive_dir)
                archive_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(tmp, archive_dir / filename)

            doc = FolderReader(str(tmp_dir)).read_one(tmp)
            if doc is None:
                return {"action": "skipped_empty"}
            return self._process_doc(event.source_path, doc.content, doc.identity)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _handle_telegram(self, event: FileIngestEvent) -> dict:
        """Connector Telegram: Bot API tải file đính kèm (getFile + download)
        THẲNG vào ``TELEGRAM_ARCHIVE_DIR/<chat_id>/<filename>`` — lưu VĨNH VIỄN
        (không phải temp, không xóa), vì folder này nằm NGOÀI vùng
        ``file_watcher`` watch (chỉ watch ``INGEST_FOLDER``) nên không bị bắt
        lại/redundant. Sau khi xử lý xong, phản hồi trạng thái vào đúng chat
        (best-effort). ``remote_ref`` dạng ``"telegram:<file_id>"`` do
        ``TelegramWatchService`` phát ra."""
        file_id = event.remote_ref.split(":", 1)[1]
        filename = Path(event.source_path).name
        chat_id_part = event.source_path.split("/")[1]
        dest_dir = Path(settings.telegram_archive_dir) / chat_id_part
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / filename

        telegram_client.download_file(settings.telegram_bot_token, file_id, dest)
        doc = FolderReader(str(dest_dir)).read_one(dest)
        if doc is None:
            result = {"action": "skipped_empty"}
        else:
            result = self._process_doc(event.source_path, doc.content, doc.identity)
        self._notify_telegram_done(event.source_path, filename, result)
        return result

    def _handle_email(self, event: FileIngestEvent) -> dict:
        """Connector Email: file đính kèm ĐÃ được ``EmailWatchService`` ghi sẵn
        vào ``EMAIL_ARCHIVE_DIR/<uid>/<filename>`` (chạy trong container
        ``scheduler``) — ở đây chỉ đọc lại (KHÔNG tự tải), vì
        ``EMAIL_ARCHIVE_DIR`` là volume dùng CHUNG giữa ``scheduler`` (ghi) và
        ``ingest-worker`` (đọc). ``source_path`` dạng ``"email/<uid>/<filename>"``."""
        parts = event.source_path.split("/", 2)
        uid, filename = parts[1], parts[2]
        abs_path = Path(settings.email_archive_dir) / uid / filename
        if not abs_path.exists():
            return {"action": "skipped_empty"}

        doc = FolderReader(str(abs_path.parent)).read_one(abs_path)
        if doc is None:
            return {"action": "skipped_empty"}
        return self._process_doc(event.source_path, doc.content, doc.identity)

    @staticmethod
    def _telegram_chat_id(source_path: str) -> int | None:
        """Parse chat_id từ ``source_path`` dạng ``"telegram/<chat_id>/<filename>"``.
        Trả None nếu không đúng dạng (không phải nguồn Telegram / thiếu phần)."""
        parts = source_path.split("/", 2)
        if len(parts) < 2:
            return None
        try:
            return int(parts[1])
        except ValueError:
            return None

    @classmethod
    def _notify_telegram_done(
        cls, source_path: str, filename: str, result: dict
    ) -> None:
        """Phản hồi hoàn tất vào đúng chat Telegram. Best-effort (không raise) —
        1 tin nhắn UX phụ không được làm hỏng job."""
        chat_id = cls._telegram_chat_id(source_path)
        if chat_id is None:
            return

        action = result.get("action", "")
        if action == "skipped_duplicate":
            text = f"'{filename}' đã có sẵn, không cần nạp lại."
        elif action == "skipped_duplicate_content":
            text = (
                f"'{filename}' đã có nội dung giống hệt (nạp từ nguồn khác "
                "trước đó), dùng lại luôn, không nạp lại."
            )
        elif action == "skipped_empty":
            text = f"'{filename}' rỗng hoặc không đọc được nội dung."
        else:
            text = f"Đã nạp xong '{filename}', có thể hỏi ngay!"
        telegram_client.send_message(settings.telegram_bot_token, chat_id, text)

    @classmethod
    def _notify_telegram_deleted(cls, source_path: str) -> None:
        """Xác nhận đã xóa vào đúng chat Telegram — gọi SAU KHI xóa thật (vector
        + file đĩa) để tin nhắn phản ánh đúng sự thật. Best-effort."""
        chat_id = cls._telegram_chat_id(source_path)
        if chat_id is None:
            return
        filename = Path(source_path).name
        telegram_client.send_message(
            settings.telegram_bot_token,
            chat_id,
            f"Đã xóa '{filename}' khỏi hệ thống.",
        )

    @staticmethod
    def _delete_archived_file(event: FileIngestEvent) -> None:
        """Xóa file gốc đã lưu trong thư mục archive của connector (nếu có).

        CHỈ áp dụng cho connector có archive dir riêng (telegram/email). Các
        connector khác KHÔNG đụng tới:
          - gdrive mirror do ``rclone sync`` tự quản (xóa tay sẽ đá nhau với nó),
          - s3/gdrive stream mode vốn ephemeral (đã tự xóa temp sau khi nạp).
        Best-effort: lỗi chỉ log, KHÔNG raise — vector đã xóa xong rồi, không
        được để việc dọn file làm hỏng cả job."""
        archive_roots = {
            "telegram": settings.telegram_archive_dir,
            "email": settings.email_archive_dir,
            "gdrive": settings.gdrive_archive_dir,
            "s3": settings.s3_archive_dir,
            "local": settings.ingest_folder,
        }
        root = archive_roots.get(event.connector or "local")
        if not root:
            return

        prefix = f"{event.connector}/" if event.connector else ""
        if event.source_path.startswith(prefix):
            rel_path = event.source_path[len(prefix) :]
        else:
            rel_path = Path(event.source_path).name

        target = Path(root) / rel_path
        if not target.exists():
            # Thử tìm trực tiếp theo filename trong root nếu rel_path chưa khớp
            target = Path(root) / Path(event.source_path).name

        try:
            target.unlink(missing_ok=True)
            parent = target.parent
            if parent != Path(root) and parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
            logger.info("Đã xóa file gốc trên đĩa local: '%s'.", target)
        except OSError as exc:
            logger.warning("Không xóa được file gốc '%s': %s", target, exc)

    def _process_doc(self, source: str, content: str, identity: dict) -> dict:
        def _emit_step(step: str, message: str, chunks_count: int) -> None:
            # Nguồn hiển thị (gdrive/s3/email/telegram/inbox) được
            # _publish_pipeline_update suy ra từ tiền tố source, không cần
            # truyền connector vào đây.
            self._publish_pipeline_update(
                file_path=source,
                status="processing",
                step=step,
                stage="Processing",
                message=message,
                chunks_count=chunks_count,
            )
            if step == "indexing":
                # Đúng lúc process_document_file vừa qdrant_client.upsert() xong.
                self._publish_qdrant_log(
                    file_path=source,
                    stage="Upsert",
                    message=f"Upsert {chunks_count} điểm cho '{source}'",
                )

        return process_document_file(
            source=source,
            content=content,
            identity=identity,
            embedder=self.embedder,
            qdrant_client=self.qdrant,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
            chunk_strategy=settings.chunk_strategy,
            dry_run=False,
            on_step=_emit_step,
        )

    async def _process_with_retry(self, event: FileIngestEvent) -> dict:
        """Retry lỗi hạ tầng; lỗi non-retryable ném thẳng ra ngoài (→ DLQ)."""
        last_exc: Exception | None = None
        for attempt in range(1, settings.ingest_max_retries + 1):
            try:
                return await asyncio.to_thread(self._handle_created_modified, event)
            except _NON_RETRYABLE:
                raise  # file hỏng → không retry
            except Exception as exc:  # noqa: BLE001 - lỗi hạ tầng, sẽ retry
                last_exc = exc
                logger.warning(
                    "Xử lý '%s' thất bại (lần %d/%d): %s",
                    event.source_path,
                    attempt,
                    settings.ingest_max_retries,
                    exc,
                )
                if attempt < settings.ingest_max_retries:
                    await asyncio.sleep(min(2 ** (attempt - 1), 10))
        raise last_exc if last_exc else RuntimeError("unknown ingest failure")

    @staticmethod
    def _action_to_result(action: str) -> str:
        """Map action của pipeline → nhãn counter của job_store."""
        if action == "created":
            return "processed"
        if action == "updated":
            return "updated"
        return "skipped"  # skipped_duplicate / skipped_empty

    @staticmethod
    def _clear_in_flight(source_path: str) -> None:
        """Xóa cờ in_flight trong Redis sau khi xử lý xong (hoặc đẩy DLQ).

        CHỈ có ý nghĩa với connector "gdrive": cờ này tồn tại để né race của vòng
        poll lsjson-diff (``GDriveChangeDetector``) — không có tương đương ở
        connector khác (S3 không tự re-scan để phát hiện đổi, SQS notification tự
        nó đã là diff). Gọi hàm này CHỈ khi ``event.connector == "gdrive"``.

        PHẢI được gọi trong ``finally``: nếu bỏ sót (worker crash / lỗi ngoài dự
        kiến), cờ sống hết TTL và vòng poll bỏ qua MỌI thay đổi tiếp theo của file
        đó một cách âm thầm."""
        rel_path = source_path[len("gdrive/") :]
        try:
            job_store.redis.delete(f"gdrive:in_flight:{rel_path}")
            logger.debug("Đã xóa cờ in_flight cho '%s'", rel_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi xóa cờ in_flight '%s': %s", rel_path, exc)

    @staticmethod
    def _mark_gdrive_dirty(source_path: str) -> None:
        """Xóa entry ``gdrive:seen`` để vòng poll sau phát hiện lại file này.

        Detector dùng "emit-then-mark": nó ghi md5 mới vào ``gdrive:seen`` NGAY SAU
        khi phát event, tức TRƯỚC khi biết worker nạp thành công hay không. Nếu file
        rơi vào DLQ, ``seen`` đã mang md5 mới còn Qdrant vẫn giữ vector cũ → nhánh
        self-healing (dò file vắng trong Qdrant) cũng không kích hoạt vì source vẫn
        tồn tại → **thay đổi mất vĩnh viễn**. Gỡ entry để lần poll kế tiếp coi đây
        là thay đổi mới và thử lại."""
        rel_path = source_path[len("gdrive/") :]
        try:
            job_store.redis.hdel("gdrive:seen", rel_path)
            logger.info("Đã gỡ 'gdrive:seen[%s]' để poll sau retry lại.", rel_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi gỡ gdrive:seen '%s': %s", rel_path, exc)

    @staticmethod
    def _publish_pipeline_update(
        file_path: str,
        status: str = "processing",
        connector: str | None = None,
        step: str = "read_and_parse",
        stage: str = "Processing",
        message: str = "",
        chunks_count: int = 0,
    ) -> None:
        try:
            import time

            source = "inbox"
            c = (connector or "").lower()
            if "gdrive" in c or file_path.startswith("gdrive/"):
                source = "gdrive"
            elif "s3" in c or file_path.startswith("s3/"):
                source = "s3"
            elif "email" in c or file_path.startswith("email/"):
                source = "email"
            elif "telegram" in c or file_path.startswith("telegram/"):
                source = "telegram"

            filename = Path(file_path).name if file_path else "unknown"

            update_data = {
                "file_path": file_path,
                "filename": filename,
                "status": status,
                "step": step,
                "source": source,
                "stage": stage,
                "message": message,
                # Dashboard đọc thẳng field này (thay vì regex trên 'message') để
                # hiện số chunk trên node Chunker của luồng document.
                "chunks_count": chunks_count,
                "timestamp": time.time(),
            }
            job_store.redis.publish(
                "pipeline_updates", json.dumps(update_data, ensure_ascii=False)
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi phát update pipeline vào Redis: %s", exc)

    @staticmethod
    def _publish_qdrant_log(file_path: str, stage: str, message: str) -> None:
        """Log RIÊNG cho thao tác ghi/xóa vector Qdrant — cạnh log của các nguồn
        thu thập (inbox/gdrive/s3/email/telegram) trên dashboard.

        Gắn ``event_type: "qdrant_log"`` để frontend chỉ đẩy vào cột log
        ``sourceLogs['qdrant']``, KHÔNG đụng map ``documents`` (đường đã có sẵn
        ``_publish_pipeline_update`` step=indexing lo việc đó) — tránh 1 lần
        upsert bị đếm thành 2 document trên dashboard.
        """
        try:
            import time

            payload = {
                "event_type": "qdrant_log",
                "file_path": file_path,
                "filename": Path(file_path).name if file_path else "unknown",
                "status": "ok",
                "stage": stage,
                "message": message,
                "timestamp": time.time(),
            }
            job_store.redis.publish(
                "pipeline_updates", json.dumps(payload, ensure_ascii=False)
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi phát log Qdrant vào Redis: %s", exc)

    async def _process_one(self, msg: Any) -> bool:
        """Xử lý 1 message, KHÔNG commit. Trả ``True`` nếu AN TOÀN để commit (đã nạp
        xong hoặc đã chủ động đẩy DLQ), ``False`` nếu gặp lỗi NGOÀI dự kiến (Kafka/DLQ
        hỏng) — caller sẽ bỏ commit để Kafka redeliver."""
        # 0. Check Tombstone Message (null payload)
        if msg.value is None:
            logger.debug(
                "Bỏ qua Tombstone message (null payload) [topic=%s, key=%s, offset=%s]",
                msg.topic,
                msg.key,
                msg.offset,
            )
            return True

        # 1. Parse + validate event file thường
        try:
            value = json.loads(msg.value.decode("utf-8"))
            event = FileIngestEvent.from_kafka_value(value)
        except Exception as exc:  # noqa: BLE001
            logger.error("Event không hợp lệ [offset=%s]: %s", msg.offset, exc)
            await self._send_to_dlq(
                msg.value.decode("utf-8", errors="ignore"), f"Invalid event: {exc}"
            )
            return True

        filename = event.source_path
        if event.job_id:
            job_store.set_file_status(event.job_id, filename, "processing")

        self._publish_pipeline_update(
            file_path=event.source_path,
            status="processing",
            connector=event.connector,
            step="read_and_parse",
            stage="Processing",
            message=f"Đang xử lý nạp {event.source_path}",
        )

        result_label = "failed"
        try:
            # 2. Xử lý theo change_type
            if event.change_type == ChangeType.REMOVED:
                await asyncio.to_thread(self.qdrant.delete_by_source, event.source_path)
                logger.info("Đã xóa vector của '%s' (removed).", event.source_path)
                self._publish_qdrant_log(
                    file_path=event.source_path,
                    stage="Delete",
                    message=f"Xóa vector của '{event.source_path}'",
                )
                await asyncio.to_thread(self._delete_archived_file, event)
                if event.connector == "telegram":
                    await asyncio.to_thread(
                        self._notify_telegram_deleted, event.source_path
                    )
                result_label = "processed"
                self._publish_pipeline_update(
                    file_path=event.source_path,
                    status="success",
                    connector=event.connector,
                    step="completed",
                    stage="Removed",
                    message=f"Đã xóa vector {event.source_path}",
                )
            else:
                try:
                    result = await self._process_with_retry(event)
                    result_label = self._action_to_result(result.get("action", ""))
                    logger.info(
                        "Nạp '%s' xong [action=%s, chunks=%s, offset=%s]",
                        event.source_path,
                        result.get("action"),
                        result.get("chunks_count", 0),
                        msg.offset,
                    )
                    action = result.get("action", "")
                    if action.startswith("skipped"):
                        if action == "skipped_duplicate":
                            skip_message = "File chưa thay đổi, bỏ qua."
                        elif action == "skipped_duplicate_content":
                            skip_message = (
                                "Trùng nội dung với tài liệu đã có, gắn làm alias."
                            )
                        else:  # skipped_empty
                            skip_message = (
                                "File rỗng hoặc không đọc được nội dung, bỏ qua."
                            )
                        self._publish_pipeline_update(
                            file_path=event.source_path,
                            status="skipped",
                            connector=event.connector,
                            step="completed",
                            stage="Skipped",
                            message=skip_message,
                        )
                    else:
                        self._publish_pipeline_update(
                            file_path=event.source_path,
                            status="success",
                            connector=event.connector,
                            step="indexing",
                            stage="Indexed",
                            message=f"Nạp xong {result.get('chunks_count', 0)} chunks vào Qdrant",
                            chunks_count=int(result.get("chunks_count", 0) or 0),
                        )
                except Exception as exc:  # noqa: BLE001 - hết retry hoặc non-retryable
                    reason = _classify_dlq_reason(exc)
                    logger.error(
                        "Đẩy '%s' sang DLQ [reason=%s]: %s",
                        event.source_path,
                        reason,
                        exc,
                    )
                    await self._send_to_dlq(
                        json.dumps(value),
                        str(exc),
                        reason=reason,
                        doc_id=event.doc_id,
                    )
                    result_label = "failed"
                    # Gỡ state 'seen' để vòng poll sau phát hiện lại — nếu không,
                    # thay đổi này mất vĩnh viễn (xem _mark_gdrive_dirty).
                    if event.connector == "gdrive":
                        self._mark_gdrive_dirty(event.source_path)
                    self._publish_pipeline_update(
                        file_path=event.source_path,
                        status="failed",
                        connector=event.connector,
                        step="read_and_parse",
                        stage="Failed",
                        message=f"Lỗi: {exc}",
                    )

            if result_label != "failed" and event.doc_id:
                # Nạp được rồi -> quên lịch sử replay (nếu có), để sự cố SAU
                # này bắt đầu lại từ lần 1 thay vì kế thừa retry_count cũ.
                from app.services import dlq_replay

                dlq_replay.clear(event.doc_id)

            # 3. Cộng dồn counter job (chỉ khi event thuộc 1 batch job)
            if event.job_id:
                job_store.set_file_status(event.job_id, filename, result_label)
                await asyncio.to_thread(
                    job_store.increment_and_maybe_finalize,
                    event.job_id,
                    result_label,
                    settings.ingest_folder,
                )
            return True

        except Exception as exc:  # noqa: BLE001 - lỗi ngoài dự kiến (vd Kafka/DLQ hỏng)
            logger.error(
                "Lỗi ngoài dự kiến khi xử lý '%s' [offset=%s]: %s",
                event.source_path,
                msg.offset,
                exc,
            )
            return False  # KHÔNG commit → Kafka redeliver

        finally:
            # Luôn gỡ cờ, kể cả khi rơi vào nhánh lỗi ngoài dự kiến ở trên. Bỏ sót
            # ở đây = file bị vòng poll làm ngơ suốt TTL của cờ.
            if event.connector == "gdrive":
                self._clear_in_flight(event.source_path)

    async def _guarded(self, msg: Any) -> bool:
        """Bọc _process_one bằng semaphore để giới hạn số file song song."""
        assert self.sem is not None
        async with self.sem:
            return await self._process_one(msg)

    async def process_message(self, msg: Any) -> None:
        """Đường xử lý 1-message (giữ cho test/tiện dụng): xử lý xong thì commit ngay
        nếu an toàn. Đường song song trong ``run_forever`` dùng commit-theo-batch."""
        if await self._process_one(msg):
            await self._commit()

    async def _commit(self) -> None:
        if self.consumer:
            await self.consumer.commit()

    async def _send_to_dlq(
        self,
        raw_payload: str,
        error_msg: str,
        reason: str = "unknown",
        doc_id: str = "",
    ) -> None:
        """``reason``/``doc_id`` có default → không phá call-site cũ (vd nhánh
        "Invalid event" ở _process_one không phân loại được reason cụ thể)."""
        try:
            await kafka_producer.send_event(
                self.dlq_topic,
                value={"raw_payload": raw_payload, "error": error_msg, "reason": reason},
            )
            logger.info("Đã chuyển message lỗi sang DLQ '%s'.", self.dlq_topic)
        except Exception as exc:  # noqa: BLE001
            logger.error("Không gửi được DLQ: %s", exc)
        finally:
            # Ghi bản sao gọn vào Redis cho dashboard (GET /metrics/dlq) — dù gửi
            # Kafka DLQ có lỗi thì vẫn muốn thấy file này đã "chết hẳn". Suy ra
            # source_path từ payload để hiện tên file thay vì JSON thô.
            try:
                from app.services import dlq_store

                source = raw_payload
                try:
                    source = json.loads(raw_payload).get("source_path", raw_payload)
                except Exception:  # noqa: BLE001
                    pass
                dlq_store.record(str(source), error_msg, reason=reason)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Ghi dlq_store lỗi: %s", exc)

            # CHỈ nhãn "qdrant sập thật" mới được đưa vào diện retry dài hạn —
            # xem _classify_dlq_reason/_REPLAYABLE_REASONS.
            if reason in _REPLAYABLE_REASONS and doc_id:
                try:
                    from app.services import dlq_replay

                    dlq_replay.register_for_replay(doc_id, raw_payload, error_msg)
                except Exception as exc:  # noqa: BLE001
                    logger.error("Đăng ký replay lỗi cho '%s': %s", doc_id, exc)

    async def _redis_healthy(self) -> bool:
        """Ping Redis qua thread (client đồng bộ, có thể block tới
        socket_timeout=3s — xem job_store.get_redis_client)."""
        try:
            await asyncio.to_thread(job_store.redis.ping)
            return True
        except Exception:  # noqa: BLE001 - Redis chết/timeout
            return False

    async def _apply_redis_backpressure(self) -> None:
        """Pause/resume partition theo sức khỏe Redis.

        KHÔNG chặn vòng lặp (không được bỏ gọi getmany quá
        max_poll_interval_ms=5' của aiokafka, nếu không consumer bị kick khỏi
        group → rebalance storm). Thay vào đó pause partition: getmany vẫn
        được gọi đều, vẫn heartbeat, chỉ là không nhận record mới.

        job_id/lock/trạng thái là bắt buộc để 1 batch job track đúng, nên khi
        Redis chết worker CHỦ ĐỘNG ngừng nhận việc mới thay vì xử lý "chui"
        (upsert Qdrant xong nhưng không cách nào gán job_id/counter cho đúng).
        """
        now = time.monotonic()
        if now - self._last_redis_probe < _REDIS_PROBE_INTERVAL_SECONDS:
            return
        self._last_redis_probe = now

        if await self._redis_healthy():
            paused = self.consumer.paused()
            if paused:
                self.consumer.resume(*paused)
                logger.info("Redis đã hồi phục — tiếp tục tiêu thụ Kafka.")
            self._redis_down_logged = False
            return

        # pause() idempotent → gọi lại mỗi vòng cũng phủ luôn partition mới
        # được gán sau một lần rebalance xảy ra trong lúc Redis đang chết.
        assigned = self.consumer.assignment()
        if assigned:
            self.consumer.pause(*assigned)
        if not self._redis_down_logged:
            logger.error(
                "Redis mất kết nối — TẠM DỪNG nhận message mới (pause partition) "
                "cho tới khi Redis sống lại."
            )
            self._redis_down_logged = True

    async def run_forever(self) -> None:
        await self.start()
        max_conc = settings.ingest_max_concurrency
        try:
            while self._running and self.consumer:
                await self._apply_redis_backpressure()
                # Kéo tối đa max_conc message, xử lý SONG SONG (semaphore + gather).
                batch = await self.consumer.getmany(
                    timeout_ms=1000, max_records=max_conc
                )
                tasks = [
                    asyncio.create_task(self._guarded(msg))
                    for _tp, messages in batch.items()
                    for msg in messages
                ]
                if not tasks:
                    continue
                results = await asyncio.gather(*tasks, return_exceptions=True)
                # Commit-theo-batch: chỉ commit khi MỌI file trong batch an toàn (đã nạp
                # hoặc đã DLQ). Nếu có lỗi ngoài dự kiến → bỏ commit → redeliver cả
                # batch (idempotency lo phần xong). At-Least-Once dù xử lý lệch thứ tự.
                if all(r is True for r in results):
                    await self._commit()
                else:
                    logger.warning(
                        "Batch có %d file lỗi ngoài dự kiến → KHÔNG commit, redeliver.",
                        sum(1 for r in results if r is not True),
                    )
        except asyncio.CancelledError:
            logger.info("IngestWorker nhận tín hiệu hủy.")
        finally:
            await self.stop()


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    worker = IngestWorker()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, lambda: asyncio.create_task(worker.stop()))
    logger.info("Đang khởi chạy IngestWorker process...")
    await worker.run_forever()


if __name__ == "__main__":
    asyncio.run(main())
