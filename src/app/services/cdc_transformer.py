"""Debezium CDC Transformer Service
=================================
Chuyển đổi dữ liệu SQL Row từ 4 bảng CDC PostgreSQL (`categories`, `products`,
`policies`, `reviews`) thành Deterministic UUIDv5, Text Chunk và Qdrant Payload.
"""

from __future__ import annotations

import base64
import logging
import uuid
from typing import Any

logger = logging.getLogger(__name__)


def make_deterministic_uuid(table_name: str, row_id: Any) -> str:
    """Sinh Point ID chuẩn UUIDv5 cố định dựa trên tên bảng + ID SQL."""
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{table_name}_{row_id}"))


def update_category_cache(redis_client: Any, row: dict[str, Any]) -> None:
    """Cập nhật Redis hash `b2c:categories` (category_id -> category_name)."""
    if not redis_client or not row or "id" not in row or "name" not in row:
        return
    try:
        redis_client.hset("b2c:categories", str(row["id"]), str(row["name"]))
        logger.info(
            "Cập nhật Redis Category cache: id=%s -> name='%s'",
            row["id"],
            row["name"],
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Lỗi ghi Redis Category cache: %s", exc)


def update_product_cache(redis_client: Any, row: dict[str, Any]) -> None:
    """Cập nhật Redis hash `b2c:products` (product_id -> product_name)."""
    if not redis_client or not row or "id" not in row or "name" not in row:
        return
    try:
        redis_client.hset("b2c:products", str(row["id"]), str(row["name"]))
        logger.info(
            "Cập nhật Redis Product cache: id=%s -> name='%s'",
            row["id"],
            row["name"],
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Lỗi ghi Redis Product cache: %s", exc)


def get_category_name_with_fallback(
    category_id: Any, redis_client: Any = None, db_conn: Any = None
) -> str:
    """Tra cứu tên danh mục từ Redis cache. Nếu cache miss, kích hoạt SQL fallback
    hoặc trả về 'Chưa phân loại'.
    """
    if category_id is None:
        return "Chưa phân loại"

    cat_id_str = str(category_id)

    # 1. Thử lấy từ Redis Cache
    if redis_client:
        try:
            cached_name = redis_client.hget("b2c:categories", cat_id_str)
            if cached_name:
                if isinstance(cached_name, bytes):
                    cached_name = cached_name.decode("utf-8")
                return str(cached_name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi đọc Redis Category cache: %s", exc)

    # 2. SQL Fallback (nếu db_conn được cung cấp)
    if db_conn:
        try:
            with db_conn.cursor() as cursor:
                cursor.execute(
                    "SELECT name FROM public.categories WHERE id = %s",
                    (category_id,),
                )
                res = cursor.fetchone()
                if res and res[0]:
                    cat_name = str(res[0])
                    if redis_client:
                        try:
                            redis_client.hset("b2c:categories", cat_id_str, cat_name)
                        except Exception:  # noqa: BLE001
                            pass
                    return cat_name
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi SQL fallback cho category_id=%s: %s", category_id, exc)

    return "Chưa phân loại"


def get_product_name_with_fallback(
    product_id: Any, redis_client: Any = None, db_conn: Any = None
) -> str:
    """Tra cứu tên sản phẩm từ Redis cache. Nếu cache miss, kích hoạt SQL fallback
    hoặc trả về 'mã <product_id>'.
    """
    if product_id is None:
        return "Chưa xác định"

    prod_id_str = str(product_id)

    # 1. Thử lấy từ Redis Cache
    if redis_client:
        try:
            cached_name = redis_client.hget("b2c:products", prod_id_str)
            if cached_name:
                if isinstance(cached_name, bytes):
                    cached_name = cached_name.decode("utf-8")
                return str(cached_name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi đọc Redis Product cache: %s", exc)

    # 2. SQL Fallback (nếu db_conn được cung cấp)
    if db_conn:
        try:
            with db_conn.cursor() as cursor:
                cursor.execute(
                    "SELECT name FROM public.products WHERE id = %s",
                    (product_id,),
                )
                res = cursor.fetchone()
                if res and res[0]:
                    prod_name = str(res[0])
                    if redis_client:
                        try:
                            redis_client.hset("b2c:products", prod_id_str, prod_name)
                        except Exception:  # noqa: BLE001
                            pass
                    return prod_name
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi SQL fallback cho product_id=%s: %s", product_id, exc)

    return f"mã {product_id}"


def format_product_row(
    row: dict[str, Any], category_name: str = "Chưa phân loại"
) -> tuple[str, str, dict[str, Any], bool]:
    """Format row từ `products` thành (doc_id, text_content, payload, is_active)."""
    row_id = row.get("id")
    doc_id = make_deterministic_uuid("products", row_id)
    is_active = bool(row.get("is_active", True))

    stock_qty = row.get("stock_quantity", 0) or 0
    stock_status = (
        f"Còn hàng ({stock_qty} sản phẩm)" if stock_qty > 0 else "Tạm hết hàng"
    )

    raw_price = row.get("price", 0) or 0
    try:
        if isinstance(raw_price, str):
            try:
                raw_bytes = base64.b64decode(raw_price)
                price_val = float(int.from_bytes(raw_bytes, byteorder="big") / 100)
            except Exception:  # noqa: BLE001
                price_val = float(raw_price)
        else:
            price_val = float(raw_price)
    except Exception:  # noqa: BLE001
        price_val = 0.0

    price_fmt = f"{int(price_val):,}"

    text_content = (
        f"[SẢN PHẨM] Mã SP: {row_id}\n"
        f"Tên sản phẩm: {row.get('name', '')}\n"
        f"Danh mục: {category_name}\n"
        f"Giá bán: {price_fmt} VNĐ\n"
        f"Tình trạng kho: {stock_status}\n"
        f"Mô tả chi tiết: {row.get('description') or 'Chưa có mô tả'}\n"
        f"Slug: {row.get('slug', '')}"
    )

    payload = {
        "doc_id": doc_id,
        "type": "product",
        "product_id": row_id,
        "name": row.get("name", ""),
        "price": price_val,
        "category_id": row.get("category_id"),
        "category_name": category_name,
        "is_active": is_active,
        "stock_quantity": stock_qty,
        "source_file": f"table:products:{row_id}",
    }

    return doc_id, text_content, payload, is_active


def format_policy_row(
    row: dict[str, Any],
) -> tuple[str, str, dict[str, Any], bool]:
    """Format row từ `policies` thành (doc_id, text_content, payload, is_active)."""
    row_id = row.get("id")
    doc_id = make_deterministic_uuid("policies", row_id)
    is_active = bool(row.get("is_active", True))

    text_content = (
        f"[CHÍNH SÁCH CỬA HÀNG]\n"
        f"Mã chính sách: {row.get('policy_code', '')}\n"
        f"Danh mục: {row.get('category', '')}\n"
        f"Tiêu đề: {row.get('title', '')}\n"
        f"Đối tượng áp dụng: {row.get('applicable_roles', 'Tất cả khách hàng')}\n"
        f"Phiên bản: v{row.get('version', 1)}\n"
        f"Nội dung chi tiết:\n"
        f"{row.get('content', '')}"
    )

    payload = {
        "doc_id": doc_id,
        "type": "policy",
        "policy_id": row_id,
        "policy_code": row.get("policy_code"),
        "title": row.get("title"),
        "is_active": is_active,
        "source_file": f"table:policies:{row_id}",
    }

    return doc_id, text_content, payload, is_active


def format_review_row(
    row: dict[str, Any], product_name: str = ""
) -> tuple[str, str, dict[str, Any]]:
    """Format row từ `reviews` thành (doc_id, text_content, payload)."""
    row_id = row.get("id")
    doc_id = make_deterministic_uuid("reviews", row_id)

    prod_info = (
        f" cho sản phẩm '{product_name}'"
        if product_name
        else f" cho sản phẩm mã {row.get('product_id')}"
    )

    cmt = row.get("comment") or "Khách hàng không để lại lời nhắn."
    text_content = (
        f"[ĐÁNH GIÁ SẢN PHẨM]\n"
        f"Đánh giá{prod_info}: {row.get('rating', 5)}/5 sao ⭐\n"
        f"Nhận xét từ khách hàng: {cmt}"
    )

    payload = {
        "doc_id": doc_id,
        "type": "review",
        "review_id": row_id,
        "product_id": row.get("product_id"),
        "product_name": product_name or f"mã {row.get('product_id')}",
        "rating": row.get("rating"),
        "comment": cmt,
        "source_file": f"table:reviews:{row_id}",
    }

    return doc_id, text_content, payload
