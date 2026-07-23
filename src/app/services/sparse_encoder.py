"""
Sparse BM25 Encoder (thuần Python, không phụ thuộc thư viện ngoài)
==================================================================
Sinh sparse vector kiểu BM25 cho Hybrid Search trên Qdrant.

Ý tưởng:
  - Mỗi token → 1 chỉ số (index) uint32 ổn định bằng hash blake2b.
  - **Document**: value = thành phần TF của BM25 (bão hoà tần suất + chuẩn hoá
    độ dài): ``tf*(k1+1) / (tf + k1*(1 - b + b*|d|/avgdl))``.
  - **Query**: value = 1.0 cho mỗi token (chỉ đánh dấu sự hiện diện).
  - Phần IDF **không** tính ở client — Qdrant tự tính phía server nhờ cấu hình
    sparse vector ``modifier: "idf"``. Tích vô hướng sparse(query)·sparse(doc)
    do Qdrant thực hiện ≈ điểm BM25.

Nhờ vậy encoder không cần thống kê toàn cục (document frequency), vẫn cho ra
điểm BM25 chuẩn khi kết hợp với modifier IDF của Qdrant.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter

from app.core.config import settings

# Tách token theo ký tự chữ/số Unicode (giữ được tiếng Việt có dấu).
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)

# Bỏ token quá ngắn (nhiễu). 1 ký tự thường không mang thông tin truy vấn.
_MIN_TOKEN_LEN = 2

# Giới hạn không gian index trong uint32 dương (Qdrant yêu cầu index là u32).
_INDEX_MASK = 0x7FFFFFFF


def _tokenize(text: str) -> list[str]:
    """NFC-normalize, hạ chữ thường, tách token, bỏ token quá ngắn."""
    if not text:
        return []
    normalized = unicodedata.normalize("NFC", text).lower()
    return [t for t in _TOKEN_RE.findall(normalized) if len(t) >= _MIN_TOKEN_LEN]


def _token_to_index(token: str) -> int:
    """Ánh xạ token → chỉ số uint32 ổn định (deterministic qua các tiến trình)."""
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest()
    return int.from_bytes(digest, "big") & _INDEX_MASK


class SparseEncoder:
    """Encoder BM25 sparse cho document và query."""

    def __init__(
        self,
        k1: float | None = None,
        b: float | None = None,
        avgdl: float | None = None,
    ) -> None:
        self.k1 = k1 if k1 is not None else settings.bm25_k1
        self.b = b if b is not None else settings.bm25_b
        self.avgdl = avgdl if avgdl is not None else settings.bm25_avgdl

    def encode_document(self, text: str) -> dict[str, list] | None:
        """
        Sinh sparse vector cho một chunk tài liệu.

        Returns
        -------
        dict {"indices": [...], "values": [...]} hoặc ``None`` nếu text rỗng
        (không có token) — khi đó không nên upsert sparse.
        """
        tokens = _tokenize(text)
        if not tokens:
            return None

        doc_len = len(tokens)
        counts = Counter(tokens)

        # Gộp theo index để tránh trùng (2 token khác nhau hiếm khi trùng hash,
        # nhưng cứ cộng dồn cho an toàn).
        acc: dict[int, float] = {}
        for token, tf in counts.items():
            idx = _token_to_index(token)
            denom = tf + self.k1 * (1.0 - self.b + self.b * doc_len / self.avgdl)
            value = tf * (self.k1 + 1.0) / denom
            acc[idx] = acc.get(idx, 0.0) + value

        indices = list(acc.keys())
        values = [acc[i] for i in indices]
        return {"indices": indices, "values": values}

    def encode_query(self, text: str) -> dict[str, list] | None:
        """
        Sinh sparse vector cho câu truy vấn: mỗi token duy nhất có value 1.0.
        IDF do Qdrant áp dụng phía server (modifier=idf).
        """
        tokens = _tokenize(text)
        if not tokens:
            return None

        seen: dict[int, float] = {}
        for token in tokens:
            seen[_token_to_index(token)] = 1.0

        indices = list(seen.keys())
        values = [seen[i] for i in indices]
        return {"indices": indices, "values": values}
