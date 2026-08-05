"""
Kafka Producer Client
=====================
Quản lý kết nối AIOKafkaProducer bất đồng bộ để gửi message vào Kafka topic.
"""

from __future__ import annotations

import base64
import decimal
import json
import logging
import socket
import uuid
from datetime import date, datetime
from typing import Any
from unittest.mock import MagicMock

from aiokafka import AIOKafkaProducer

from app.core.config import settings

logger = logging.getLogger(__name__)
for _name in ("aiokafka", "aiokafka.client", "aiokafka.producer", "aiokafka.consumer"):
    logging.getLogger(_name).setLevel(logging.CRITICAL)


def _json_default(obj: Any) -> Any:
    if isinstance(obj, uuid.UUID):
        return str(obj)
    if isinstance(obj, decimal.Decimal):
        return float(obj)
    if isinstance(obj, bytes | memoryview):
        return base64.b64encode(bytes(obj)).decode("ascii")
    if isinstance(obj, datetime | date):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _kafka_serialize_value(v: Any) -> bytes:
    if isinstance(v, bytes):
        return v
    if isinstance(v, str):
        return v.encode("utf-8")
    return json.dumps(v, default=_json_default).encode("utf-8")


def _resolve_bootstrap_servers(servers: str) -> str:
    """Nếu server host không phân giải được (e.g. 'kafka' trên máy host),
    thử dùng '127.0.0.1'."""
    parts = servers.split(":")
    if len(parts) == 2:
        host, port = parts[0], parts[1]
        try:
            socket.gethostbyname(host)
            return servers
        except socket.gaierror:
            try:
                socket.gethostbyname("127.0.0.1")
                return f"127.0.0.1:{port}"
            except Exception:
                pass
    return servers


class KafkaProducerClient:
    """Singleton/Instance client để phát tin nhắn (Producer) vào Kafka."""

    def __init__(self, bootstrap_servers: str | None = None) -> None:
        self.bootstrap_servers = bootstrap_servers or settings.kafka_bootstrap_servers
        self._producer: AIOKafkaProducer | None = None

    async def start(self) -> None:
        """Khởi chạy AIOKafkaProducer kết nối tới cluster."""
        if self._producer is None:
            bootstrap = _resolve_bootstrap_servers(self.bootstrap_servers)
            producer = AIOKafkaProducer(
                bootstrap_servers=bootstrap,
                value_serializer=_kafka_serialize_value,
                key_serializer=lambda k: k.encode("utf-8") if k else None,
            )
            try:
                await producer.start()
                self._producer = producer
                logger.info("KafkaProducerClient đã kết nối tới %s", bootstrap)
            except Exception:
                try:
                    await producer.stop()
                except Exception:
                    pass
                self._producer = None
                raise

    async def stop(self) -> None:
        """Đóng kết nối producer khi ứng dụng shutdown."""
        if self._producer is not None:
            await self._producer.stop()
            self._producer = None
            logger.info("KafkaProducerClient đã đóng kết nối.")

    async def send_event(
        self, topic: str, value: dict[str, Any], key: str | None = None
    ) -> Any:
        """
        Gửi event payload (dict) dưới dạng JSON vào topic chỉ định.
        Nếu producer chưa start, tự động start trước khi gửi.
        """
        producer_loop = getattr(self._producer, "_loop", None)
        loop_closed = (
            producer_loop.is_closed() is True
            if producer_loop and not isinstance(producer_loop, MagicMock)
            else False
        )
        if self._producer is None or loop_closed:
            self._producer = None
            await self.start()

        if self._producer is None:
            raise RuntimeError("Không thể khởi tạo Kafka Producer")

        try:
            record = await self._producer.send_and_wait(topic, value=value, key=key)
            logger.info(
                "Đã gửi message vào topic '%s' [source=%s, job_id=%s, key=%s, "
                "partition=%s, offset=%s]",
                topic,
                value.get("source_path", "?"),
                value.get("job_id") or "-",
                key,
                record.partition,
                record.offset,
            )
            return record
        except Exception:
            if self._producer is not None:
                try:
                    await self._producer.stop()
                except Exception:
                    pass
                self._producer = None
            raise


# Global Producer Instance
kafka_producer = KafkaProducerClient()
