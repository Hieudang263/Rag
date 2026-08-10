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


# ---------------------------------------------------------------------------
# Tầng 0 — đọc cấu trúc file đã ghi sẵn, không đoán từ nội dung
# ---------------------------------------------------------------------------


@pytest.fixture
def styled_docx(tmp_path: Path) -> Path:
    """DOCX dùng style Heading thật của Word.

    Cố ý chọn tiêu đề KHÔNG chứa từ khóa tiếng Việt ("Chương", "Điều"...) và
    KHÔNG đánh số, để chứng minh cấp tiêu đề đến từ style chứ không từ regex.
    """
    from docx import Document as DocxDocument

    path = tmp_path / "styled.docx"
    doc = DocxDocument()
    doc.add_paragraph("Zebra Configuration Notes", style="Heading 1")
    doc.add_paragraph("Nội dung phần một nói về cấu hình chung của hệ thống.")
    doc.add_paragraph("Widget Calibration", style="Heading 2")
    doc.add_paragraph("Nội dung phần hai mô tả cách hiệu chỉnh thiết bị đo.")
    doc.save(str(path))
    return path


def test_parse_docx_reads_heading_style(styled_docx: Path):
    """Cấp tiêu đề đọc từ style Word → phát ra tiền tố Markdown tương ứng."""
    blocks = parse_docx(styled_docx)

    assert "# Zebra Configuration Notes" in blocks
    assert "## Widget Calibration" in blocks
    # Văn bản thường không bị gắn '#'
    assert "Nội dung phần một nói về cấu hình chung của hệ thống." in blocks


def test_docx_heading_level_ignores_normal_paragraph(styled_docx: Path):
    """Paragraph thường trả None; paragraph Heading trả đúng cấp."""
    from docx import Document as DocxDocument

    from app.services.parser_service import _docx_heading_level

    doc = DocxDocument(str(styled_docx))
    levels = [_docx_heading_level(p) for p in doc.paragraphs if p.text.strip()]

    assert levels == [1, None, 2, None]


def test_pdf_outline_headings_used_when_present(monkeypatch, sample_pdf: Path):
    """PDF có bookmark, pymupdf4llm không dùng được → tiêu đề lấy từ outline
    (Tầng 0), gắn vào đúng trang.

    pymupdf4llm bị vô hiệu hoá ở đây để cô lập nhánh fallback outline —
    hành vi khi pymupdf4llm hoạt động bình thường được kiểm tra riêng ở
    ``test_parse_pdf_pymupdf4llm_detects_headings_by_font_size``.
    """
    fake_pages = [
        SimpleNamespace(extract_text=lambda: "Noi dung trang mot day du chu nghia."),
        SimpleNamespace(extract_text=lambda: "Noi dung trang hai day du chu nghia."),
    ]
    fake_reader = SimpleNamespace(
        pages=fake_pages,
        outline=[
            SimpleNamespace(title="Zebra Configuration Notes"),
            [SimpleNamespace(title="Widget Calibration")],
        ],
        get_destination_page_number=lambda dest: (
            0 if dest.title == "Zebra Configuration Notes" else 1
        ),
    )
    monkeypatch.setattr(parser_service, "PdfReader", lambda p: fake_reader)
    monkeypatch.setattr(parser_service, "settings", SimpleNamespace(ocr_enabled=False))
    monkeypatch.setattr(
        parser_service, "_pymupdf4llm_pages", lambda p, expected_pages: None
    )

    blocks = parse_pdf(sample_pdf)

    assert blocks[0].startswith("# Zebra Configuration Notes\n\n")
    assert blocks[1].startswith("## Widget Calibration\n\n")


def test_pdf_without_outline_unchanged(monkeypatch, sample_pdf: Path):
    """PDF không có bookmark, pymupdf4llm không dùng được → giữ nguyên hành vi
    pypdf gốc, không thêm '#'."""
    fake_pages = [
        SimpleNamespace(extract_text=lambda: "Noi dung trang mot day du chu nghia.")
    ]
    fake_reader = SimpleNamespace(
        pages=fake_pages,
        outline=[],
        get_destination_page_number=lambda dest: 0,
    )
    monkeypatch.setattr(parser_service, "PdfReader", lambda p: fake_reader)
    monkeypatch.setattr(parser_service, "settings", SimpleNamespace(ocr_enabled=False))
    monkeypatch.setattr(
        parser_service, "_pymupdf4llm_pages", lambda p, expected_pages: None
    )

    blocks = parse_pdf(sample_pdf)

    assert blocks == ["Noi dung trang mot day du chu nghia."]


def test_parse_pdf_pymupdf4llm_detects_headings_by_font_size(tmp_path: Path):
    """Tầng 1: PDF thật (không mock) có 1 dòng cỡ chữ lớn → pymupdf4llm tự nhận
    diện đó là tiêu đề và gắn '#', dùng cỡ chữ chứ không phải danh sách từ khóa.

    Tiêu đề cố tình không khớp bất kỳ pattern nào trong header_keywords.json
    (không phải "Chương/Điều/Phần...", không đánh số) để chứng minh việc nhận
    diện không dựa vào từ khóa.
    """
    import fitz

    path = tmp_path / "font_heading.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Zebra Configuration Notes", fontsize=20)
    page.insert_text(
        (72, 110),
        "Day la doan van ban binh thuong mo ta chi tiet cac buoc cau hinh he thong.",
        fontsize=10,
    )
    doc.save(str(path))
    doc.close()

    blocks = parse_pdf(path)

    assert any(b.startswith("# Zebra Configuration Notes") for b in blocks)
