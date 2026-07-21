"""
Reciprocal Rank Fusion (RRF)
============================
Thuật toán hợp nhất nhiều danh sách kết quả đã xếp hạng (vd. dense + sparse)
thành một bảng xếp hạng duy nhất.

Công thức: với mỗi tài liệu ``d``::

    rrf_score(d) = Σ_over_lists  1 / (k + rank_list(d))

trong đó ``rank_list(d)`` là thứ hạng 0-based của ``d`` trong từng danh sách
(tài liệu không xuất hiện trong danh sách nào thì bỏ qua số hạng đó). Hằng số
``k`` (mặc định 60) làm dịu ảnh hưởng của các thứ hạng thấp.

RRF không cần điểm số gốc cùng thang đo — chỉ dựa trên thứ hạng — nên rất hợp
để trộn cosine (dense) với BM25 (sparse).
"""

from __future__ import annotations

DEFAULT_RRF_K = 60


def reciprocal_rank_fusion(
    ranked_lists: list[list[str]],
    k: int = DEFAULT_RRF_K,
) -> list[tuple[str, float]]:
    """
    Hợp nhất nhiều danh sách id đã xếp hạng bằng RRF.

    Parameters
    ----------
    ranked_lists : mỗi phần tử là 1 danh sách id, đã sắp theo độ liên quan giảm dần.
    k : hằng số RRF (mặc định 60).

    Returns
    -------
    list[(id, rrf_score)] sắp xếp theo rrf_score giảm dần.
    """
    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        for rank, doc_id in enumerate(ranked):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)

    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
