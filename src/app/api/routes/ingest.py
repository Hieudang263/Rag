"""
Ingest Router – các endpoint liên quan đến nạp và xử lý tài liệu.

Kiến trúc Kafka-native (đã bỏ Celery): mọi ingestion đi qua topic
``document-file-events`` — 1 event = 1 file — được ``IngestWorker`` tiêu thụ.
POST /ingest/run enumerate folder rồi phát per-file event (RAM bounded).
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Header, HTTPException, Query, UploadFile, status

from app.clients.kafka_client import kafka_producer

logger = logging.getLogger(__name__)
from app.controllers.ingest_controller import (
    chunk_text,
    preview_ingestion,
    run_ingest_preview,
)
from app.core.config import settings
from app.schemas.chunking import ChunkRequest, ChunkResponse
from app.schemas.streaming import FileIngestEvent
from app.services.ingestion_dispatch import (
    FolderBusyError,
    KafkaEmitError,
    start_batch_ingestion,
)
from app.services.reader_service import FolderReader

router = APIRouter(prefix="/ingest", tags=["ingestion"])


async def _run_batch(sources: list[str]) -> dict:
    """Gọi dispatch dùng chung, map lỗi domain → HTTP status."""
    try:
        return await start_batch_ingestion(sources)
    except FolderBusyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except KafkaEmitError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Không thể phát event vào Kafka: {exc}",
        ) from exc


@router.post(
    "/chunk",
    response_model=ChunkResponse,
    status_code=status.HTTP_200_OK,
    summary="Chia nhỏ văn bản (Chunking)",
    description=(
        "Nhận một đoạn văn bản và trả về danh sách các chunk đã được chia nhỏ. "
        "Tham số `chunk_size` và `chunk_overlap` có thể ghi đè giá trị mặc định "
        "từ biến môi trường `CHUNK_SIZE` / `CHUNK_OVERLAP`."
    ),
)
def chunk_document(body: ChunkRequest) -> ChunkResponse:
    """**POST /ingest/chunk** – xem OpenAPI docs cho chi tiết tham số."""
    return chunk_text(body)


@router.post(
    "/run",
    status_code=status.HTTP_200_OK,
    summary="Chạy ingestion streaming per-file từ folder mount",
    description=(
        "Enumerate toàn bộ file trong `INGEST_FOLDER` rồi phát 1 event/1 file vào "
        "Kafka topic `document-file-events`. `IngestWorker` tiêu thụ per-file "
        "(chunk → embed → upsert Qdrant), RAM bounded. Với `dry_run=true`: chạy đồng "
        "bộ ước tính, KHÔNG ghi Qdrant."
    ),
)
async def ingest_run(
    folder: str | None = Query(
        default=None,
        description="Thư mục cần quét và nạp liệu. Mặc định là toàn bộ thư mục data/ (bao gồm inbox, gdrive, s3, email, telegram).",
    ),
    dry_run: bool = Query(
        default=False,
        description="Nếu true, trả về ước tính xem trước mà không ghi vào Qdrant.",
    ),
) -> dict:
    target_folder = folder or settings.data_dir
    if dry_run:
        return await asyncio.to_thread(run_ingest_preview, target_folder, True)

    sources = FolderReader(target_folder).list_sources()
    return await _run_batch(sources)


@router.post(
    "/event",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Đẩy trực tiếp 1 per-file event vào Kafka (S3 / Webhook / External Hook)",
    description=(
        "Nhận payload `FileIngestEvent` (doc_id, source_path, change_type...) và phát "
        "vào topic `document-file-events`."
    ),
)
async def ingest_event(event: dict) -> dict:
    """**POST /ingest/event** – phát 1 per-file event tùy biến (S3/Webhook/hook)."""
    try:
        file_event = FileIngestEvent.from_kafka_value(event)
    except Exception as exc:  # noqa: BLE001 - validation
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Payload không phải FileIngestEvent hợp lệ: {exc}",
        ) from exc

    try:
        await kafka_producer.send_event(
            topic=settings.kafka_topic_file_events,
            value=file_event.to_kafka_value(),
            key=file_event.doc_id,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Không thể phát event vào Kafka: {exc}",
        ) from exc

    return {
        "doc_id": file_event.doc_id,
        "status": "accepted",
        "topic": settings.kafka_topic_file_events,
    }


@router.get(
    "/preview",
    status_code=status.HTTP_200_OK,
    summary="Xem plain text sau khi parse",
    description=(
        "Xem trước nội dung plain text đã trích từ các file trong `INGEST_FOLDER` — "
        "chính là text sẽ nạp vào chunk → embed → LLM. Không có `source` → liệt kê mọi "
        "file kèm đoạn preview; có `source` → trả toàn bộ text của file đó."
    ),
)
def ingest_preview(
    source: str | None = Query(
        default=None,
        description="Đường dẫn tương đối của file cần xem full text (tuỳ chọn).",
    ),
    max_chars: int = Query(
        default=500, gt=0, description="Độ dài đoạn preview khi liệt kê."
    ),
) -> dict:
    try:
        return preview_ingestion(source=source, max_chars=max_chars)
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"Không tìm thấy/đọc được file '{source}' trong INGEST_FOLDER. "
                "Gọi /ingest/preview không kèm source để xem danh sách file hợp lệ."
            ),
        ) from None


@router.post(
    "/gdrive",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Đồng bộ Google Drive (rclone) rồi phát per-file event ingestion",
    description=(
        "Chạy rclone sync (download + reconcile vector mồ côi) đồng bộ, sau đó "
        "enumerate thư mục `gdrive/` và phát per-file event vào Kafka."
    ),
)
async def ingest_gdrive(
    folder_id: str | None = Query(
        default=None,
        description="ID thư mục Google Drive (mặc định: GDRIVE_FOLDER_ID trong env).",
    ),
) -> dict:
    from app.services.gdrive_service import GoogleDriveSyncService

    target_folder_id = folder_id or settings.gdrive_folder_id
    if not target_folder_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Thiếu ID thư mục Google Drive. Truyền folder_id hoặc cấu hình "
                "GDRIVE_FOLDER_ID trong .env."
            ),
        )

    # rclone sync là blocking (subprocess) → chạy trong threadpool.
    sync_service = GoogleDriveSyncService()
    sync_res = await asyncio.to_thread(
        sync_service.sync_folder, folder_id=target_folder_id
    )
    if sync_res.get("status") == "error":
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"rclone sync thất bại: {sync_res.get('message')}",
        )

    # Chỉ phát event cho các file thuộc namespace gdrive/.
    all_sources = FolderReader(settings.ingest_folder).list_sources()
    sources = [s for s in all_sources if s.startswith("gdrive/")]
    result = await _run_batch(sources)
    result["sync"] = sync_res
    return result


@router.post(
    "/upload",
    status_code=status.HTTP_200_OK,
    summary="Tải lên tài liệu mới và kích hoạt nạp (hoặc dry-run)",
    description=(
        "Tải lên 1 hoặc nhiều tài liệu (PDF, DOCX, CSV, TXT, ảnh OCR,...) "
        "vào thư mục `data/inbox/`. Có thể kích hoạt chạy nạp ngay lập tức "
        "(auto_run=true) hoặc kiểm tra thử với `dry_run=true`."
    ),
)
async def ingest_upload(
    files: Annotated[list[UploadFile], File(...)],
    auto_run: bool = Query(
        default=True,
        description="Tự động kích hoạt nạp tài liệu sau khi tải lên thành công.",
    ),
    dry_run: bool = Query(
        default=False,
        description=("Nếu true, chỉ xào ước tính chunk/vector mà không ghi Qdrant."),
    ),
) -> dict:
    """Tải lên file vào `settings.ingest_folder / manual` rồi tuỳ chọn nạp/dry_run."""
    if dry_run:
        tmp_dir = Path(settings.ingest_folder) / ".dryrun_tmp" / str(uuid.uuid4())
        tmp_dir.mkdir(parents=True, exist_ok=True)
        saved_files = []
        try:
            for f in files:
                if not f.filename:
                    continue
                safe_name = Path(f.filename).name
                if not safe_name:
                    continue
                dest_path = tmp_dir / safe_name
                content = await f.read()
                dest_path.write_bytes(content)
                saved_files.append(f"manual/{safe_name}")

            if not saved_files:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Không có file hợp lệ nào được tải lên cho dry run.",
                )

            preview_result = await asyncio.to_thread(
                run_ingest_preview, tmp_dir, True
            )
            return {
                "message": f"Đã chạy kiểm tra thử cho {len(saved_files)} file thành công.",
                "uploaded_files": saved_files,
                "dry_run_preview": preview_result,
            }
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    inbox_dir = Path(settings.ingest_folder) / "manual"
    inbox_dir.mkdir(parents=True, exist_ok=True)

    saved_files = []
    for f in files:
        if not f.filename:
            continue
        # Chỉ giữ phần tên file: tên do client cung cấp có thể chứa "../" để ghi
        # đè file ngoài thư mục inbox.
        safe_name = Path(f.filename).name
        if not safe_name:
            continue
        dest_path = inbox_dir / safe_name
        content = await f.read()
        dest_path.write_bytes(content)
        saved_files.append(f"manual/{safe_name}")

    if not saved_files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không có file hợp lệ nào được tải lên.",
        )

    response_data = {
        "message": f"Đã tải lên {len(saved_files)} file thành công.",
        "uploaded_files": saved_files,
    }

    if auto_run:
        job_data = await _run_batch(saved_files)
        response_data["job"] = job_data

    return response_data


@router.post(
    "/gdrive/reset-state",
    status_code=status.HTTP_200_OK,
    summary="Xóa Redis tracking state của GDrive (gdrive:seen & gdrive:in_flight)",
    description=(
        "Xóa sạch hash state gdrive:seen và cờ in_flight trong Redis để ép "
        "GDriveChangeDetector quét và nạp lại toàn bộ file trên Google Drive."
    ),
)
def reset_gdrive_state() -> dict:
    from app.services.gdrive_change_detector import GDriveChangeDetector

    detector = GDriveChangeDetector()
    deleted = detector.reset_seen_state()
    return {
        "status": "success",
        "message": f"Đã xóa {deleted} keys Redis tracking GDrive",
    }


@router.get(
    "/files",
    status_code=status.HTTP_200_OK,
    summary="Danh sách các file trong thư mục inbox (bao gồm file tạm OpenWebUI & file tải lên manual)",
    description=(
        "Quét toàn bộ thư mục INGEST_FOLDER và trả về thông tin danh sách các file, "
        "kích thước, thời gian sửa đổi cùng tên nguồn (source path)."
    ),
)
def list_inbox_files(
    folder: str | None = Query(
        default=None,
        description="Lọc file thuộc thư mục con cụ thể (vd: openwebui, manual, gdrive, s3, email, telegram)",
    ),
) -> dict:
    archive_roots = [
        ("", Path(settings.ingest_folder).resolve()),
        ("gdrive", Path(settings.gdrive_archive_dir).resolve()),
        ("telegram", Path(settings.telegram_archive_dir).resolve()),
        ("email", Path(settings.email_archive_dir).resolve()),
        ("s3", Path(settings.s3_archive_dir).resolve()),
    ]

    files_info = []
    for prefix, root_path in archive_roots:
        if not root_path.exists():
            continue
        for p in sorted(root_path.rglob("*")):
            if not p.is_file() or p.name == ".gitkeep" or p.name.startswith("."):
                continue
            try:
                rel_sub = str(p.relative_to(root_path))
            except ValueError:
                continue
            rel_path = f"{prefix}/{rel_sub}" if prefix else rel_sub
            if folder and not rel_path.startswith(f"{folder}/"):
                continue

            stat = p.stat()
            display_name = p.name
            if rel_path.startswith("openwebui/") and "_" in display_name:
                parts = display_name.split("_", 1)
                if len(parts[0]) in (32, 36):
                    display_name = parts[1]

            if prefix:
                parent_folder = f"{prefix}/{p.parent.relative_to(root_path)}" if p.parent != root_path else prefix
            else:
                parent_folder = str(p.parent.relative_to(root_path)) if p.parent != root_path else "root"

            files_info.append(
                {
                    "source": rel_path,
                    "filename": p.name,
                    "display_name": display_name,
                    "folder": parent_folder,
                    "size_bytes": stat.st_size,
                    "modified_at": stat.st_mtime,
                }
            )
    return {"total": len(files_info), "files": files_info}


@router.post(
    "/verify-admin",
    status_code=status.HTTP_200_OK,
    summary="Xác thực mật khẩu admin",
    description="Kiểm tra mật khẩu admin có hợp lệ trước khi thực hiện hành động nhạy cảm (như mở link Cloud hoặc xóa file).",
)
def verify_admin_password(
    password: str | None = Query(default=None, description="Mật khẩu admin qua query"),
    x_admin_password: str | None = Header(
        default=None,
        alias="X-Admin-Password",
        description="Mật khẩu admin qua Header",
    ),
    authorization: str | None = Header(default=None),
) -> dict:
    provided_password = password or x_admin_password
    if not provided_password and authorization and authorization.startswith("Bearer "):
        provided_password = authorization[len("Bearer "):].strip()

    if provided_password != settings.admin_password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Mật khẩu xác nhận không hợp lệ hoặc chưa được cung cấp.",
        )
    return {"status": "ok", "message": "Mật khẩu hợp lệ."}


@router.delete(
    "/files",
    status_code=status.HTTP_200_OK,
    summary="Xóa file tải lên khỏi disk và xóa vector tương ứng khỏi Qdrant",
    description=(
        "Xóa 1 file hoặc toàn bộ file trong thư mục con thuộc mọi nguồn "
        "(inbox, openwebui, manual, gdrive, s3, email, telegram) khỏi disk "
        "và gọi QdrantClient().delete_by_source để đồng bộ xóa toàn bộ vector trên Qdrant."
    ),
)
def delete_inbox_file(
    source: str | None = Query(
        default=None,
        description="Đường dẫn tương đối của file cần xóa (vd: openwebui/abc.pdf hoặc email/uid/doc.pdf)",
    ),
    folder: str | None = Query(
        default=None,
        description="Xóa toàn bộ file thuộc nguồn/thư mục (vd: openwebui, manual, gdrive, email, s3, telegram)",
    ),
    password: str | None = Query(
        default=None,
        description="Mật khẩu admin xác nhận xóa file (hoặc qua header X-Admin-Password)",
    ),
    x_admin_password: str | None = Header(
        default=None,
        alias="X-Admin-Password",
        description="Mật khẩu admin xác nhận xóa file qua Header",
    ),
    authorization: str | None = Header(
        default=None,
        description="Bearer token (mật khẩu admin)",
    ),
) -> dict:
    from app.clients.qdrant_client import QdrantClient

    provided_password = password or x_admin_password
    if not provided_password and authorization and authorization.startswith("Bearer "):
        provided_password = authorization[len("Bearer "):].strip()

    if provided_password != settings.admin_password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Mật khẩu xác nhận xóa không hợp lệ hoặc chưa được cung cấp.",
        )

    inbox_root = Path(settings.ingest_folder).resolve()
    qdrant = QdrantClient()
    deleted_files = []

    def _resolve_source(src: str) -> tuple[Path, Path]:
        for prefix in ("gdrive/", "telegram/", "email/", "s3/"):
            if src.startswith(prefix):
                key = prefix.rstrip("/")
                root = Path(getattr(settings, f"{key}_archive_dir")).resolve()
                return root, (root / src[len(prefix):]).resolve()
        return inbox_root, (inbox_root / src).resolve()

    if source:
        root_path, target_path = _resolve_source(source)
        if root_path not in target_path.parents and target_path != root_path:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Đường dẫn file không hợp lệ (path traversal error).",
            )
        if target_path.exists() and target_path.is_file():
            target_path.unlink()

        # Xóa thêm bản sao ở vị trí thứ 2 (nếu có ở cả data/inbox lẫn data/gdrive)
        if source.startswith("gdrive/"):
            inbox_alt = (inbox_root / source).resolve()
            if inbox_root in inbox_alt.parents and inbox_alt.exists() and inbox_alt.is_file():
                inbox_alt.unlink()

        try:
            qdrant.delete_by_source(source)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lỗi khi xóa vector Qdrant cho source '%s': %s", source, exc)
        deleted_files.append(source)

    elif folder:
        archive_map = {
            "gdrive": Path(settings.gdrive_archive_dir).resolve(),
            "telegram": Path(settings.telegram_archive_dir).resolve(),
            "email": Path(settings.email_archive_dir).resolve(),
            "s3": Path(settings.s3_archive_dir).resolve(),
        }
        if folder in archive_map:
            root_path = archive_map[folder]
            folder_path = root_path
            prefix_name = folder
        else:
            root_path = inbox_root
            folder_path = (inbox_root / folder).resolve()
            prefix_name = ""

        if root_path not in folder_path.parents and folder_path != root_path:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Thư mục không hợp lệ.",
            )
        if folder_path.exists() and folder_path.is_dir():
            for p in sorted(folder_path.rglob("*")):
                if p.is_file():
                    rel_sub = str(p.relative_to(root_path))
                    rel_source = f"{prefix_name}/{rel_sub}" if prefix_name else rel_sub
                    p.unlink()
                    try:
                        qdrant.delete_by_source(rel_source)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "Lỗi khi xóa vector Qdrant cho source '%s': %s",
                            rel_source,
                            exc,
                        )
                    deleted_files.append(rel_source)

        # Với Google Drive, nếu xóa toàn bộ folder='gdrive' thì dọn sạch cả vị trí thứ 2 (data/gdrive archive)
        if folder == "gdrive":
            gdrive_archive_root = Path(settings.gdrive_archive_dir).resolve()
            if gdrive_archive_root.exists() and gdrive_archive_root.is_dir():
                for p in sorted(gdrive_archive_root.rglob("*")):
                    if p.is_file():
                        p.unlink()

    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần truyền tham số query 'source' hoặc 'folder'.",
        )

    return {
        "status": "success",
        "deleted_count": len(deleted_files),
        "deleted_files": deleted_files,
    }
