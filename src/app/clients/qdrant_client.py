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
from app.services.corpus_version import bump_corpus_version

logger = logging.getLogger(__name__)


class QdrantConnectionError(RuntimeError):
    """Không tới được Qdrant (refused/timeout/DNS) hoặc Qdrant đang quá tải/
    khởi động lại (502/503/504) — coi là "Qdrant sập", đáng retry dài hạn (xem
    ``app.services.dlq_replay``)."""


class QdrantRequestError(RuntimeError):
    """Qdrant từ chối request (4xx khác 404: payload/schema sai) — KHÔNG phải
    do sập, retry vô ích, cần sửa dữ liệu/code."""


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

    def __init__(self, collection: str | None = None) -> None:
        self.base_url = settings.qdrant_url
        # ``collection`` cho phép trỏ sang collection phụ (vd semantic cache);
        # mặc định là collection tài liệu chính.
        self.collection = collection or settings.collection_name
        self.vector_size = settings.vector_size

    def _bump_corpus_version_if_primary(self) -> None:
        """Bump corpus_version CHỈ khi thao tác trên collection tài liệu chính.

        Collection phụ (semantic cache) ghi vào liên tục; nếu cũng bump thì mỗi
        lần lưu 1 câu trả lời sẽ tự làm mất hiệu lực toàn bộ cache vừa lưu.
        """
        if self.collection == settings.collection_name:
            bump_corpus_version()

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        """Điểm nghẽn chung của MỌI lệnh gọi Qdrant — phân loại lỗi Ở ĐÂY (thay
        vì mỗi method con tự bắt lại) để mọi caller (upsert, find_by_source,
        delete_by_source, _query...) đều có nhãn lỗi đúng, phục vụ
        ``ingest_worker._classify_dlq_reason`` / ``app.services.dlq_replay``."""
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode() if body is not None else None
        req = Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        try:
            with urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode())
        except HTTPError as exc:
            # 404 GIỮ NGUYÊN kiểu gốc — nhiều caller dựa vào exc.code == 404 để
            # trả None/0 hoặc để ensure_collection tạo collection. Đổi kiểu ở
            # đây sẽ phá các nhánh đó.
            if exc.code == 404:
                raise
            if exc.code in (502, 503, 504):
                raise QdrantConnectionError(
                    f"Qdrant unavailable ({exc.code}): {exc}"
                ) from exc
            raise QdrantRequestError(f"Qdrant rejected ({exc.code}): {exc}") from exc
        except URLError as exc:
            raise QdrantConnectionError(f"Qdrant unreachable: {exc.reason}") from exc
        except TimeoutError as exc:
            # urlopen(timeout=…) có thể ném socket.timeout TRẦN khi timeout lúc
            # ĐỌC (không bọc trong URLError như lúc connect).
            raise QdrantConnectionError(f"Qdrant timeout: {exc}") from exc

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
                # KHÔNG THỂ CHẠY TỚI trong điều kiện bình thường — _request đã
                # phân loại 502/503/504 → QdrantConnectionError, còn lại →
                # QdrantRequestError; chỉ 404 mới propagate dưới dạng HTTPError.
                # Giữ lại làm lưới an toàn phòng khi bất biến đó thay đổi.
                raise

        # Kiểm tra và tạo index nếu chưa có (Idempotent)
        collection_info = resp.get("result", {})
        payload_schema = collection_info.get("payload_schema", {})

        fields_to_index = ["source_file", "content_hash", "doc_id", "source_aliases"]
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

    def ensure_dense_collection(self) -> None:
        """Tạo collection CHỈ có dense vector (không sparse BM25, không payload
        index), idempotent. Dùng cho collection phụ như semantic cache — nơi chỉ
        cần tìm theo độ tương đồng cosine, không cần hybrid search."""
        try:
            self._request("GET", f"/collections/{self.collection}")
            return
        except HTTPError as exc:
            if exc.code != 404:  # xem ghi chú "lưới an toàn" ở ensure_collection
                raise

        self._request(
            "PUT",
            f"/collections/{self.collection}",
            {
                "vectors": {
                    DENSE_VECTOR_NAME: {
                        "size": self.vector_size,
                        "distance": "Cosine",
                    }
                }
            },
        )

    def count_points(self) -> int:
        """Đếm tổng số điểm vector (dùng cho /metrics/basic)."""
        try:
            resp = self._request("GET", f"/collections/{self.collection}")
        except HTTPError as exc:
            if exc.code == 404:
                return 0
            raise
        return resp.get("result", {}).get("points_count", 0) or 0

    def upsert(self, points: list[QdrantPoint]) -> None:
        """Upsert điểm vector vào collection, tự động chia batch nhỏ để tránh lỗi
        Broken pipe khi 1 file sinh ra quá nhiều chunk. Dùng ``wait=true`` để đảm
        bảo Qdrant commit xong trước khi trả về (quan trọng cho incremental).
        Lỗi được phân loại (QdrantConnectionError/QdrantRequestError) ngay tại
        ``_request`` — không bọc lại thành RuntimeError chung ở đây nữa."""
        if not points:
            return
        for i in range(0, len(points), _UPSERT_BATCH_SIZE):
            batch = points[i : i + _UPSERT_BATCH_SIZE]
            payload = {"points": [self._point_to_dict(p) for p in batch]}
            self._request(
                "PUT",
                f"/collections/{self.collection}/points?wait=true",
                payload,
            )
        # Nội dung corpus vừa đổi -> vô hiệu hoá Semantic Response Cache.
        self._bump_corpus_version_if_primary()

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
            raise

        points = resp.get("result", {}).get("points", [])
        return points[0]["payload"] if points else None

    def find_by_content_hash(self, content_hash: str) -> dict | None:
        """Trả về payload của 1 điểm đại diện có ``content_hash`` này (bất kỳ
        ``source_file`` nào) — dùng để phát hiện trùng nội dung XUYÊN NGUỒN
        (vd cùng file up qua cả Telegram lẫn Drive). ``content_hash`` đã được
        index (``ensure_collection``) nên filter này rẻ, không phải full scan.
        """
        body = {
            "filter": {
                "must": [{"key": "content_hash", "match": {"value": content_hash}}]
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
            raise

        points = resp.get("result", {}).get("points", [])
        return points[0]["payload"] if points else None

    def add_source_alias(self, content_hash: str, new_source: str) -> None:
        """Gắn ``new_source`` làm thêm 1 chủ sở hữu (alias) của tài liệu đã có
        ``content_hash`` này — dùng khi 1 nguồn khác up file TRÙNG NỘI DUNG với
        tài liệu đã index, để KHÔNG phải lưu thêm 1 bản vector nữa mà vẫn track
        đúng mọi nguồn đang tham chiếu tới nó (phục vụ ``get_all_sources`` theo
        prefix và xóa đúng ngữ nghĩa multi-owner ở ``delete_by_source``)."""
        existing = self.find_by_content_hash(content_hash)
        if existing is None:
            return
        if new_source == existing.get("source_file"):
            return
        aliases = list(existing.get("source_aliases") or [])
        if new_source in aliases:
            return
        aliases.append(new_source)
        self._request(
            "POST",
            f"/collections/{self.collection}/points/payload?wait=true",
            {
                "payload": {"source_aliases": aliases},
                "filter": {
                    "must": [
                        {"key": "content_hash", "match": {"value": content_hash}}
                    ]
                },
            },
        )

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
            raise

        return resp.get("result", {}).get("count", 0)

    def _delete_by_filter(self, filter_body: dict) -> None:
        try:
            self._request(
                "POST",
                f"/collections/{self.collection}/points/delete?wait=true",
                {"filter": filter_body},
            )
        except HTTPError as exc:
            if exc.code == 404:
                return
            raise
        # Nội dung corpus vừa đổi -> vô hiệu hoá Semantic Response Cache.
        self._bump_corpus_version_if_primary()

    def _set_payload_by_filter(self, filter_body: dict, payload: dict) -> None:
        self._request(
            "POST",
            f"/collections/{self.collection}/points/payload?wait=true",
            {"payload": payload, "filter": filter_body},
        )

    def delete_by_source(self, source_file: str) -> None:
        """Xoá 1 nguồn theo đúng ngữ nghĩa MULTI-OWNER (``source_aliases`` —
        xem ``add_source_alias``): 1 tài liệu (cùng content_hash) có thể có
        nhiều nguồn cùng tham chiếu, xoá 1 nguồn không được làm mất nội dung
        nếu nguồn khác vẫn còn dùng nó. 3 trường hợp:

          1. ``source_file`` là PRIMARY, còn alias khác -> PROMOTE alias đầu
             tiên lên làm primary mới, KHÔNG xoá vector (nội dung còn chủ khác).
          2. ``source_file`` là PRIMARY, không alias nào -> xoá vector thật
             (hành vi cũ, dùng khi re-index file đã đổi nội dung hoặc xoá hẳn).
          3. ``source_file`` chỉ là 1 ALIAS (không phải primary) -> gỡ tên
             khỏi danh sách alias của tài liệu đó, KHÔNG đụng vector.
        """
        primary_match = self.find_by_source(source_file)
        if primary_match is not None:
            aliases = list(primary_match.get("source_aliases") or [])
            if aliases:
                new_primary, *remaining = aliases
                self._set_payload_by_filter(
                    {"must": [{"key": "source_file", "match": {"value": source_file}}]},
                    {"source_file": new_primary, "source_aliases": remaining},
                )
                logger.info(
                    "delete_by_source: '%s' còn chủ khác -> promote '%s' làm "
                    "primary mới, giữ nguyên vector.",
                    source_file,
                    new_primary,
                )
                return
            self._delete_by_filter(
                {"must": [{"key": "source_file", "match": {"value": source_file}}]}
            )
            return

        # Không phải primary — kiểm tra có phải alias của tài liệu khác không.
        alias_filter = {
            "must": [{"key": "source_aliases", "match": {"value": source_file}}]
        }
        body = {
            "filter": alias_filter,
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
                return  # không tìm thấy gì để xoá thì coi như xong
            raise
        points = resp.get("result", {}).get("points", [])
        if not points:
            return  # source này chưa từng được index — no-op (idempotent)

        current_aliases = list(points[0]["payload"].get("source_aliases") or [])
        new_aliases = [a for a in current_aliases if a != source_file]
        self._set_payload_by_filter(alias_filter, {"source_aliases": new_aliases})
        logger.info(
            "delete_by_source: '%s' là alias -> gỡ khỏi danh sách, giữ vector.",
            source_file,
        )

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
        # Nội dung corpus có thể vừa đổi -> vô hiệu hoá Semantic Response Cache.
        self._bump_corpus_version_if_primary()

    def get_all_sources(self, prefix: str = "") -> set[str]:
        """Lấy tất cả các unique source_file (kể cả alias) hiện có trong Qdrant
        collection. PHẢI xét cả ``source_aliases`` — không chỉ ``source_file``
        — vì 1 nguồn trùng nội dung với tài liệu đã index được track như alias,
        không có payload ``source_file`` riêng của nó. Bỏ sót phần này sẽ khiến
        self-healing (vd GDrive) tưởng file "thiếu" và phát hiện lại vô hạn dù
        nội dung đã có (dưới alias)."""
        sources = set()
        next_offset = None
        while True:
            body: dict[str, Any] = {
                "limit": 100,
                "with_payload": ["source_file", "source_aliases"],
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
                payload = p.get("payload", {})
                src = payload.get("source_file")
                if src and (not prefix or src.startswith(prefix)):
                    sources.add(src)
                for alias in payload.get("source_aliases") or []:
                    if not prefix or alias.startswith(prefix):
                        sources.add(alias)
            next_offset = result.get("next_page_offset")
            if not next_offset or not points:
                break
        return sources

    def count_unique_documents(self) -> int:
        """Đếm số TÀI LIỆU VẬT LÝ duy nhất đang có trong Qdrant, theo
        ``content_hash`` — KHÁC ``get_all_sources()`` (đếm cả ``source_file``
        lẫn từng ``source_aliases`` như các path riêng biệt, nên 1 tài liệu
        trùng nội dung ingest từ 3 nguồn sẽ bị đếm thành 3). Dùng cho card
        Total Documents trên dashboard, nơi cần con số phản ánh đúng số file
        gốc không trùng nội dung."""
        hashes = set()
        next_offset = None
        while True:
            body: dict[str, Any] = {
                "limit": 100,
                "with_payload": ["content_hash"],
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
                content_hash = p.get("payload", {}).get("content_hash")
                if content_hash:
                    hashes.add(content_hash)
            next_offset = result.get("next_page_offset")
            if not next_offset or not points:
                break
        return len(hashes)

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
            raise

        return resp.get("result", {}).get("points", [])

    def search_dense(
        self,
        vector: list[float],
        top_k: int,
        query_filter: dict | None = None,
    ) -> list[dict]:
        """Tìm top-k theo dense vector (cosine). Mỗi điểm: id/score/payload.

        ``query_filter``: filter Qdrant tuỳ chọn (vd semantic cache lọc theo
        ``corpus_version`` và ``created_at`` để bỏ entry đã cũ/hết hạn).
        """
        body: dict[str, Any] = {
            "query": vector,
            "using": DENSE_VECTOR_NAME,
            "limit": top_k,
            "with_payload": True,
        }
        if query_filter:
            body["filter"] = query_filter
        return self._query(body)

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
