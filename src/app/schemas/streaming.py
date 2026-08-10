"""
Streaming Event Schemas
=======================
Schema cho event per-file chảy qua Kafka topic `document-file-events`.

Khác với event cũ `FolderIngestionRequested` (1 event = "nạp cả folder"), mỗi
``FileIngestEvent`` mang ĐÚNG 1 file → consumer xử lý độc lập từng file, RAM bounded.
Xem docs/streaming_pipeline_plan.md §7.1.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class ChangeType(str, Enum):
    """Loại thay đổi của file trên nguồn (Drive/inbox)."""

    CREATED = "created"
    MODIFIED = "modified"
    REMOVED = "removed"


class FileIngestEvent(BaseModel):
    """
    1 event = 1 file. Key Kafka = ``doc_id`` để cùng 1 file luôn về cùng partition
    (giữ thứ tự created→modified→removed cho từng file).

    Đường dữ liệu:
      - ``source_path`` (mặc định): file đã nằm sẵn trên đĩa local (rclone sync /
        upload) → worker đọc trực tiếp.
      - ``raw_content`` (Claim Check, payload nhỏ): nội dung nhúng thẳng trong event.
      - ``payload_ref`` (Claim Check, payload lớn): trỏ tới file tạm trên đĩa; worker
        đọc rồi tự xóa.
    """

    event_type: str = "FileIngestRequested"
    doc_id: str
    # source_file dùng làm khóa trong Qdrant (find/delete_by_source). Với file trên
    # đĩa, đây là đường dẫn TƯƠNG ĐỐI so với INGEST_FOLDER (vd "gdrive/a/b.pdf").
    source_path: str
    change_type: ChangeType = ChangeType.CREATED
    content_hash: str | None = None
    enqueued_at: str = Field(
        default_factory=lambda: datetime.now().astimezone().isoformat()
    )

    # Gắn 1 job_id khi phát sinh từ POST /ingest/run (để cộng dồn counter job).
    # None với event streaming rời (Drive/watcher) — không thuộc job batch nào.
    job_id: str | None = None

    # Nguồn phát sinh event: "gdrive" | "s3" | None (local watcher/upload/manual).
    # Dùng để dispatch tường minh trong IngestWorker (fetch method, in-flight guard)
    # thay vì suy luận qua tiền tố source_path (vd "gdrive/") — tránh hardcode khi
    # thêm nguồn mới.
    connector: str | None = None

    # Ephemeral streaming: nếu có, worker KHÔNG đọc file local mà tải-tạm từ remote này
    # (vd "gdrive:sub/a.pdf") bằng ``rclone copyto`` rồi xóa. ``source_path`` vẫn là
    # khóa logic tương đối trong Qdrant (vd "gdrive/sub/a.pdf") — giữ delete_by_source.
    remote_ref: str | None = None

    # Claim Check (implement sau; ưu tiên đường source_path trước).
    raw_content: str | None = None
    payload_ref: str | None = None

    def to_kafka_value(self) -> dict:
        """Serialize sang dict JSON để đẩy vào Kafka."""
        return self.model_dump(mode="json")

    @classmethod
    def from_kafka_value(cls, value: dict) -> FileIngestEvent:
        """Parse từ dict JSON đã decode. Raise ValidationError nếu thiếu field."""
        return cls.model_validate(value)
