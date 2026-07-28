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
    sức chứa Ollama/Qdrant, không bị dội khi initial snapshot.
  - **Retry + DLQ:** lỗi hạ tầng (Ollama/Qdrant) retry tại chỗ ``INGEST_MAX_RETRIES``
    lần; file corrupt (ParserError) hoặc quá số lần → đẩy ``document-file-dlq`` rồi vẫn
    commit offset gốc để giải phóng partition.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Any

from aiokafka import AIOKafkaConsumer

from app.clients.kafka_client import kafka_producer
from app.clients.qdrant_client import QdrantClient, QdrantPoint
from app.core.config import settings
from app.core.job_store import job_store
from app.schemas.streaming import ChangeType, FileIngestEvent
from app.services.cdc_transformer import (
    format_policy_row,
    format_product_row,
    format_review_row,
    get_category_name_with_fallback,
    get_product_name_with_fallback,
    make_deterministic_uuid,
    update_category_cache,
    update_product_cache,
)
from app.services.embedding_service import OllamaEmbedder
from app.services.ingest_pipeline import process_document_file
from app.services.parser_service import ParserError
from app.services.reader_service import FolderReader

logger = logging.getLogger(__name__)

# Lỗi KHÔNG nên retry: file hỏng/không đọc được → embed lại cũng vô ích, đẩy thẳng DLQ.
_NON_RETRYABLE = (ParserError, OSError, UnicodeDecodeError, ValueError)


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

    def _sweep_temp_dir(self) -> None:
        """Xóa mọi temp mồ côi từ lần crash trước (đảm bảo đĩa sạch khi khởi động)."""
        temp_root = Path(settings.gdrive_temp_dir)
        if temp_root.exists():
            shutil.rmtree(temp_root, ignore_errors=True)
        temp_root.mkdir(parents=True, exist_ok=True)

    async def start(self) -> None:
        topics = [
            self.topic,
            settings.kafka_topic_cdc_products,
            settings.kafka_topic_cdc_policies,
            settings.kafka_topic_cdc_reviews,
            settings.kafka_topic_cdc_categories,
        ]
        self.consumer = AIOKafkaConsumer(
            *topics,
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

        Hai đường dữ liệu:
          - ``remote_ref`` (stream mode): tải-tạm từ Drive → xử lý → xóa temp.
          - còn lại: file đã nằm sẵn trên đĩa local (watcher / mirror) → đọc trực tiếp.
        """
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
        """Stream mode: ``rclone copyto`` file về temp riêng (keyed theo doc_id để không
        đụng nhau khi song song) → đọc → nạp Qdrant → LUÔN xóa temp (kể cả lỗi)."""
        tmp_dir = Path(settings.gdrive_temp_dir) / event.doc_id
        tmp = tmp_dir / Path(event.source_path).name
        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            # remote_ref (vd "gdrive:sub/a.pdf") là đường TƯƠNG ĐỐI so với folder gốc →
            # phải truyền --drive-root-folder-id như detector lsjson, nếu không rclone
            # tìm ở gốc My Drive (SA không thấy) → exit 3.
            cmd = ["rclone", "copyto", event.remote_ref, str(tmp)]
            if settings.gdrive_folder_id:
                cmd += ["--drive-root-folder-id", settings.gdrive_folder_id]
            cmd += ["--drive-export-formats", "pdf,docx,xlsx,csv"]
            subprocess.run(cmd, capture_output=True, text=True, check=True)
            # source = khóa logic ổn định (event.source_path), KHÔNG phải path temp.
            doc = FolderReader(str(tmp_dir)).read_one(tmp)
            if doc is None:
                return {"action": "skipped_empty"}
            return self._process_doc(event.source_path, doc.content, doc.identity)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)  # (A) dọn temp sau khi xong/lỗi

    def _process_doc(self, source: str, content: str, identity: dict) -> dict:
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
        """Xóa cờ in_flight trong Redis sau khi xử lý xong (hoặc đẩy DLQ)."""
        if source_path and source_path.startswith("gdrive/"):
            rel_path = source_path[len("gdrive/") :]
            try:
                job_store.redis.delete(f"gdrive:in_flight:{rel_path}")
                logger.debug("Đã xóa cờ in_flight cho '%s'", rel_path)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Lỗi xóa cờ in_flight '%s': %s", rel_path, exc)

    async def _process_cdc_message(self, msg: Any) -> bool:
        """Xử lý sự kiện CDC Debezium cho 4 bảng Supabase B2C."""
        try:
            raw_text = msg.value.decode("utf-8")
            data = json.loads(raw_text)
        except Exception as exc:  # noqa: BLE001
            logger.error("CDC Message không hợp lệ [offset=%s]: %s", msg.offset, exc)
            return True

        payload = data.get("payload", data) if isinstance(data, dict) else {}
        op = payload.get("op")  # 'c'=create, 'u'=update, 'd'=delete
        before = payload.get("before") or {}
        after = payload.get("after") or {}

        topic = msg.topic
        try:
            if "categories" in topic:
                target_row = after if op in ("c", "u") else before
                if target_row:
                    update_category_cache(job_store.redis, target_row)
                return True

            elif "products" in topic:
                target_row = after if op in ("c", "u", "r") else before
                if target_row:
                    update_product_cache(job_store.redis, target_row)

                if op in ("c", "u", "r"):
                    is_active = bool(after.get("is_active", True))
                    doc_id = make_deterministic_uuid("products", after.get("id"))
                    if not is_active:
                        await asyncio.to_thread(self.qdrant.delete_by_doc_id, doc_id)
                        logger.info(
                            "Đã xóa vector sản phẩm is_active=False [id=%s, doc_id=%s]",
                            after.get("id"),
                            doc_id,
                        )
                    else:
                        cat_id = after.get("category_id")
                        cat_name = get_category_name_with_fallback(
                            cat_id, job_store.redis
                        )
                        doc_id, text, payload_data, _ = format_product_row(
                            after, cat_name
                        )
                        vectors = await asyncio.to_thread(self.embedder.embed, text)
                        point = QdrantPoint(
                            id=doc_id,
                            vector=vectors,
                            payload=payload_data,
                            sparse=None,
                        )
                        await asyncio.to_thread(
                            self.qdrant.upsert,
                            [point],
                        )
                        logger.info(
                            "Đã upsert CDC sản phẩm '%s' [doc_id=%s, op=%s]",
                            after.get("name"),
                            doc_id,
                            op,
                        )
                elif op == "d":
                    doc_id = make_deterministic_uuid("products", before.get("id"))
                    await asyncio.to_thread(self.qdrant.delete_by_doc_id, doc_id)
                    logger.info("Đã xóa CDC sản phẩm [doc_id=%s]", doc_id)
                return True

            elif "policies" in topic:
                if op in ("c", "u", "r"):
                    is_active = bool(after.get("is_active", True))
                    doc_id = make_deterministic_uuid("policies", after.get("id"))
                    if not is_active:
                        await asyncio.to_thread(self.qdrant.delete_by_doc_id, doc_id)
                        logger.info(
                            "Xóa chính sách is_active=False [id=%s, doc_id=%s]",
                            after.get("id"),
                            doc_id,
                        )
                    else:
                        doc_id, text, payload_data, _ = format_policy_row(after)
                        vectors = await asyncio.to_thread(self.embedder.embed, text)
                        point = QdrantPoint(
                            id=doc_id,
                            vector=vectors,
                            payload=payload_data,
                            sparse=None,
                        )
                        await asyncio.to_thread(
                            self.qdrant.upsert,
                            [point],
                        )
                        logger.info(
                            "Đã upsert CDC chính sách '%s' [doc_id=%s, op=%s]",
                            after.get("title"),
                            doc_id,
                            op,
                        )
                elif op == "d":
                    doc_id = make_deterministic_uuid("policies", before.get("id"))
                    await asyncio.to_thread(self.qdrant.delete_by_doc_id, doc_id)
                    logger.info("Đã xóa CDC chính sách [doc_id=%s]", doc_id)
                return True

            elif "reviews" in topic:
                if op in ("c", "u", "r"):
                    prod_id = after.get("product_id")
                    prod_name = get_product_name_with_fallback(prod_id, job_store.redis)
                    doc_id, text, payload_data = format_review_row(
                        after, product_name=prod_name
                    )
                    vectors = await asyncio.to_thread(self.embedder.embed, text)
                    point = QdrantPoint(
                        id=doc_id,
                        vector=vectors,
                        payload=payload_data,
                        sparse=None,
                    )
                    await asyncio.to_thread(
                        self.qdrant.upsert,
                        [point],
                    )
                    logger.info(
                        "Đã upsert CDC đánh giá cho sản phẩm '%s' [doc_id=%s]",
                        prod_name,
                        doc_id,
                    )
                elif op == "d":
                    doc_id = make_deterministic_uuid("reviews", before.get("id"))
                    await asyncio.to_thread(self.qdrant.delete_by_doc_id, doc_id)
                    logger.info("Đã xóa CDC đánh giá [doc_id=%s]", doc_id)
                return True

            return True

        except Exception as exc:  # noqa: BLE001
            logger.error(
                "Lỗi xử lý CDC Event [topic=%s, offset=%s]: %s",
                topic,
                msg.offset,
                exc,
            )
            return True

    async def _process_one(self, msg: Any) -> bool:
        """Xử lý 1 message, KHÔNG commit. Trả ``True`` nếu AN TOÀN để commit (đã nạp
        xong hoặc đã chủ động đẩy DLQ), ``False`` nếu gặp lỗi NGOÀI dự kiến (Kafka/DLQ
        hỏng) — caller sẽ bỏ commit để Kafka redeliver."""
        # 0. Check Tombstone Message (Debezium xóa key bắn payload null)
        if msg.value is None:
            logger.debug(
                "Bỏ qua Tombstone message (null payload) [topic=%s, key=%s, offset=%s]",
                msg.topic,
                msg.key,
                msg.offset,
            )
            return True

        # 0b. Router kiểm tra sự kiện CDC từ Debezium
        if msg.topic in (
            settings.kafka_topic_cdc_products,
            settings.kafka_topic_cdc_policies,
            settings.kafka_topic_cdc_reviews,
            settings.kafka_topic_cdc_categories,
        ) or msg.topic.startswith("supabase.public."):
            return await self._process_cdc_message(msg)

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

        filename = (
            event.source_path[len("gdrive/") :]
            if event.source_path.startswith("gdrive/")
            else event.source_path
        )
        if event.job_id:
            job_store.set_file_status(event.job_id, filename, "processing")

        result_label = "failed"
        try:
            # 2. Xử lý theo change_type
            if event.change_type == ChangeType.REMOVED:
                await asyncio.to_thread(self.qdrant.delete_by_source, event.source_path)
                logger.info("Đã xóa vector của '%s' (removed).", event.source_path)
                result_label = "processed"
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
                except Exception as exc:  # noqa: BLE001 - hết retry hoặc non-retryable
                    logger.error("Đẩy '%s' sang DLQ: %s", event.source_path, exc)
                    await self._send_to_dlq(json.dumps(value), str(exc))
                    result_label = "failed"

            # 3. Cộng dồn counter job (chỉ khi event thuộc 1 batch job)
            if event.job_id:
                job_store.set_file_status(event.job_id, filename, result_label)
                await asyncio.to_thread(
                    job_store.increment_and_maybe_finalize,
                    event.job_id,
                    result_label,
                    settings.ingest_folder,
                )
            # 4. Xóa cờ in_flight khi đã xử lý xong hoặc đẩy sang DLQ
            self._clear_in_flight(event.source_path)
            return True

        except Exception as exc:  # noqa: BLE001 - lỗi ngoài dự kiến (vd Kafka/DLQ hỏng)
            logger.error(
                "Lỗi ngoài dự kiến khi xử lý '%s' [offset=%s]: %s",
                event.source_path,
                msg.offset,
                exc,
            )
            return False  # KHÔNG commit → Kafka redeliver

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

    async def _send_to_dlq(self, raw_payload: str, error_msg: str) -> None:
        try:
            await kafka_producer.send_event(
                self.dlq_topic,
                value={"raw_payload": raw_payload, "error": error_msg},
            )
            logger.info("Đã chuyển message lỗi sang DLQ '%s'.", self.dlq_topic)
        except Exception as exc:  # noqa: BLE001
            logger.error("Không gửi được DLQ: %s", exc)

    async def run_forever(self) -> None:
        await self.start()
        max_conc = settings.ingest_max_concurrency
        try:
            while self._running and self.consumer:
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
