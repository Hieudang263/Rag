# 🎤 Script Thuyết Trình Demo — Dành Cho Khách Hàng

> **Mục tiêu buổi demo:** Cho khách hàng (không chuyên kỹ thuật) một cái nhìn toàn cảnh về hệ thống — nó **giải quyết vấn đề gì**, **các thành phần lắp ghép ra sao**, và **công nghệ nào đứng sau, để làm gì**.
>
> **Thời lượng gợi ý:** 15–20 phút. Phần chữ *in nghiêng* là lời thoại mẫu để nói ra miệng; phần khung lệnh là thao tác bấm trực tiếp trên màn hình.
>
> **Chuẩn bị trước khi khách vào phòng:** đã chạy `docker compose up --build -d` và đợi tất cả service "healthy" (~1–2 phút). Đừng để khách ngồi chờ khởi động.

---

## 🗺️ Bản đồ buổi demo (đọc cho người dẫn)

| Phần | Nội dung | Thời lượng |
|------|----------|-----------|
| 1 | Câu chuyện: hệ thống này để làm gì | 2 phút |
| 2 | Toàn cảnh kiến trúc (1 sơ đồ) | 3 phút |
| 3 | Techstack — dùng gì, để làm gì | 3 phút |
| 4 | Demo trực tiếp: Nạp → Theo dõi → Tìm kiếm | 7 phút |
| 5 | Điểm nhấn "tin cậy doanh nghiệp" | 3 phút |
| 6 | Chốt & Q&A | 2 phút |

---

## 1. Mở đầu — "Chúng tôi giải quyết bài toán gì?" (2 phút)

> *"Kính chào anh/chị. Hôm nay chúng tôi sẽ giới thiệu một hệ thống giúp doanh nghiệp biến **kho tài liệu lộn xộn** — hợp đồng PDF, báo cáo Word, file Excel, ảnh scan — thành một **bộ não tìm kiếm thông minh**. Thay vì nhân viên phải mở từng file để tìm thông tin, họ chỉ cần gõ một câu hỏi bằng tiếng Việt, hệ thống trả về đúng đoạn văn bản liên quan nhất trong vài giây."*

> *"Đây là nền tảng cho các ứng dụng Hỏi–Đáp bằng AI (mà giới công nghệ gọi là RAG). Nhưng hôm nay chúng tôi tập trung vào phần **quan trọng và khó nhất**: làm sao đưa tài liệu vào hệ thống một cách **sạch, nhanh, và không bao giờ thất lạc dữ liệu**."*

**Thông điệp cần khách nhớ:** *Rác vào → rác ra.* Chất lượng tìm kiếm phụ thuộc hoàn toàn vào khâu nạp dữ liệu — và đó chính là thứ chúng tôi làm tốt.

---

## 2. Toàn cảnh kiến trúc — 1 sơ đồ duy nhất (3 phút)

> *"Trước khi xem chạy thật, anh/chị hãy hình dung hệ thống như một **nhà máy xử lý tài liệu** gồm các trạm nối tiếp nhau."*

```
                        ┌──────────────────────────────────────────────┐
   Người dùng           │            HỆ THỐNG (chạy bằng Docker)         │
   gửi yêu cầu          │                                              │
       │                │   ┌─────────┐        ┌──────────────────┐    │
       ▼                │   │ FastAPI │  đẩy   │  Redis            │    │
  "Nạp tài liệu"  ─────────▶│ (Cổng   │ ─việc─▶│ (Hàng đợi công    │    │
  "Tìm kiếm"            │   │  tiếp   │        │  việc + bộ nhớ     │    │
       ▲                │   │  nhận)  │◀─tra───│  trạng thái)       │    │
       │                │   └─────────┘  cứu   └───────┬──────────┘    │
       │                │        ▲                     │ lấy việc       │
   Kết quả              │        │                     ▼                │
   trả về               │        │             ┌──────────────────┐    │
                        │        │             │ Celery Worker     │    │
                        │        │             │ (Công nhân xử lý  │    │
                        │        │             │  chạy nền)        │    │
                        │        │             └───────┬──────────┘    │
                        │        │      Đọc→Cắt→Vector  │               │
                        │        │                     ▼                │
                        │   ┌─────────┐         ┌──────────────┐        │
                        │   │ Ollama  │◀────────│   Qdrant     │        │
                        │   │ (Máy    │ tạo     │ (Kho vector  │        │
                        │   │  AI hóa │ vector  │  = trí nhớ)  │        │
                        │   │  chữ)   │         └──────────────┘        │
                        │   └─────────┘                                │
                        │                                              │
                        │   ┌──────────────────────────────────────┐  │
                        │   │ Flower — Màn hình giám sát công việc   │  │
                        │   └──────────────────────────────────────┘  │
                        └──────────────────────────────────────────────┘
```

> *"Điểm mấu chốt ở đây là chúng tôi tách phần **tiếp nhận yêu cầu** (FastAPI) ra khỏi phần **làm việc nặng** (Celery Worker). Vì sao? Vì nạp 200 file có thể mất vài phút. Nếu bắt người dùng ngồi chờ màn hình quay quay thì rất tệ. Thay vào đó, hệ thống trả lời **'Đã nhận, đang xử lý'** ngay lập tức — dưới nửa giây — rồi công nhân chạy nền âm thầm làm tiếp."*

**Cách nói ẩn dụ cho khách không chuyên:**
- **FastAPI** = *Lễ tân* — tiếp nhận yêu cầu, trả lời nhanh, không tự tay làm việc nặng.
- **Redis** = *Bảng phân công + sổ theo dõi* — ghi lại "có việc gì cần làm" và "việc đó đang tới đâu".
- **Celery Worker** = *Công nhân* — nhận việc từ bảng phân công rồi xử lý từng file.
- **Ollama** = *Bộ não AI* — đọc hiểu chữ và chuyển thành "toạ độ ý nghĩa" (vector).
- **Qdrant** = *Trí nhớ dài hạn* — lưu các toạ độ đó để sau này tìm lại theo ý nghĩa.
- **Flower** = *Camera giám sát* — cho quản lý nhìn thấy mọi việc đang chạy.

---

## 3. Techstack — Dùng gì, để làm gì (3 phút)

> *"Chúng tôi chọn các công nghệ đã được kiểm chứng trong ngành, đều là mã nguồn mở, không phụ thuộc nhà cung cấp nước ngoài, và chạy được ngay trên máy chủ nội bộ của doanh nghiệp — dữ liệu không rời khỏi công ty."*

| Công nghệ | Vai trò trong hệ thống | Tại sao chọn (lợi ích cho khách) |
|-----------|------------------------|----------------------------------|
| **Docker Compose** | Đóng gói toàn bộ hệ thống | *"Một lệnh chạy tất cả."* Cài đặt trong 2 phút, chạy giống hệt nhau trên mọi máy — không còn cảnh "máy tôi chạy được, máy anh thì không". |
| **FastAPI** (Python) | Cổng tiếp nhận yêu cầu (API) | Nhanh, có sẵn tài liệu tương tác. Trả kết quả dưới 0,5 giây kể cả khi việc nặng còn đang chạy nền. |
| **Redis** | Hàng đợi công việc + lưu trạng thái | Cực nhanh, ổn định. Ghi nhớ tiến độ từng job và tự xoá sau 24 giờ để không phình bộ nhớ. |
| **Celery** | Xử lý bất đồng bộ, chạy nền | Chia nhỏ việc và xử lý song song nhiều file. Có cơ chế chống mất việc khi máy gặp sự cố. |
| **Ollama** | Máy AI biến chữ thành vector | Chạy AI **ngay tại chỗ**, không gửi dữ liệu ra ngoài — an toàn cho tài liệu mật. |
| **Qdrant** | Cơ sở dữ liệu vector | Tìm kiếm theo **ý nghĩa** chứ không chỉ theo từ khoá. Tìm "chính sách nghỉ phép" ra cả đoạn nói về "ngày phép năm". |
| **pypdf + python-docx** | Đọc file PDF & Word | Thư viện hiện đại, được bảo trì tốt (chúng tôi tránh các thư viện cũ đã ngừng hỗ trợ). |
| **Tesseract (OCR)** | Đọc chữ từ ảnh & bản scan | Bản hợp đồng chụp bằng điện thoại vẫn đọc được — hỗ trợ cả tiếng Việt lẫn tiếng Anh. |
| **Flower** | Bảng điều khiển giám sát | Quản lý nhìn thấy: bao nhiêu việc đang chạy, đã xong, bị lỗi — và bấm vào xem chi tiết lỗi. |

> *"Tóm lại: toàn bộ chạy nội bộ, dữ liệu không ra ngoài, và mỗi thành phần có một nhiệm vụ rõ ràng — dễ bảo trì, dễ nâng cấp về sau."*

---

## 4. Demo trực tiếp (7 phút)

> *"Bây giờ xin mời anh/chị xem hệ thống chạy thật."*

### Bước 0 — Xác nhận hệ thống đang khoẻ

> *"Đầu tiên, chúng tôi hỏi hệ thống: 'Mọi thứ sẵn sàng chưa?'"*

```bash
curl http://localhost:8000/ready
```

> *"Trả về `ready` nghĩa là kho lưu trữ và máy AI đều đã sẵn sàng phục vụ."*

### Bước 1 — Nạp tài liệu (điểm nhấn: TRẢ LỜI TỨC THÌ)

> *"Trong thư mục này chúng tôi đã bỏ sẵn vài file mẫu: PDF, Word, ảnh scan. Giờ tôi ra lệnh nạp toàn bộ."*

```bash
curl -X POST http://localhost:8000/ingest/run
```

> *"Anh/chị để ý: hệ thống trả về ngay một mã công việc `job_id` và trạng thái `queued` — 'đã xếp hàng'. Chưa tới nửa giây. Người dùng được giải phóng ngay, không phải ngồi chờ."*

Kết quả mẫu:
```json
{ "job_id": "a1b2c3d4-...", "status": "queued" }
```

### Bước 2 — Theo dõi tiến độ (điểm nhấn: MINH BẠCH)

> *"Việc đang chạy nền. Bất cứ lúc nào tôi cũng có thể hỏi 'việc tới đâu rồi?' bằng mã công việc vừa nhận."*

```bash
curl http://localhost:8000/jobs/<job_id>
```

> *"Hệ thống trả về đầy đủ thông tin: đang chạy hay đã xong, xử lý được bao nhiêu file, bao nhiêu file **mới**, bao nhiêu file **trùng nên bỏ qua**, bao nhiêu file **được cập nhật lại**, mất bao nhiêu giây. Hoàn toàn minh bạch."*

Chỉ vào các con số khi đọc kết quả:
```json
{
  "status": "succeeded",
  "docs_processed": 3,   // file mới đã nạp
  "docs_skipped": 1,     // file trùng nội dung -> bỏ qua
  "docs_updated": 0,     // file sửa nội dung -> nạp lại
  "duration_seconds": 4.2
}
```

### Bước 3 — Tìm kiếm bằng câu hỏi tiếng Việt (điểm nhấn: GIÁ TRỊ CUỐI CÙNG)

> *"Và đây là thứ khách hàng thật sự cần: hỏi một câu, ra đúng thông tin."*

```bash
curl "http://localhost:8000/search?q=nội dung tôi cần tìm&top_k=5"
```

> *"Kết quả trả về các đoạn văn bản liên quan nhất, **sắp xếp theo độ khớp giảm dần**. Mỗi kết quả kèm: tên file gốc, điểm khớp, và một đoạn trích ngắn để xem trước. Nhân viên biết ngay thông tin nằm ở file nào."*

### Bước 4 — Bảng giám sát Flower (điểm nhấn: NHÌN THẤY MỌI THỨ)

> *"Cuối cùng, dành cho bộ phận vận hành — mở trình duyệt vào địa chỉ này."*

```
http://localhost:5555
```

> *"Đây là bảng điều khiển giám sát. Anh/chị thấy: có bao nhiêu công nhân đang hoạt động, hàng đợi còn bao nhiêu việc, lịch sử các việc đã xong / thất bại / thử lại. Nếu một việc lỗi, bấm vào là thấy nguyên nhân chi tiết. Không còn cảnh 'hệ thống chạy ngầm mà không ai biết nó làm gì'."*

---

## 5. Điểm nhấn "Tin cậy doanh nghiệp" (3 phút)

> *"Phần này giải thích vì sao hệ thống của chúng tôi khác một bản demo sinh viên — nó được thiết kế để chạy thật trong doanh nghiệp."*

**a) Không bao giờ nạp trùng, không bao giờ mất dữ liệu**
> *"Mỗi file được tính một 'dấu vân tay' theo nội dung. Ba trường hợp xử lý thông minh:"*
> - *File **mới** → nạp vào.*
> - *File **trùng y hệt** (dù đổi tên) → tự động bỏ qua, không tốn công.*
> - *File **cùng tên nhưng nội dung đã sửa** → tự xoá bản cũ, nạp bản mới. Không bao giờ để lẫn dữ liệu cũ và mới.*

**b) Chế độ "chạy thử" (dry-run) — xem trước không rủi ro**
> *"Trước khi nạp thật, anh/chị có thể bấm chạy thử để hệ thống báo: 'sẽ nạp X file mới, bỏ qua Y file trùng, tạo Z mẩu dữ liệu' — mà không hề động vào kho thật. Rất hữu ích khi xử lý khối lượng lớn."*
```bash
curl -X POST "http://localhost:8000/ingest/run?dry_run=true"
```

**c) Chống lỗi & phục hồi**
> *"Nếu một việc chẳng may thất bại, hệ thống lưu lại lý do và cho phép **thử lại** bằng một lệnh — mà vẫn giữ nguyên lịch sử cũ để truy vết. Một file lỗi cũng không làm sập cả lô: các file còn lại vẫn được xử lý bình thường."*

**d) Dữ liệu ở lại trong nhà**
> *"Xin nhấn mạnh lần nữa: AI chạy tại chỗ (Ollama), kho lưu trữ tại chỗ (Qdrant). Không một dòng tài liệu nào của quý công ty được gửi ra máy chủ bên ngoài."*

---

## 6. Chốt lại & Q&A (2 phút)

> *"Tóm tắt những gì anh/chị vừa thấy:"*
> 1. *Nạp mọi loại tài liệu — kể cả ảnh scan tiếng Việt — chỉ bằng một lệnh.*
> 2. *Hệ thống trả lời tức thì và xử lý nền, không bắt người dùng chờ.*
> 3. *Tìm kiếm theo ý nghĩa, ra đúng thông tin trong vài giây.*
> 4. *Minh bạch hoàn toàn: theo dõi được từng việc, giám sát được toàn hệ thống.*
> 5. *An toàn dữ liệu tuyệt đối: mọi thứ chạy nội bộ.*

> *"Đây mới là **nền móng**. Trên nền này, bước tiếp theo chúng ta có thể xây một trợ lý Hỏi–Đáp AI hoàn chỉnh cho toàn công ty. Xin mời anh/chị đặt câu hỏi."*

---

## 🔧 Phụ lục A — Sơ đồ kiến trúc chi tiết (deep-dive cho stakeholder kỹ thuật)

> **Khi nào dùng phần này:** Nếu trong buổi demo có anh/chị phụ trách IT / kỹ thuật muốn "nhìn vào bên trong", hãy mở sơ đồ dưới đây. Với khách thuần nghiệp vụ thì **bỏ qua** — sơ đồ "nhà máy" ở Phần 2 là đủ.
>
> *"Sơ đồ này cho thấy một yêu cầu đi xuyên qua hệ thống như thế nào, từ trái sang phải, qua từng tầng có trách nhiệm riêng biệt. Cách thiết kế phân tầng này giúp hệ thống dễ bảo trì và dễ mở rộng — sửa một tầng không làm hỏng tầng khác."*

```
 Entrypoint      API routes        Controllers        Async (Celery)      Services + Clients        External
 (cửa vào)       (tổng đài)        (điều phối)        (chạy nền)          (nghiệp vụ lõi)           (Docker)

 main.py    →    router  ┬→ jobs ───retry──────────▶ celery_app ─▶ tasks/ingest ─┬─▶ job_store ───────▶ Redis
   │              │      ├→ ingest ──enqueue────────▶     │                       ├─▶ ingest_pipeline
 middleware/      │      │      └─────────────────▶ ingest_controller ─(dry-run)──┘        │
 request_id       │      │                                                  ┌───────────────┤
                  │      ├→ search ───────────────▶ search_controller ──────┤               ├─▶ chunking_service
                  │      └→ health ──────────────▶ health_controller        ├─▶ reader_service ─▶ parser_service ─▶ ocr_service
                  │                                                         ├─▶ identity_service
                  │                                                         ├─▶ embedding_service ──────────────────▶ Ollama
                  │                                                         └─▶ qdrant_client ──────────────────────▶ Qdrant
                  │
  Cross-cutting:  config (Settings)  +  schemas/   ── dùng xuyên suốt mọi tầng
```

**Lời thoại theo từng tầng (đọc từ trái sang phải):**

1. **Cửa vào — `main.py` + `middleware/request_id`:**
   > *"Mọi yêu cầu đi vào đều được gắn một 'mã định danh' riêng. Nhờ đó khi cần truy vết, chúng tôi biết chính xác một yêu cầu đã đi qua những đâu — rất quan trọng khi vận hành thật."*

2. **Tổng đài — `api/routes` (router):**
   > *"Tầng này chỉ làm một việc: nhận yêu cầu và phân về đúng luồng — nạp tài liệu, tìm kiếm, tra cứu công việc, hay kiểm tra sức khoẻ. Nó không tự xử lý gì cả, giống một tổng đài chuyển cuộc gọi."*

3. **Điều phối — `controllers/`:**
   > *"Đây là nơi chứa logic nghiệp vụ. Chúng tôi cố tình tách nó khỏi tầng tiếp nhận HTTP, để sau này nếu đổi giao diện — ví dụ thêm ứng dụng di động — thì phần lõi vẫn giữ nguyên, không phải viết lại."*

4. **Chạy nền — `Async (Celery)`:**
   > *"Với việc nặng như nạp hàng trăm file, yêu cầu được 'đẩy' sang đây để công nhân xử lý nền. Người dùng nhận phản hồi ngay, còn công việc thật chạy độc lập. Endpoint `retry` và `enqueue` chính là hai cửa đẩy việc vào tầng này."*

5. **Nghiệp vụ lõi — `services/` + `clients/`:**
   > *"Đây là 'dây chuyền sản xuất': `reader` đọc file → `parser` bóc chữ (gọi `ocr` khi gặp ảnh scan) → `identity` tính vân tay chống trùng → `chunking` cắt nhỏ → `embedding` biến chữ thành vector → `qdrant_client` lưu vào kho. `ingest_pipeline` đóng vai nhạc trưởng nối các bước này lại; `job_store` ghi nhớ tiến độ."*

6. **Bên ngoài — `External (Docker)`:**
   > *"Ba dịch vụ nền tảng chạy trong Docker: **Redis** giữ hàng đợi và trạng thái, **Ollama** làm AI, **Qdrant** làm kho vector. Tất cả nằm trong mạng nội bộ, cô lập khỏi Internet."*

7. **Xuyên suốt — `config` + `schemas`:**
   > *"Một điểm cấu hình tập trung (`config`) và các khuôn dữ liệu chuẩn (`schemas`) được dùng ở mọi tầng — đảm bảo toàn hệ thống nói cùng một 'ngôn ngữ', giảm lỗi khi mở rộng."*

> **Câu chốt cho phần kỹ thuật:**
> *"Điểm mấu chốt của thiết kế này là **tách bạch trách nhiệm** (separation of concerns): tầng tiếp nhận, tầng nghiệp vụ, tầng chạy nền và hạ tầng bên ngoài đều độc lập. Đó là lý do hệ thống có thể mở rộng — thêm công nhân để chạy nhanh hơn, đổi kho vector, hay nâng cấp model AI — mà không phải đập đi xây lại."*

---

## 📌 Phụ lục B — Câu hỏi khách hay hỏi & cách trả lời

| Khách hỏi | Trả lời gợi ý |
|-----------|---------------|
| *"Dữ liệu của tôi có bị gửi lên mạng không?"* | Không. Toàn bộ AI và kho lưu trữ chạy trên máy chủ của quý công ty. Không cần Internet để tìm kiếm. |
| *"Nạp được bao nhiêu file cùng lúc?"* | Không giới hạn cứng. Nhờ xử lý song song, càng thêm công nhân (worker) thì càng nhanh — mở rộng dễ dàng. |
| *"File Excel / ảnh chụp có đọc được không?"* | Được. Hỗ trợ PDF, Word, CSV, và ảnh scan qua công nghệ nhận diện chữ (OCR) hai ngôn ngữ Việt–Anh. |
| *"Lỡ một file bị lỗi thì sao?"* | Hệ thống ghi lại lý do, bỏ qua file đó và tiếp tục phần còn lại. Sau đó có thể thử lại riêng file lỗi. |
| *"Chi phí vận hành thế nào?"* | Toàn bộ là phần mềm mã nguồn mở, miễn phí bản quyền. Chỉ cần một máy chủ (có GPU thì nhanh hơn). |
| *"Bao lâu triển khai được?"* | Bản chạy được cài trong vài phút bằng một lệnh Docker. Việc tuỳ biến theo nghiệp vụ mới cần thời gian. |

---

### ✅ Checklist trước giờ demo
- [ ] `docker compose up --build -d` đã chạy, chờ 1–2 phút cho "healthy".
- [ ] `curl http://localhost:8000/ready` trả về sẵn sàng.
- [ ] Đã bỏ vài file mẫu (PDF/Word/ảnh) vào thư mục `data/inbox`.
- [ ] Mở sẵn tab trình duyệt `http://localhost:5555` (Flower).
- [ ] Chuẩn bị sẵn 1 câu truy vấn tiếng Việt khớp với nội dung file mẫu.
- [ ] (Tuỳ chọn) Chạy trước `bash scripts/test_ingest.sh` để chắc chắn luồng thông suốt.

---

## 🧩 Phụ lục C — Những chi tiết làm nên chất lượng (điểm nhấn kỹ thuật)

> **Khi nào dùng:** Khi muốn chứng minh hệ thống không chỉ "chạy được" mà còn **chính xác, an toàn, và có kiểm chứng**. Có thể lồng vào Phần 5 hoặc trả lời khi khách hỏi sâu.
>
> *"Sau đây là vài chi tiết 'ẩn dưới nắp ca-pô' — thứ khách hàng không nhìn thấy nhưng lại quyết định hệ thống có đáng tin để dùng thật hay không."*

### 1. "Dấu vân tay" cho mỗi tài liệu — chống trùng, chống sót

> *"Mỗi file được tính một mã đặc trưng duy nhất dựa trên **nội dung** (kỹ thuật gọi là SHA-256). Hai file đặt tên khác nhau nhưng nội dung y hệt sẽ ra cùng một mã — nên hệ thống biết ngay là trùng và không nạp lại. Ngược lại, chỉ cần sửa một chữ trong file, mã sẽ đổi hoàn toàn — hệ thống hiểu đây là bản mới và cập nhật lại."*

> *"Điểm tinh tế cho vận hành: chúng tôi đọc file theo từng phần nhỏ 8KB thay vì nạp cả file vào bộ nhớ. Nhờ vậy dù file nặng hàng trăm MB, hệ thống cũng không bị tràn bộ nhớ."*

**Nói khi khách hoài nghi:** *"Đây không phải lời hứa suông — chúng tôi có bài kiểm thử tự động chứng minh: hai file khác tên cùng nội dung ra cùng mã, và file sửa nội dung ra mã khác."* *(tham chiếu: `tests/test_identity_service.py`)*

### 2. Mỗi mẩu dữ liệu đều "có lý lịch" trong kho

> *"Khi lưu vào kho vector, chúng tôi không chỉ lưu ý nghĩa của đoạn văn, mà đính kèm cả lý lịch: thuộc file nào, mã nội dung, kích thước, thời điểm nạp, phiên bản thứ mấy. Nhờ vậy về sau luôn truy được nguồn gốc từng thông tin — rất quan trọng cho kiểm toán và độ tin cậy."*

### 3. Chế độ "xem trước" (dry-run) — quyết định trước khi hành động

> *"Trước khi nạp thật, anh/chị bấm chế độ xem trước. Hệ thống chạy đầy đủ mọi bước tính toán nhưng **không ghi gì vào kho**, rồi trả về bản ước tính rõ ràng."*

```bash
curl -X POST "http://localhost:8000/ingest/run?dry_run=true"
```

Chỉ vào từng con số khi đọc kết quả:
| Trường trả về | Ý nghĩa cho khách |
|---------------|-------------------|
| `files_new` | Số file mới sẽ được nạp |
| `files_skipped_duplicate` | Số file trùng sẽ được bỏ qua (tiết kiệm công) |
| `files_to_update` | Số file đã sửa, sẽ được cập nhật lại |
| `estimated_chunks` | Số mẩu văn bản dự kiến tạo ra |
| `vectors_to_create` | Số điểm dữ liệu mới thêm vào kho |
| `vectors_to_delete` | Số điểm dữ liệu cũ sẽ bị xoá (khi cập nhật) |
| `dry_run: true` | Xác nhận đây chỉ là ước tính, chưa động vào kho |

> *"Cực kỳ hữu ích khi xử lý khối lượng lớn: anh/chị nhìn trước hậu quả rồi mới quyết định, không có rủi ro bất ngờ."*

### 4. Kết quả tìm kiếm rõ ràng, sắp xếp theo độ khớp

> *"Mỗi kết quả tìm kiếm trả về theo một khuôn chuẩn, sắp xếp từ khớp nhất xuống, gồm 6 thông tin để người dùng tin và kiểm chứng được:"*

- **`source_file`** — thông tin nằm ở file nào.
- **`score`** — mức độ khớp (càng cao càng liên quan).
- **`excerpt`** — đoạn trích ngắn (tối đa 200 ký tự) để xem trước ngay, **lấy nguyên văn** từ tài liệu chứ không do AI bịa ra.
- **`chunk_id` / `doc_id`** — mã định vị chính xác đoạn và tài liệu gốc.
- **`metadata`** — lý lịch kèm theo (phiên bản, ngày nạp...).

> *"Điểm quan trọng: đoạn trích là **văn bản thật trong tài liệu**, không phải câu do AI sinh ra — nên không có chuyện 'bịa thông tin'. Người dùng luôn kiểm chứng được."*

### 5. Có bài kiểm thử end-to-end tự động

> *"Toàn bộ luồng — nạp tài liệu, chờ xử lý xong, rồi tìm kiếm và kiểm tra có kết quả — đều được đóng gói thành một kịch bản kiểm thử tự động chạy bằng một lệnh. Mỗi lần nâng cấp, chúng tôi chạy lại để chắc chắn không có gì bị hỏng."*

```bash
bash scripts/test_ingest.sh
```

> *"Nó tự động: gọi nạp → liên tục hỏi 'xong chưa?' đến khi thành công → tìm kiếm thử → khẳng định có kết quả trả về. Xanh là đạt, đỏ là có vấn đề — minh bạch và lặp lại được."*

> **Câu chốt cho phụ lục này:**
> *"Những chi tiết này cho thấy sự khác biệt giữa một bản demo và một sản phẩm dùng được thật: chống trùng lặp, truy được nguồn gốc, xem trước an toàn, kết quả không bịa, và có kiểm thử tự động bảo chứng."*
