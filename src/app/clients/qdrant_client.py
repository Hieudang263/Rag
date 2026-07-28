"""
Qdrant Client
=============
Quản lý collection và upsert điểm vector lên Qdrant qua REST API.
Dùng urllib để không phụ thuộc thư viện ngoài.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class QdrantPoint:
    id: str  # UUID string
    vector: list[float]  # dense vector
    payload: dict[str, Any] = field(default_factory=dict)
    # sparse vector BM25 (Hybrid Search): {"indices": [...], "values": [...]}
    # None nếu chunk rỗng token → chỉ upsert dense.
    sparse: dict[str, list] | None = None


# Tên vector trong collection (named vectors cho Hybrid Search).
DENSE_VECTOR_NAME = "dense"
SPARSE_VECTOR_NAME = "bm25"


_UPSERT_BATCH_SIZE = 50  # tránh Broken pipe khi 1 file sinh quá nhiều chunk


def make_point_id(source: str, chunk_index: int) -> str:
    """Tạo UUID deterministic từ source + chunk_index để upsert có tính idempotent."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source}:{chunk_index}"))


def make_doc_id(source: str) -> str:
    """Tạo UUID deterministic ở cấp document, ổn định qua các lần re-index."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"doc:{source}"))


class QdrantClient:
    """Client đơn giản để ensure collection và upsert points."""

    def __init__(self) -> None:
        self.base_url = settings.qdrant_url
        self.collection = settings.collection_name
        self.vector_size = settings.vector_size

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode() if body is not None else None
        req = Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        with urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode())

    def ensure_collection(self) -> None:
        """Tạo collection nếu chưa tồn tại; bỏ qua nếu đã có.

        Sau đó đảm bảo có index.
        """
        try:
            resp = self._request("GET", f"/collections/{self.collection}")
        except HTTPError as exc:
            if exc.code == 404:
                self._request(
                    "PUT",
                    f"/collections/{self.collection}",
                    {
                        # Named dense vector + sparse vector BM25 cho Hybrid Search.
                        # modifier=idf → Qdrant tự tính IDF phía server.
                        "vectors": {
                            DENSE_VECTOR_NAME: {
                                "size": self.vector_size,
                                "distance": "Cosine",
                            }
                        },
                        "sparse_vectors": {
                            SPARSE_VECTOR_NAME: {"modifier": "idf"},
                        },
                    },
                )
                # Lấy lại thông tin sau khi tạo thành công
                resp = self._request("GET", f"/collections/{self.collection}")
            else:
                raise
        except URLError as exc:
            raise RuntimeError(f"Qdrant unreachable: {exc.reason}") from exc

        # Kiểm tra và tạo index nếu chưa có (Idempotent)
        collection_info = resp.get("result", {})
        payload_schema = collection_info.get("payload_schema", {})

        fields_to_index = ["source_file", "content_hash", "doc_id"]
        for field_name in fields_to_index:
            if field_name not in payload_schema:
                try:
                    self._request(
                        "PUT",
                        f"/collections/{self.collection}/index",
                        {"field_name": field_name, "field_schema": "keyword"},
                    )
                except Exception as index_exc:
                    raise RuntimeError(
                        f"Qdrant failed to create index {field_name}: {index_exc}"
                    ) from index_exc

    def count_points(self) -> int:
        """Đếm tổng số điểm vector (dùng cho /metrics/basic)."""
        try:
            resp = self._request("GET", f"/collections/{self.collection}")
        except HTTPError as exc:
            if exc.code == 404:
                return 0
            raise RuntimeError(f"Qdrant get collection failed: {exc}") from exc
        except URLError as exc:
            raise RuntimeError(f"Qdrant unreachable: {exc.reason}") from exc
        return resp.get("result", {}).get("points_count", 0) or 0

    def upsert(self, points: list[QdrantPoint]) -> None:
        """Upsert điểm vector vào collection, tự động chia batch nhỏ để tránh lỗi
        Broken pipe khi 1 file sinh ra quá nhiều chunk. Dùng ``wait=true`` để đảm
        bảo Qdrant commit xong trước khi trả về (quan trọng cho incremental)."""
        if not points:
            return
        try:
            for i in range(0, len(points), _UPSERT_BATCH_SIZE):
                batch = points[i : i + _UPSERT_BATCH_SIZE]
                payload = {"points": [self._point_to_dict(p) for p in batch]}
                self._request(
                    "PUT",
                    f"/collections/{self.collection}/points?wait=true",
                    payload,
                )
        except (HTTPError, URLError) as exc:
            raise RuntimeError(f"Qdrant upsert failed: {exc}") from exc

    @staticmethod
    def _point_to_dict(p: QdrantPoint) -> dict:
        """Chuyển QdrantPoint sang định dạng named-vector của Qdrant.
        Luôn có dense; kèm sparse BM25 nếu chunk có token."""
        vector: dict[str, Any] = {DENSE_VECTOR_NAME: p.vector}
        if p.sparse:
            vector[SPARSE_VECTOR_NAME] = p.sparse
        return {"id": p.id, "vector": vector, "payload": p.payload}

    def find_by_source(self, source_file: str) -> dict | None:
        """
        Trả về payload của 1 điểm đại diện cho ``source_file`` (dùng để so sánh
        ``content_hash``/``version`` hiện có), hoặc ``None`` nếu file chưa từng
        được index (hoặc collection chưa tồn tại).
        """
        body = {
            "filter": {
                "must": [{"key": "source_file", "match": {"value": source_file}}]
            },
            "limit": 1,
            "with_payload": True,
            "with_vector": False,
        }
        try:
            resp = self._request(
                "POST", f"/collections/{self.collection}/points/scroll", body
            )
        except HTTPError as exc:
            if exc.code == 404:
                return None
            raise RuntimeError(f"Qdrant scroll failed: {exc}") from exc
        except URLError as exc:
            raise RuntimeError(f"Qdrant unreachable: {exc.reason}") from exc

        points = resp.get("result", {}).get("points", [])
        return points[0]["payload"] if points else None

    def count_by_source(self, source_file: str) -> int:
        """Đếm số điểm vector hiện có của ``source_file`` (dùng để ước tính
        ``vectors_to_delete`` khi file bị thay đổi nội dung)."""
        body = {
            "filter": {
                "must": [{"key": "source_file", "match": {"value": source_file}}]
            },
            "exact": True,
        }
        try:
            resp = self._request(
                "POST", f"/collections/{self.collection}/points/count", body
            )
        except HTTPError as exc:
            if exc.code == 404:
                return 0
            raise RuntimeError(f"Qdrant count failed: {exc}") from exc
        except URLError as exc:
            raise RuntimeError(f"Qdrant unreachable: {exc.reason}") from exc

        return resp.get("result", {}).get("count", 0)

    def delete_by_source(self, source_file: str) -> None:
        """Xoá toàn bộ điểm vector của ``source_file`` (dùng trước khi re-index
        một file đã thay đổi nội dung, tránh vector cũ mồ côi). Dùng ``wait=true``
        để đảm bảo Qdrant xoá xong trước khi upsert bản mới."""
        body = {
            "filter": {
                "must": [{"key": "source_file", "match": {"value": source_file}}]
            }
        }
        try:
            self._request(
                "POST",
                f"/collections/{self.collection}/points/delete?wait=true",
                body,
            )
        except HTTPError as exc:
            if exc.code == 404:
                return
            raise RuntimeError(f"Qdrant delete failed: {exc}") from exc
        except URLError as exc:
            raise RuntimeError(f"Qdrant unreachable: {exc.reason}") from exc

    def delete_by_doc_id(self, doc_id: str) -> None:
        """Xoá toàn bộ điểm vector có doc_id hoặc point_id tương ứng."""
        body = {"filter": {"must": [{"key": "doc_id", "match": {"value": doc_id}}]}}
        try:
            self._request(
                "POST",
                f"/collections/{self.collection}/points/delete?wait=true",
                body,
            )
            # Cũng thử xóa theo Point ID trực tiếp (nếu doc_id chính là point_id UUIDv5)
            self._request(
                "POST",
                f"/collections/{self.collection}/points/delete?wait=true",
                {"points": [doc_id]},
            )
        except HTTPError as exc:
            if exc.code == 404:
                return
            logger.debug("Qdrant delete_by_doc_id ignore HTTP error: %s", exc)
        except URLError as exc:
            raise RuntimeError(f"Qdrant unreachable: {exc.reason}") from exc

    def get_all_sources(self, prefix: str = "") -> set[str]:
        """Lấy tất cả các unique source_file hiện có trong Qdrant collection."""
        sources = set()
        next_offset = None
        while True:
            body: dict[str, Any] = {
                "limit": 100,
                "with_payload": ["source_file"],
                "with_vector": False,
            }
            if next_offset:
                body["offset"] = next_offset
            try:
                resp = self._request(
                    "POST", f"/collections/{self.collection}/points/scroll", body
                )
            except Exception:
                break
            result = resp.get("result", {})
            points = result.get("points", [])
            for p in points:
                src = p.get("payload", {}).get("source_file")
                if src and (not prefix or src.startswith(prefix)):
                    sources.add(src)
            next_offset = result.get("next_page_offset")
            if not next_offset or not points:
                break
        return sources

    def _query(self, body: dict) -> list[dict]:
        """Gọi Query API (/points/query) và chuẩn hoá về list điểm.
        Trả về ``[]`` nếu collection chưa tồn tại."""
        try:
            resp = self._request(
                "POST", f"/collections/{self.collection}/points/query", body
            )
        except HTTPError as exc:
            if exc.code == 404:
                return []
            raise RuntimeError(f"Qdrant query failed: {exc}") from exc
        except URLError as exc:
            raise RuntimeError(f"Qdrant unreachable: {exc.reason}") from exc

        return resp.get("result", {}).get("points", [])

    def search_dense(self, vector: list[float], top_k: int) -> list[dict]:
        """Tìm top-k theo dense vector (cosine). Mỗi điểm: id/score/payload."""
        return self._query(
            {
                "query": vector,
                "using": DENSE_VECTOR_NAME,
                "limit": top_k,
                "with_payload": True,
            }
        )

    def search_sparse(self, sparse: dict[str, list], top_k: int) -> list[dict]:
        """Tìm top-k theo sparse vector BM25 (IDF áp dụng phía server).
        ``sparse`` = {"indices": [...], "values": [...]}."""
        if not sparse or not sparse.get("indices"):
            return []
        return self._query(
            {
                "query": sparse,
                "using": SPARSE_VECTOR_NAME,
                "limit": top_k,
                "with_payload": True,
            }
        )

    # Alias giữ tương thích ngược cho các caller cũ (dense-only).
    def search(self, vector: list[float], top_k: int) -> list[dict]:
        """Tìm kiếm dense top-k (tương thích ngược). Xem ``search_dense``."""
        return self.search_dense(vector, top_k)
