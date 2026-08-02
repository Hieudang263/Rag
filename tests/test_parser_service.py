import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import ocr_service, parser_service
from app.services.parser_service import (
    ParserError,
    UnsupportedFormatError,
    parse_docx,
    parse_file,
    parse_image,
    parse_pdf,
)


def test_parse_pdf_extracts_text(sample_pdf: Path, pdf_sample_text: str):
    """PDF text-based trả list[str] chứa nội dung."""
    blocks = parse_pdf(sample_pdf)

    assert isinstance(blocks, list)
    assert all(isinstance(b, str) for b in blocks)
    assert pdf_sample_text.split()[0] in "\n".join(blocks)


def test_parse_docx_extracts_text(sample_docx: Path, docx_paragraphs: list[str]):
    """DOCX trả list[str] gồm mọi paragraph đã ghi."""
    blocks = parse_docx(sample_docx)

    assert isinstance(blocks, list)
    for para in docx_paragraphs:
        assert para in blocks, "Mỗi paragraph phải là một phần tử trong list"


def test_parse_pdf_scanned_ocr_disabled_returns_empty(
    scanned_pdf: Path, monkeypatch, caplog
):
    """OCR tắt: PDF không có text layer → trả [] + warning (KHÔNG raise)."""
    monkeypatch.setattr(parser_service, "settings", SimpleNamespace(ocr_enabled=False))
    with caplog.at_level(logging.WARNING):
        blocks = parse_pdf(scanned_pdf)

    assert blocks == []
    assert any(record.levelno == logging.WARNING for record in caplog.records)


def test_parse_pdf_scanned_ocr_fallback(scanned_pdf: Path, monkeypatch):
    """OCR bật: PDF scan → fallback sang ocr_service.ocr_pdf."""
    monkeypatch.setattr(parser_service, "settings", SimpleNamespace(ocr_enabled=True))
    monkeypatch.setattr(ocr_service, "ocr_pdf", lambda p: ["OCR trang 1"])

    assert parse_pdf(scanned_pdf) == ["OCR trang 1"]


def test_parse_pdf_garbled_ocr_fallback(scanned_pdf: Path, monkeypatch):
    """PDF có text rác lỗi font/OCR (>8% số từ xen kẽ chữ-số) → tự động fallback sang ocr_pdf."""
    fake_page = SimpleNamespace(
        extract_text=lambda: "2. Chucrng trinh: . 15 Mrlc d0 tich cgc d6ng g6p cho c5c ho4t dQng ctra nh6m."
    )
    monkeypatch.setattr(
        parser_service, "PdfReader", lambda p: SimpleNamespace(pages=[fake_page])
    )
    monkeypatch.setattr(parser_service, "settings", SimpleNamespace(ocr_enabled=True))
    monkeypatch.setattr(
        ocr_service,
        "ocr_pdf",
        lambda p: [
            "2. Chương trình: 15. Mức độ tích cực đóng góp cho các hoạt động của nhóm."
        ],
    )

    assert parse_pdf(scanned_pdf) == [
        "2. Chương trình: 15. Mức độ tích cực đóng góp cho các hoạt động của nhóm."
    ]


def test_parse_image_returns_ocr_text(sample_image: Path, monkeypatch):
    """parse_image trả [text] khi OCR ra text."""
    monkeypatch.setattr(ocr_service, "ocr_image", lambda p: "text từ ảnh")
    assert parse_image(sample_image) == ["text từ ảnh"]


def test_parse_image_empty_returns_empty(sample_image: Path, monkeypatch):
    """parse_image trả [] khi ảnh không có text."""
    monkeypatch.setattr(ocr_service, "ocr_image", lambda p: "")
    assert parse_image(sample_image) == []


def test_parse_docx_empty_returns_empty_and_warns(empty_docx: Path, caplog):
    """DOCX rỗng → trả [] + ghi warning."""
    with caplog.at_level(logging.WARNING):
        blocks = parse_docx(empty_docx)

    assert blocks == []
    assert any(record.levelno == logging.WARNING for record in caplog.records)


def test_parse_pdf_corrupt_raises_parsererror(corrupt_pdf: Path, caplog):
    """PDF corrupt → warning log + raise ParserError để tầng trên skip."""
    with caplog.at_level(logging.WARNING):
        with pytest.raises(ParserError):
            parse_pdf(corrupt_pdf)

    assert any(record.levelno == logging.WARNING for record in caplog.records)


def test_parse_file_dispatch(
    sample_pdf: Path, sample_docx: Path, sample_image: Path, monkeypatch
):
    """parse_file route đúng theo đuôi file (pdf/docx/ảnh) và trả list[str]."""
    monkeypatch.setattr(ocr_service, "ocr_image", lambda p: "text từ ảnh")
    assert isinstance(parse_file(sample_pdf), list)
    assert isinstance(parse_file(sample_docx), list)
    assert parse_file(sample_image) == ["text từ ảnh"]


def test_parse_file_unsupported_extension(tmp_path: Path):
    """Đuôi file lạ → UnsupportedFormatError."""
    bad = tmp_path / "data.xyz"
    bad.write_bytes(b"not a supported file")

    with pytest.raises(UnsupportedFormatError):
        parse_file(bad)


def test_parse_csv_extracts_rows(tmp_path: Path):
    """CSV trả list[str] từng dòng, bỏ qua dòng rỗng."""
    csv_file = tmp_path / "test.csv"
    csv_file.write_text(
        "Name,Age,Role\nJohn,30,Developer\n\nJane,25,Designer\n", encoding="utf-8"
    )

    blocks = parse_file(csv_file)
    assert blocks == ["Name, Age, Role", "John, 30, Developer", "Jane, 25, Designer"]


def test_normalize_unicode_nfc():
    """_normalize phải chuyển đổi chuỗi từ NFD (tổ hợp rời) sang NFC (tổ hợp sẵn)."""
    import unicodedata

    from app.services.parser_service import _normalize

    # Chuỗi NFD (tổ hợp rời) của "Hiếu Đằng"
    # 'e' + dấu mũ (u0302) + dấu sắc (u0301) → ế
    # 'a' + breve (u0306) + dấu huyền (u0300) → ằ
    nfd_text = "Hie\u0302\u0301u \u0110a\u0306\u0300ng"

    # Chuỗi NFC (tổ hợp sẵn) mong đợi
    expected_nfc = "Hiếu Đằng"

    normalized = _normalize(nfd_text)

    assert normalized == expected_nfc
    # Chuỗi NFD dài hơn chuỗi NFC vì dùng dấu tổ hợp rời
    assert len(normalized) < len(nfd_text)
    assert unicodedata.is_normalized("NFC", normalized)
