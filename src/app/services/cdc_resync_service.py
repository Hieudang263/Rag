"""CDC Re-sync Service
====================
Service đọc toàn bộ bảng SQL (categories, products, policies, reviews) từ
Supabase PostgreSQL và phát lại CDC events ('op': 'r' - snapshot) vào Kafka.
Dùng để khôi phục vector CDC khi Qdrant bị clear/reindex.
"""

from __future__ import annotations

import base64
import decimal
import logging
import uuid
from datetime import date, datetime
from typing import Any

from app.clients.kafka_client import kafka_producer
from app.core.config import settings

logger = logging.getLogger(__name__)


def _sanitize_value(v: Any) -> Any:
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, bytes | memoryview):
        return base64.b64encode(bytes(v)).decode("ascii")
    if isinstance(v, datetime | date):
        return v.isoformat()
    return v


def _sanitize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _sanitize_value(v) for k, v in row.items()}


class CDCResyncService:
    """Khôi phục toàn bộ vector CDC từ SQL DB khi reindex."""

    def __init__(self, postgres_url: str | None = None) -> None:
        self.postgres_url = postgres_url or settings.supabase_postgres_url

    def _get_connection(self) -> Any:
        if not self.postgres_url:
            raise ValueError("SUPABASE_POSTGRES_URL chưa được cấu hình.")
        import psycopg2

        return psycopg2.connect(self.postgres_url)

    async def resync_all(self) -> dict[str, int]:
        """Đọc và phát CDC snapshot event cho 4 bảng B2C."""
        if not self.postgres_url:
            logger.warning("Chưa cấu hình SUPABASE_POSTGRES_URL -> Bỏ qua CDC re-sync.")
            return {"categories": 0, "products": 0, "policies": 0, "reviews": 0}

        counts = {"categories": 0, "products": 0, "policies": 0, "reviews": 0}

        try:
            conn = self._get_connection()
        except Exception as exc:
            logger.error("Không thể kết nối PostgreSQL để CDC re-sync: %s", exc)
            return counts

        try:
            with conn.cursor() as cursor:
                # 1. Categories
                cursor.execute("SELECT id, name FROM public.categories")
                cat_rows = cursor.fetchall()
                for row in cat_rows:
                    cat_dict = _sanitize_row({"id": row[0], "name": row[1]})
                    await self._emit_cdc_event(
                        settings.kafka_topic_cdc_categories, cat_dict, op="r"
                    )
                    counts["categories"] += 1

                # 2. Products
                cursor.execute(
                    "SELECT id, name, price, stock_quantity,"
                    " category_id, is_active, description,"
                    " slug FROM public.products"
                )
                columns = [desc[0] for desc in cursor.description]
                prod_rows = cursor.fetchall()
                for row in prod_rows:
                    prod_dict = _sanitize_row(dict(zip(columns, row, strict=False)))
                    await self._emit_cdc_event(
                        settings.kafka_topic_cdc_products, prod_dict, op="r"
                    )
                    counts["products"] += 1

                # 3. Policies
                cursor.execute(
                    "SELECT id, policy_code, category, title,"
                    " applicable_roles, version, content,"
                    " is_active FROM public.policies"
                )
                columns = [desc[0] for desc in cursor.description]
                policy_rows = cursor.fetchall()
                for row in policy_rows:
                    policy_dict = _sanitize_row(dict(zip(columns, row, strict=False)))
                    await self._emit_cdc_event(
                        settings.kafka_topic_cdc_policies, policy_dict, op="r"
                    )
                    counts["policies"] += 1

                # 4. Reviews
                cursor.execute(
                    "SELECT id, product_id, rating, comment FROM public.reviews"
                )
                columns = [desc[0] for desc in cursor.description]
                rev_rows = cursor.fetchall()
                for row in rev_rows:
                    rev_dict = _sanitize_row(dict(zip(columns, row, strict=False)))
                    await self._emit_cdc_event(
                        settings.kafka_topic_cdc_reviews, rev_dict, op="r"
                    )
                    counts["reviews"] += 1

            logger.info("Hoàn tất phát CDC re-sync snapshot events: %s", counts)
        except Exception as exc:
            logger.error("Lỗi trong quá trình CDC re-sync: %s", exc)
        finally:
            conn.close()

        return counts

    async def _emit_cdc_event(
        self, topic: str, row: dict[str, Any], op: str = "r"
    ) -> None:
        payload = {
            "payload": {
                "op": op,
                "before": None,
                "after": row,
            }
        }
        row_id = str(row.get("id", ""))
        await kafka_producer.send_event(
            topic=topic,
            value=payload,
            key=row_id,
        )
