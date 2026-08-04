import json
from pathlib import Path

from app.services.heading_service import (
    HeadingService,
    get_heading_config,
    normalize_markdown_headers,
    reload_heading_config,
)


def test_default_heading_normalization():
    """Test chuẩn hóa tiêu đề sử dụng từ khóa mặc định."""
    # 1. Từ khóa cấp 1 cố định
    text = "Mục lục\nNội dung bài viết..."
    res = normalize_markdown_headers(text)
    assert "# Mục lục" in res

    # 2. Tiêu đề dính liền với đoạn văn
    text_glued = (
        "1. Bài tập lớn số 1 Trong bài tập lớn này, các bạn cần tìm hiểu "
        "về chính sách bảo mật thông tin."
    )
    res_glued = normalize_markdown_headers(text_glued)
    assert "# 1. Bài tập lớn số 1" in res_glued
    assert "Trong bài tập lớn này, các bạn cần tìm hiểu" in res_glued

    # 3. Tiêu đề số La Mã
    text_roman = "II. PHƯƠNG PHÁP NGHIÊN CỨU"
    res_roman = normalize_markdown_headers(text_roman)
    assert "# II. PHƯƠNG PHÁP NGHIÊN CỨU" in res_roman

    # 4. Tiêu đề cấp 2
    text_l2 = "1.1. Cấu trúc hệ thống và cơ chế lưu trữ"
    res_l2 = normalize_markdown_headers(text_l2)
    assert "## 1.1. Cấu trúc hệ thống và cơ chế lưu trữ" in res_l2


def test_custom_header_keywords_json(tmp_path: Path):
    """Test sử dụng file cấu hình JSON tùy chỉnh để thêm từ khóa tiêu đề mới mà không cần sửa code."""
    custom_json = tmp_path / "custom_header_keywords.json"
    custom_data = {
        "level1_prefixes": ["Kính gửi", "Biểu mẫu"],
        "level1_numbered_keywords": ["Chương", "Chuyên đề"],
        "glued_prefixes": ["Chương", "Chuyên đề"],
    }
    custom_json.write_text(json.dumps(custom_data, ensure_ascii=False), encoding="utf-8")

    service = HeadingService(config_path=custom_json)

    # 1. Kiểm tra từ khóa bắt đầu mới "Biểu mẫu"
    res_prefix = service.normalize_markdown_headers("Biểu mẫu số 01-HD\nNội dung hướng dẫn...")
    assert "# Biểu mẫu số 01-HD" in res_prefix

    # 2. Kiểm tra từ khóa có số mới "Chuyên đề"
    res_numbered = service.normalize_markdown_headers("Chuyên đề 5 An toàn thông tin mạng")
    assert "# Chuyên đề 5 An toàn thông tin mạng" in res_numbered

    # 3. Kiểm tra từ khóa glued mới "Chuyên đề"
    text_glued = (
        "Chuyên đề 1: Tổng quan hệ thống Hệ thống được thiết kế theo kiến trúc vi dịch vụ "
        "nhằm đảm bảo tính mở rộng cao."
    )
    res_glued = service.normalize_markdown_headers(text_glued)
    assert "# Chuyên đề 1:" in res_glued
    assert "Tổng quan hệ thống Hệ thống được thiết kế theo kiến trúc vi dịch vụ" in res_glued


def test_disable_heading_rules_via_config(tmp_path: Path):
    """Test tắt quy tắc nhận diện số La Mã hoặc số phân cấp qua cấu hình JSON."""
    custom_json = tmp_path / "disable_rules.json"
    custom_data = {
        "enable_roman_numerals": False,
        "enable_numbered_headings": False,
    }
    custom_json.write_text(json.dumps(custom_data, ensure_ascii=False), encoding="utf-8")

    service = HeadingService(config_path=custom_json)

    # Số La Mã sẽ không bị chuyển thành # nữa
    res_roman = service.normalize_markdown_headers("II. PHƯƠNG PHÁP NGHIÊN CỨU")
    assert res_roman.strip() == "II. PHƯƠNG PHÁP NGHIÊN CỨU"

    # Mục số 1. 2. sẽ không bị chuyển thành # nữa
    res_num = service.normalize_markdown_headers("1. Giới thiệu chung")
    assert res_num.strip() == "1. Giới thiệu chung"


def test_reload_and_get_config():
    """Test hàm get_heading_config và reload_heading_config của dịch vụ mặc định."""
    config = get_heading_config()
    assert "glued_prefixes" in config
    assert "level1_keywords" in config
    assert config["enable_roman_numerals"] is True

    reloaded = reload_heading_config()
    assert reloaded == config
