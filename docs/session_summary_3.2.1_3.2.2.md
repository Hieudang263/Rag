# Tóm tắt phiên làm việc — Task 3.2.1 / 3.2.2 (Citation `sources[]`)

Nhánh: `feature/3.2.1-3.2.2` (chưa commit các thay đổi mới nhất, chưa push).

## 1. Pull `develop` mới nhất

- Pull thành công `develop` (`30d09c3 → a5f6cf8`), mang theo merge `feature/3.1` — refactor lớn: `RagService` (async), `RagController`, `schemas/rag.py`, `routes/rag.py`.

## 2. Phát hiện: `develop` bị hỏng hoàn toàn

- `src/app/api/routes/chat.py` vẫn `import RAGService` (tên cũ), nhưng merge đã đổi tên class thành `RagService` + đổi `ask()` sang async trả tuple thay vì dict.
- Verify bằng cách import thật: `from app.api.router import api_router` → `ImportError`. Toàn bộ app FastAPI không khởi động được.
- Route `/rag/ask` bị đăng ký **trùng** giữa `chat.py` (cũ, có session/memory) và `routes/rag.py` (mới, không có session/memory).

**Quyết định đã chốt với user:** giữ kiến trúc `chat.py` cũ (có session/memory — task 3.3b), sửa broken import, gỡ `rag_router` khỏi `router.py` (không xoá file `routes/rag.py`/`rag_controller.py`/`schemas/rag.py`, chỉ ngắt kết nối).

## 3. Implement task 3.2.1 / 3.2.2 (citation `sources[]`)

- `SourceItem` mở rộng đủ **5 trường**: `source_file, doc_id, chunk_id, score, excerpt` (excerpt ≤ 200 ký tự, text gốc không do LLM sinh).
- `sources[]` sắp xếp giảm dần theo `score`; guardrail confidence thấp → `sources = []`.
- Tạo `tests/test_citations.py` (4 test case): đủ 5 trường, excerpt là text gốc, sort giảm dần, guardrail rỗng.
- Commit `982220d`, push lên `origin/feature/3.2.1-3.2.2`, tạo MR.

## 4. Merge `develop` vào `feature/3.2.1-3.2.2`, resolve conflict tại local

- `git merge develop` → conflict duy nhất ở `src/app/services/rag_service.py` (2 bên cùng sửa phần build `sources`).
- Resolve: giữ kiến trúc `RagService` async mới, đắp lại citation (doc_id, excerpt truncate 200, sort desc).
- Sửa `chat.py`: import `RagService` đúng tên, chuyển `rag_chat` sang `async`, unpack tuple, `try/except RuntimeError` để fallback graceful khi Ollama lỗi (không lưu Redis) — tái tạo hành vi `is_error` cũ.
- Gỡ `rag_router` khỏi `router.py` — hết route `/rag/ask` trùng.
- Cập nhật 5 file test theo kiến trúc mới (mock `HttpClientManager` thay vì `OllamaClient`, `RagService.ask` là `AsyncMock` trả tuple); bỏ 2 test `_build_prompt` đã lỗi thời; fix 2 bug mock có sẵn trong `test_rag_guardrail.py` (bare-list unpack sai chữ ký, `settings` patch không bền qua call-time do là frozen dataclass).
- Commit merge `68fa1b5`. Verify: app import OK, 27/27 test RAG pass, full suite 116 passed / 3 failed (3 lỗi có sẵn trên `develop`, không liên quan: `test_embedding_service`, `test_manual_jobs` — thiếu Redis thật, `test_parser_service::test_normalize_unicode_nfc`).

## 5. Verify DoD toàn bộ Sprint 3 (đối chiếu WBS)

Kiểm tra 9 task: 3.1a.1, 3.1a.2, 3.1b.1, 3.2.1, 3.2.2, 3.3.1, 3.3.2, 3.3b.1, 3.3b.2.

Phát hiện 3 nhóm khoảng hụt:

| # | Vấn đề | Task ảnh hưởng |
|---|---|---|
| 1 | `ChatResponse` thiếu `model`, `confidence`, `top_score`; `sub_queries` hardcode `[]` dù `RagService.ask()` đã tính | 3.1a.1, 3.1b.1, 3.3.2 |
| 2 | `rag_min_score` khai báo **trùng 2 lần** trong `config.py` và `.env.example` (0.65 vs 0.5) → default hiệu lực sai (0.5 thay vì 0.65) | 3.1b.1 |
| 3 | `multi_query_word_threshold` = 15, DoD yêu cầu ≥ 10 từ mới expand | 3.3.1 |

## 6. Vá 3 nhóm khoảng hụt

- `rag_service.py`: `ask()` trả **8-tuple** (thêm `sub_queries` ở cuối, cả nhánh guardrail lẫn nhánh thành công).
- `chat.py`: `ChatResponse` thêm `model`, `confidence`, `top_score`; map đủ `sub_queries` từ giá trị thật.
- `rag_controller.py`: unpack thêm phần tử thứ 8 (bỏ qua) để không vỡ khi tuple dài hơn.
- `config.py`: xoá định nghĩa `rag_min_score` trùng, giữ duy nhất `0.65`; `multi_query_word_threshold` mặc định `15 → 10`.
- `.env.example`: xoá dòng `RAG_MIN_SCORE=0.5` trùng; `MULTI_QUERY_WORD_THRESHOLD` `15 → 10`.
- Cập nhật `test_chat_api.py`, `test_rag_service.py`, `test_rag_guardrail.py` để khớp tuple 8 phần tử.

**Verify sau khi vá:**
- Smoke test `/rag/ask`: response có đủ 9 khoá `{answer, sources, latency_ms, model, token_usage, confidence, top_score, sub_queries, session_id}`.
- `rag_min_score = 0.65`, `multi_query_word_threshold = 10` (xác nhận qua import thật).
- 30/30 test RAG pass (thêm `test_multi_query_service.py`).
- Full suite: 116 passed / 3 failed — đúng 3 lỗi có sẵn từ trước, không hồi quy.

## Trạng thái DoD cuối cùng

| Task | Trạng thái |
|---|---|
| 3.1a.1 | ✅ Đạt |
| 3.1a.2 | ✅ Đạt (token ước lượng `len/4`, chấp nhận xấp xỉ) |
| 3.1b.1 | ✅ Đạt |
| 3.2.1 | ✅ Đạt |
| 3.2.2 | ✅ Đạt |
| 3.3.1 | ✅ Đạt |
| 3.3.2 | ✅ Đạt |
| 3.3b.1 | ✅ Đạt |
| 3.3b.2 | ✅ Đạt |

## Việc còn lại

- 8 file đang sửa **chưa commit**: `.env.example`, `src/app/api/routes/chat.py`, `src/app/controllers/rag_controller.py`, `src/app/core/config.py`, `src/app/services/rag_service.py`, `tests/test_chat_api.py`, `tests/test_rag_guardrail.py`, `tests/test_rag_service.py`.
- Chưa push lên `origin/feature/3.2.1-3.2.2` (nhánh local đang ahead nhiều commit sau merge + các fix DoD).
- 3 test lỗi có sẵn trên `develop` (`test_embedding_service`, `test_manual_jobs`, `test_parser_service::test_normalize_unicode_nfc`) — ngoài phạm vi, nằm ở module không liên quan, chưa xử lý.
- Source model của citation vẫn đặt ở `chat.py` (không phải `schemas/rag.py` như WBS ghi ban đầu — do quyết định giữ kiến trúc `chat.py`).
