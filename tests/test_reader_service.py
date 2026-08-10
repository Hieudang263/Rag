import logging
import shutil
from pathlib import Path
from types import SimpleNamespace

from app.controllers import ingest_controller
from app.services import ocr_service, parser_service
from app.services.reader_service import FolderReader


def test_reader_reads_txt_and_docx(tmp_path: Path, sample_docx: Path):
    """FolderReader đọc được cả .txt và .docx trong cùng thư mục."""
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "note.txt").write_text("Nội dung file text.", encoding="utf-8")
    shutil.copy(sample_docx, inbox / "doc.docx")

    reader = FolderReader(str(inbox))
    docs = reader.read_all()

    by_source = {d.source: d for d in docs}
    assert "note.txt" in by_source
    assert "doc.docx" in by_source
    assert by_source["note.txt"].content == "Nội dung file text."
    assert "test parser" in by_source["doc.docx"].content
    assert reader.skipped == []


def test_reader_skips_empty_files_all_formats(
    tmp_path: Path, scanned_pdf: Path, empty_docx: Path, monkeypatch, caplog
):
    """Mọi định dạng rỗng (txt/md/pdf-scan/docx) → bỏ qua, không crash, có warning."""
    # Tắt OCR để PDF scan trả [] (không cần binary tesseract trong unit test).
    monkeypatch.setattr(parser_service, "settings", SimpleNamespace(ocr_enabled=False))
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "empty.txt").write_text("   \n  ", encoding="utf-8")
    (inbox / "empty.md").write_text("", encoding="utf-8")
    shutil.copy(scanned_pdf, inbox / "scan.pdf")
    shutil.copy(empty_docx, inbox / "empty.docx")

    reader = FolderReader(str(inbox))
    with caplog.at_level(logging.WARNING):
        docs = reader.read_all()

    assert docs == [], "File rỗng không tạo document"
    assert reader.skipped == [], "File rỗng là warning, không phải lỗi skip"
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_reader_reads_image_via_ocr(tmp_path: Path, sample_image: Path, monkeypatch):
    """Ảnh trong folder được OCR và trở thành document."""
    monkeypatch.setattr(ocr_service, "ocr_image", lambda p: "text trong ảnh")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(sample_image, inbox / "pic.png")

    reader = FolderReader(str(inbox))
    docs = reader.read_all()

    by_source = {d.source: d for d in docs}
    assert "pic.png" in by_source
    assert by_source["pic.png"].content == "text trong ảnh"
    assert reader.skipped == []


def test_reader_records_corrupt_in_skipped(tmp_path: Path, corrupt_pdf: Path):
    """PDF corrupt → ghi vào reader.skipped, không crash."""
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(corrupt_pdf, inbox / "corrupt.pdf")

    reader = FolderReader(str(inbox))
    docs = reader.read_all()

    assert docs == []
    assert len(reader.skipped) == 1
    assert reader.skipped[0]["source"] == "corrupt.pdf"


def test_preview_ingestion(tmp_path: Path, sample_docx: Path, monkeypatch):
    """preview_ingestion trả plain text đã parse để xem trước."""
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "note.txt").write_text("Xin chào LLM.", encoding="utf-8")
    shutil.copy(sample_docx, inbox / "doc.docx")

    monkeypatch.setattr(
        ingest_controller, "settings", SimpleNamespace(ingest_folder=str(inbox))
    )

    # Liệt kê tất cả
    listing = ingest_controller.preview_ingestion()
    sources = {f["source"] for f in listing["files"]}
    assert {"note.txt", "doc.docx"} <= sources
    assert listing["skipped"] == []

    # Full text 1 file
    full = ingest_controller.preview_ingestion(source="note.txt")
    assert full["text"] == "Xin chào LLM."
    assert full["chars"] == len("Xin chào LLM.")


def test_list_sources_enumerates_without_reading(tmp_path: Path):
    """list_sources chỉ liệt kê đường dẫn tương đối, không đọc nội dung."""
    inbox = tmp_path / "inbox"
    (inbox / "sub").mkdir(parents=True)
    (inbox / "a.txt").write_text("x", encoding="utf-8")
    (inbox / "sub" / "b.md").write_text("y", encoding="utf-8")
    (inbox / "ignore.zip").write_text("z", encoding="utf-8")  # không hỗ trợ

    sources = FolderReader(str(inbox)).list_sources()
    assert set(sources) == {"a.txt", "sub/b.md"}


def test_read_one_returns_document_with_relative_source(tmp_path: Path):
    """read_one đọc 1 file, source tương đối so với folder gốc."""
    inbox = tmp_path / "inbox"
    (inbox / "sub").mkdir(parents=True)
    target = inbox / "sub" / "note.txt"
    target.write_text("Xin chào streaming.", encoding="utf-8")

    doc = FolderReader(str(inbox)).read_one(target)
    assert doc is not None
    assert doc.source == "sub/note.txt"
    assert doc.content == "Xin chào streaming."
    assert "content_hash" in doc.identity


def test_read_one_none_for_empty_or_unsupported(tmp_path: Path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    empty = inbox / "empty.txt"
    empty.write_text("   ", encoding="utf-8")
    unsupported = inbox / "x.zip"
    unsupported.write_text("data", encoding="utf-8")

    reader = FolderReader(str(inbox))
    assert reader.read_one(empty) is None
    assert reader.read_one(unsupported) is None
