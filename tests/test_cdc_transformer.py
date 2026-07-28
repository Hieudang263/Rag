"""Unit Tests Cho CDC Transformer & Helper Functions
===================================================
Kiểm thử sinh UUIDv5 cố định, format văn bản tự nhiên cho 4 bảng,
xử lý cờ is_active = False, Tombstone message và Redis Category fallback.
"""

import uuid
from unittest.mock import MagicMock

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


def test_make_deterministic_uuid():
    """Kiểm thử sinh UUIDv5 cố định cho cùng 1 table + id."""
    uuid1 = make_deterministic_uuid("products", 1001)
    uuid2 = make_deterministic_uuid("products", 1001)
    uuid3 = make_deterministic_uuid("products", 1002)

    assert uuid1 == uuid2
    assert uuid1 != uuid3
    # Kiểm tra chuỗi trả về là UUIDv5 hợp lệ
    parsed_uuid = uuid.UUID(uuid1)
    assert parsed_uuid.version == 5


def test_format_product_row_active():
    """Kiểm thử format sản phẩm đang hoạt động (is_active=True)."""
    row = {
        "id": 50,
        "category_id": 2,
        "name": "Áo Sơ Mi Nam Oxford",
        "slug": "ao-so-mi-nam",
        "description": "Chất liệu cotton thoáng mát.",
        "price": 350000,
        "stock_quantity": 10,
        "is_active": True,
    }

    doc_id, text_content, payload, is_active = format_product_row(
        row, category_name="Thời trang Nam"
    )

    assert doc_id == make_deterministic_uuid("products", 50)
    assert is_active is True
    assert "Áo Sơ Mi Nam Oxford" in text_content
    assert "Thời trang Nam" in text_content
    assert "350,000 VNĐ" in text_content
    assert "Còn hàng (10 sản phẩm)" in text_content
    assert payload["price"] == 350000.0
    assert payload["type"] == "product"


def test_format_product_row_inactive():
    """Kiểm thử format sản phẩm bị ngưng hoạt động (is_active=False)."""
    row = {
        "id": 51,
        "name": "Sản phẩm ẩn",
        "price": 100000,
        "stock_quantity": 0,
        "is_active": False,
    }

    _, text_content, payload, is_active = format_product_row(row)

    assert is_active is False
    assert payload["is_active"] is False
    assert "Tạm hết hàng" in text_content


def test_format_policy_row():
    """Kiểm thử format chính sách cửa hàng."""
    row = {
        "id": 5,
        "policy_code": "POL_RETURN",
        "category": "Bảo hành",
        "title": "Chính sách đổi trả 7 ngày",
        "content": "Khách hàng được đổi trả trong vòng 7 ngày.",
        "applicable_roles": "Tất cả khách hàng",
        "version": 2,
        "is_active": True,
    }

    doc_id, text_content, payload, is_active = format_policy_row(row)

    assert doc_id == make_deterministic_uuid("policies", 5)
    assert is_active is True
    assert "POL_RETURN" in text_content
    assert "Chính sách đổi trả 7 ngày" in text_content
    assert payload["type"] == "policy"


def test_format_review_row():
    """Kiểm thử format đánh giá sản phẩm."""
    row = {
        "id": 99,
        "product_id": 50,
        "rating": 5,
        "comment": "Áo mặc rất mát, vải mịn đẹp!",
    }

    doc_id, text_content, payload = format_review_row(row, product_name="Áo Sơ Mi Nam")

    assert doc_id == make_deterministic_uuid("reviews", 99)
    assert "Áo Sơ Mi Nam" in text_content
    assert "5/5 sao ⭐" in text_content
    assert payload["type"] == "review"
    assert payload["product_name"] == "Áo Sơ Mi Nam"
    assert payload["comment"] == "Áo mặc rất mát, vải mịn đẹp!"


def test_category_cache_and_fallback():
    """Kiểm thử cập nhật Redis cache và cơ chế Fallback."""
    mock_redis = MagicMock()

    # Cập nhật cache
    update_category_cache(mock_redis, {"id": 10, "name": "Đồ Gia Dụng"})
    mock_redis.hset.assert_called_with("b2c:categories", "10", "Đồ Gia Dụng")

    # Đọc từ Redis Cache thành công
    mock_redis.hget.return_value = (
        b"\xc4\x90\xe1\xbb\x93 Gia D\xe1\xbb\xa5ng"  # bytes UTF-8
    )
    cat_name = get_category_name_with_fallback(10, redis_client=mock_redis)
    assert cat_name == "Đồ Gia Dụng"

    # Cache miss + no DB -> Trả về mặc định "Chưa phân loại"
    mock_redis.hget.return_value = None
    fallback_name = get_category_name_with_fallback(999, redis_client=mock_redis)
    assert fallback_name == "Chưa phân loại"


def test_product_cache_and_fallback():
    """Kiểm thử cập nhật Redis Product cache và cơ chế Fallback."""
    mock_redis = MagicMock()

    # Cập nhật cache
    update_product_cache(mock_redis, {"id": "p100", "name": "Giày Sneaker Chạy Bộ"})
    mock_redis.hset.assert_called_with("b2c:products", "p100", "Giày Sneaker Chạy Bộ")

    # Đọc từ Redis Cache thành công
    mock_redis.hget.return_value = "Giày Sneaker Chạy Bộ"
    prod_name = get_product_name_with_fallback("p100", redis_client=mock_redis)
    assert prod_name == "Giày Sneaker Chạy Bộ"

    # Cache miss + no DB -> Trả về mặc định "mã <id>"
    mock_redis.hget.return_value = None
    fallback_name = get_product_name_with_fallback("p999", redis_client=mock_redis)
    assert fallback_name == "mã p999"
