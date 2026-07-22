"""
Kafka Producer Client
=====================
Quản lý kết nối AIOKafkaProducer bất đồng bộ để gửi message vào Kafka topic.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from aiokafka import AIOKafkaProducer

from app.core.config import settings

logger = logging.getLogger(__name__)


class KafkaProducerClient:
    """Singleton/Instance client để phát tin nhắn (Producer) vào Kafka."""

    def __init__(self, bootstrap_servers: str | None = None) -> None:
        self.bootstrap_servers = bootstrap_servers or settings.kafka_bootstrap_servers
        self._producer: AIOKafkaProducer | None = None

    async def start(self) -> None:
        """Khởi chạy AIOKafkaProducer kết nối tới cluster."""
        if self._producer is None:
            self._producer = AIOKafkaProducer(
                bootstrap_servers=self.bootstrap_servers,
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if k else None,
            )
            await self._producer.start()
            logger.info("KafkaProducerClient đã kết nối tới %s", self.bootstrap_servers)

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
        if self._producer is None:
            await self.start()

        if self._producer is None:
            raise RuntimeError("Không thể khởi tạo Kafka Producer")

        record = await self._producer.send_and_wait(topic, value=value, key=key)
        logger.info(
            "Đã gửi message vào topic '%s' [partition=%s, offset=%s]",
            topic,
            record.partition,
            record.offset,
        )
        return record


# Global Producer Instance
kafka_producer = KafkaProducerClient()
