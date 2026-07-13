"""
Qdrant Client
=============
Quản lý collection và upsert điểm vector lên Qdrant qua REST API.
Dùng urllib để không phụ thuộc thư viện ngoài.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.core.config import settings


@dataclass
class QdrantPoint:
    id: str  # UUID string
    vector: list[float]
    payload: dict[str, Any] = field(default_factory=dict)


def make_point_id(source: str, chunk_index: int) -> str:
    """Tạo UUID deterministic từ source + chunk_index để upsert có tính idempotent."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source}:{chunk_index}"))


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
        """Tạo collection nếu chưa tồn tại; bỏ qua nếu đã có."""
        try:
            self._request("GET", f"/collections/{self.collection}")
        except HTTPError as exc:
            if exc.code == 404:
                self._request(
                    "PUT",
                    f"/collections/{self.collection}",
                    {
                        "vectors": {
                            "size": self.vector_size,
                            "distance": "Cosine",
                        }
                    },
                )
            else:
                raise
        except URLError as exc:
            raise RuntimeError(f"Qdrant unreachable: {exc.reason}") from exc

    def upsert(self, points: list[QdrantPoint]) -> None:
        """Upsert một batch điểm vector vào collection."""
        if not points:
            return
        payload = {
            "points": [
                {"id": p.id, "vector": p.vector, "payload": p.payload} for p in points
            ]
        }
        try:
            self._request(
                "PUT", f"/collections/{self.collection}/points?wait=true", payload
            )
        except (HTTPError, URLError) as exc:
            raise RuntimeError(f"Qdrant upsert failed: {exc}") from exc

    def search_by_source(self, source: str) -> dict | None:
        """Lấy 1 point thuộc source để kiểm tra hash."""
        payload = {
            "filter": {"must": [{"key": "source", "match": {"value": source}}]},
            "limit": 1,
            "with_payload": True,
            "with_vector": False,
        }
        try:
            res = self._request(
                "POST", f"/collections/{self.collection}/points/scroll", payload
            )
            points = res.get("result", {}).get("points", [])
            if points:
                return points[0].get("payload")
            return None
        except (HTTPError, URLError) as exc:
            raise RuntimeError(f"Qdrant search_by_source failed: {exc}") from exc

    def delete_by_source(self, source: str) -> None:
        """Xóa toàn bộ points thuộc một source."""
        payload = {"filter": {"must": [{"key": "source", "match": {"value": source}}]}}
        try:
            self._request(
                "POST",
                f"/collections/{self.collection}/points/delete?wait=true",
                payload,
            )
        except (HTTPError, URLError) as exc:
            raise RuntimeError(f"Qdrant delete_by_source failed: {exc}") from exc
