import hashlib
from datetime import datetime

from app.services.identity_service import compute_file_identity


def test_same_content_different_filenames_same_hash(tmp_path):
    """Hai file khác tên nhưng cùng nội dung phải cho cùng content_hash."""
    content = b"Noi dung giong het nhau giua hai file khac ten.\n" * 100

    file_a = tmp_path / "a.txt"
    file_b = tmp_path / "b_ten_khac.txt"
    file_a.write_bytes(content)
    file_b.write_bytes(content)

    identity_a = compute_file_identity(file_a)
    identity_b = compute_file_identity(file_b)

    assert identity_a["content_hash"] == identity_b["content_hash"]
    assert identity_a["original_filename"] == "a.txt"
    assert identity_b["original_filename"] == "b_ten_khac.txt"


def test_modified_content_changes_hash(tmp_path):
    """File bị sửa nội dung phải cho content_hash khác với bản gốc."""
    file_path = tmp_path / "doc.txt"
    file_path.write_bytes(b"Noi dung ban dau.")
    identity_before = compute_file_identity(file_path)

    file_path.write_bytes(b"Noi dung da bi sua doi.")
    identity_after = compute_file_identity(file_path)

    assert identity_before["content_hash"] != identity_after["content_hash"]


def test_metadata_fields_present_and_valid(tmp_path):
    """Kết quả phải có đủ file_size_bytes đúng và last_modified parse được ISO8601."""
    content = b"hello world"
    file_path = tmp_path / "sample.txt"
    file_path.write_bytes(content)

    identity = compute_file_identity(file_path)

    assert identity["file_size_bytes"] == len(content)
    datetime.fromisoformat(identity["last_modified"])  # không raise là đạt


def test_chunked_hash_matches_direct_hashlib(tmp_path):
    """Đọc theo chunk 8KB phải cho hash giống hệt tính trực tiếp trên
    toàn bộ nội dung.
    """
    content = b"x" * (8192 * 3 + 123)  # vượt qua nhiều lần đọc chunk lẻ
    file_path = tmp_path / "large.bin"
    file_path.write_bytes(content)

    identity = compute_file_identity(file_path)
    expected_hash = hashlib.sha256(content).hexdigest()

    assert identity["content_hash"] == expected_hash
