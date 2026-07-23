"""
Kafka Consumer Service
======================
Tiêu thụ các event từ Kafka topic `document-ingestion-events` theo cơ chế
At-Least-Once Commit Semantics, đẩy job sang Celery Worker và gửi message hỏng
sang Dead Letter Queue (DLQ).
"""

from __future__ import annotations

import asyncio
import json
import logging
import signal
from typing import Any

from aiokafka import AIOKafkaConsumer

from app.clients.kafka_client import kafka_producer
from app.core.config import settings
from app.core.job_store import job_store
from app.tasks.ingest import ingest_task

logger = logging.getLogger(__name__)


class KafkaConsumerService:
    """Service tiêu thụ event bất đồng bộ từ Kafka Topic."""

    def __init__(
        self,
        bootstrap_servers: str | None = None,
        topic: str | None = None,
        dlq_topic: str | None = None,
        group_id: str | None = None,
    ) -> None:
        self.bootstrap_servers = bootstrap_servers or settings.kafka_bootstrap_servers
        self.topic = topic or settings.kafka_topic_ingestion
        self.dlq_topic = dlq_topic or settings.kafka_topic_dlq
        self.group_id = group_id or settings.kafka_consumer_group
        self.consumer: AIOKafkaConsumer | None = None
        self._running = False

    async def start(self) -> None:
        """Khởi tạo AIOKafkaConsumer và bắt đầu poll loop."""
        self.consumer = AIOKafkaConsumer(
            self.topic,
            bootstrap_servers=self.bootstrap_servers,
            group_id=self.group_id,
            enable_auto_commit=False,  # At-Least-Once Commit thủ công
            auto_offset_reset="earliest",
        )
        await self.consumer.start()
        self._running = True
        logger.info(
            "KafkaConsumerService đã khởi chạy [topic=%s, group=%s]",
            self.topic,
            self.group_id,
        )

    async def stop(self) -> None:
        """Dừng tiêu thụ tin nhắn và đóng kết nối."""
        self._running = False
        if self.consumer:
            await self.consumer.stop()
            self.consumer = None
            logger.info("KafkaConsumerService đã dừng thành công.")

    async def process_message(self, msg: Any) -> None:
        """
        Xử lý từng message từ Kafka.
        - Parse JSON payload.
        - Kiểm tra tính hợp lệ.
        - Lưu Job state vào Redis & dispatch Celery task.
        - Thực hiện commit offset SAU KHI dispatch thành công.
        """
        payload: dict[str, Any] | None = None
        try:
            raw_data = msg.value.decode("utf-8")
            payload = json.loads(raw_data)
        except Exception as parse_err:
            logger.error(
                "Lỗi parse JSON message [offset=%s]: %s", msg.offset, parse_err
            )
            await self._send_to_dlq(
                raw_payload=msg.value.decode("utf-8", errors="ignore"),
                error_msg=f"Invalid JSON format: {parse_err}",
            )
            if self.consumer:
                await self.consumer.commit()
            return

        if not isinstance(payload, dict) or "event_type" not in payload:
            logger.warning("Message thiếu 'event_type' hoặc không phải dict payload.")
            await self._send_to_dlq(
                raw_payload=str(payload),
                error_msg="Missing required field 'event_type'",
            )
            if self.consumer:
                await self.consumer.commit()
            return

        # Trích xuất thông tin
        job_id = payload.get("job_id")
        folder_path = payload.get("folder_path", settings.ingest_folder)

        if not job_id:
            import uuid

            job_id = str(uuid.uuid4())

        logger.info(
            "Nhận Kafka Event '%s' [job_id=%s, offset=%s]",
            payload.get("event_type"),
            job_id,
            msg.offset,
        )

        try:
            # 1. Ghi nhận Job status và Lock trong Redis
            acquired = job_store.acquire_folder_lock(folder_path, job_id)
            if not acquired:
                logger.warning("Folder lock đã bị chiếm bởi job khác, bỏ qua message.")
                if self.consumer:
                    await self.consumer.commit()
                return

            job_store.create_job(job_id)

            # 2. Dispatch Celery task
            ingest_task.apply_async(
                kwargs={"job_id": job_id, "folder_path": folder_path}
            )

            # 3. SAU KHI Redis & Celery thành công -> Commit offset (At-Least-Once)
            if self.consumer:
                await self.consumer.commit()
                logger.info(
                    "Đã commit offset %s thành công cho job_id=%s", msg.offset, job_id
                )

        except Exception as exc:
            logger.error(
                "Lỗi xử lý event job_id=%s [offset=%s]: %s.",
                job_id,
                msg.offset,
                exc,
            )
            # Thả nổi exception (không commit offset), Kafka sẽ gửi lại message sau

    async def _send_to_dlq(self, raw_payload: str, error_msg: str) -> None:
        """Đẩy tin nhắn lỗi vào Dead Letter Queue (DLQ) topic."""
        try:
            dlq_message = {
                "raw_payload": raw_payload,
                "error": error_msg,
                "dlq_topic": self.dlq_topic,
            }
            await kafka_producer.send_event(self.dlq_topic, value=dlq_message)
            logger.info("Đã chuyển message lỗi sang DLQ topic '%s'", self.dlq_topic)
        except Exception as dlq_err:
            logger.error("Không thể gửi message sang DLQ: %s", dlq_err)

    async def run_forever(self) -> None:
        """Vòng lặp tiêu thụ message liên tục."""
        await self.start()
        try:
            while self._running and self.consumer:
                msg_batch = await self.consumer.getmany(timeout_ms=1000, max_records=10)
                for _tp, messages in msg_batch.items():
                    for msg in messages:
                        await self.process_message(msg)
        except asyncio.CancelledError:
            logger.info("Polling loop nhận tín hiệu hủy.")
        finally:
            await self.stop()


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    service = KafkaConsumerService()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, lambda: asyncio.create_task(service.stop()))

    logger.info("Đang khởi chạy Kafka Consumer Service process...")
    await service.run_forever()


if __name__ == "__main__":
    asyncio.run(main())
