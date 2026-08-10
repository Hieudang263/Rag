"""
S3 Watch Service (S3 Event Notification → SQS long-poll — real-time, KHÔNG polling)
====================================================================================
S3 tự đẩy event (ObjectCreated/ObjectRemoved) vào SQS ngay khi có thay đổi (cấu
hình qua ``put-bucket-notification-configuration``, xem
``config/localstack-init/01-init.sh``). Ta long-poll SQS bằng
``receive_message(WaitTimeSeconds=...)`` — request này BLOCK tới khi có message
HOẶC hết thời gian chờ, trả về NGAY khi có tin — khác hẳn bản chất với vòng lặp
"sleep(N) rồi hỏi lại" của rclone poll. Đây là pattern AWS thật dùng
(S3 → SQS/SNS → consumer), không phải hàng tự chế.

Khác với ``GDriveChangeDetector``: KHÔNG cần tự lsjson-diff hay giữ state Redis
kiểu ``gdrive:seen`` — mỗi SQS message TỰ NÓ đã là 1 thay đổi cụ thể (bucket, key,
eventName), không cần tự so sánh lại để tìm ra cái gì đổi.

Emit-then-ack: chỉ ``delete_message`` (ack khỏi queue) SAU KHI Kafka đã nhận event
bền. Nếu crash giữa chừng, SQS tự redeliver sau visibility timeout → re-emit;
``process_document_file`` dedup bằng content_hash nên an toàn khi trùng.
"""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.parse
from pathlib import Path

from app.clients.kafka_client import kafka_producer
from app.clients.qdrant_client import make_doc_id
from app.clients.s3_client import get_sqs_client
from app.core.config import settings
from app.schemas.streaming import ChangeType, FileIngestEvent
from app.services.reader_service import SUPPORTED_EXTENSIONS

logger = logging.getLogger(__name__)


class S3WatchService:
    """Long-poll SQS lấy S3 event notification, phát FileIngestEvent qua Kafka."""

    def __init__(self) -> None:
        self.sqs = get_sqs_client()
        self._queue_url: str | None = None

    def _resolve_queue_url(self) -> str:
        if not self._queue_url:
            resp = self.sqs.get_queue_url(QueueName=settings.s3_queue_name)
            self._queue_url = resp["QueueUrl"]
        return self._queue_url

    @staticmethod
    def _source_path(bucket: str, key: str) -> str:
        return f"s3/{bucket}/{key}"

    def _record_to_event(self, record: dict) -> FileIngestEvent | None:
        """1 S3 event record → FileIngestEvent, hoặc None nếu bỏ qua (extension
        không hỗ trợ / eventName lạ)."""
        event_name = record.get("eventName", "")
        s3_info = record.get("s3", {})
        bucket = s3_info.get("bucket", {}).get("name", "")
        raw_key = s3_info.get("object", {}).get("key", "")
        # S3 event key được URL-encode (vd space -> "+") — giải mã trước khi dùng.
        key = urllib.parse.unquote_plus(raw_key)
        if not bucket or not key:
            return None

        suffix = Path(key).suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            logger.debug("S3Watch: bỏ qua '%s' (extension không hỗ trợ).", key)
            return None

        source = self._source_path(bucket, key)
        if event_name.startswith("ObjectRemoved"):
            change_type = ChangeType.REMOVED
            remote_ref = None
        elif event_name.startswith("ObjectCreated"):
            change_type = ChangeType.CREATED
            remote_ref = f"s3://{bucket}/{key}"
        else:
            logger.debug("S3Watch: bỏ qua eventName lạ '%s'.", event_name)
            return None

        return FileIngestEvent(
            doc_id=make_doc_id(source),
            source_path=source,
            change_type=change_type,
            remote_ref=remote_ref,
            connector="s3",
        )

    async def _handle_message_body(self, body: str) -> int:
        """Parse 1 SQS message body (S3 event JSON) → phát Kafka event cho mỗi
        record hợp lệ. Trả số event đã phát."""
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            logger.warning("S3Watch: message body không phải JSON hợp lệ, bỏ qua.")
            return 0

        count = 0
        for record in payload.get("Records", []):
            event = self._record_to_event(record)
            if event is None:
                continue
            await kafka_producer.send_event(
                topic=settings.kafka_topic_file_events,
                value=event.to_kafka_value(),
                key=event.doc_id,
            )
            logger.info(
                "S3Watch phát %s %s", event.change_type.value, event.source_path
            )
            count += 1
        return count

    async def poll_once(self) -> int:
        """1 vòng long-poll (blocking tới WaitTimeSeconds hoặc có message). Gọi
        liên tục từ scheduler — KHÔNG cần sleep() giữa các lần gọi, vì
        receive_message tự block. Trả số event đã phát."""
        queue_url = await asyncio.to_thread(self._resolve_queue_url)
        resp = await asyncio.to_thread(
            self.sqs.receive_message,
            QueueUrl=queue_url,
            MaxNumberOfMessages=10,
            WaitTimeSeconds=settings.s3_sqs_wait_seconds,
        )
        messages = resp.get("Messages", [])
        total = 0
        for msg in messages:
            try:
                total += await self._handle_message_body(msg["Body"])
            except Exception:  # noqa: BLE001 - không được làm chết vòng poll
                logger.exception(
                    "S3Watch: xử lý message lỗi, KHÔNG xóa khỏi queue (redeliver)."
                )
                continue
            # Chỉ xóa (ack) SAU KHI Kafka đã nhận event bền (emit-then-ack).
            await asyncio.to_thread(
                self.sqs.delete_message,
                QueueUrl=queue_url,
                ReceiptHandle=msg["ReceiptHandle"],
            )
        return total
