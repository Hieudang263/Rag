

# --- Source: overview_va_luong_demo.md ---

# 📘 Tổng Quan Dự Án & Các Luồng Demo
### Tài liệu thuyết trình cho khách hàng — không cần kiến thức kỹ thuật

> **Tài liệu này dùng để làm gì?**
> Giúp anh/chị hiểu **hệ thống gồm những gì**, **mỗi phần làm nhiệm vụ gì**, **chúng phối hợp ra sao**, và **chúng tôi sẽ demo/kiểm thử những luồng nào**.
>
> Mọi thuật ngữ kỹ thuật đều có kèm cách giải thích đời thường. Anh/chị chỉ cần đọc phần chữ thường; các khung lệnh là để đội kỹ thuật thao tác.

---

# PHẦN I — HỆ THỐNG NÀY LÀ GÌ?

## 1.1. Bài toán

Doanh nghiệp nào cũng có một "kho tài liệu" khổng lồ: hợp đồng PDF, báo cáo Word, bảng biểu Excel, ảnh scan chứng từ. Vấn đề là:

- Nhân viên **không tìm được** thông tin cần → mở từng file, mất hàng giờ.
- Tìm bằng từ khoá thường **trượt**: gõ "nghỉ phép" nhưng tài liệu ghi "ngày phép năm" → không ra.
- Tài liệu **trùng lặp, nhiều phiên bản** → không biết đâu là bản mới nhất.

## 1.2. Giải pháp của chúng tôi

Một hệ thống tự động biến kho tài liệu lộn xộn thành **bộ nhớ tìm kiếm thông minh**:

| Việc hệ thống làm | Kết quả khách hàng nhận được |
|---|---|
| Đọc mọi định dạng (PDF, Word, CSV, ảnh scan) | Không phải chuyển đổi file thủ công |
| Hiểu **ý nghĩa** chứ không chỉ từ khoá | Hỏi "nghỉ phép" vẫn ra "ngày phép năm" |
| Tự nhận diện file trùng / file đã sửa | Kho luôn sạch, luôn là bản mới nhất |
| Xử lý nền, trả lời tức thì | Người dùng không phải ngồi chờ |
| Giám sát được mọi việc đang chạy | Vận hành minh bạch, lỗi thấy ngay |
| Chạy hoàn toàn nội bộ | **Dữ liệu không rời khỏi công ty** |

> 💡 **Câu quan trọng nhất:** Đây là **nền móng** cho trợ lý AI hỏi–đáp nội bộ. Chất lượng trả lời của AI phụ thuộc 100% vào việc dữ liệu được nạp sạch hay không — và đó chính là thứ hệ thống này làm.

---

# PHẦN II — BẢN ĐỒ HỆ THỐNG (dễ hình dung)

## 2.1. Ẩn dụ: Hệ thống như một NHÀ MÁY xử lý tài liệu

```
   ┌──────────────────────────────────────────────────────────────────┐
   │                    NHÀ MÁY (chạy trong Docker)                     │
   │                                                                  │
   │   🚪 LỄ TÂN          📋 BẢNG PHÂN CÔNG        👷 CÔNG NHÂN         │
   │   (FastAPI)     ──▶   (Redis)          ──▶   (Celery Worker)     │
   │   Nhận yêu cầu        Xếp hàng việc          Xử lý từng file      │
   │   Trả lời ngay        Ghi nhớ tiến độ                │            │
   │        ▲                     ▲                       │            │
   │        │                     │                       ▼            │
   │        │                     │              🏭 DÂY CHUYỀN         │
   │        │                     │              Đọc → Bóc chữ →       │
   │        │                     │              Cắt nhỏ → AI hoá      │
   │        │                     │                       │            │
   │        │                     │            ┌──────────┴────────┐   │
   │        │                     │            ▼                   ▼   │
   │        │                     │       🧠 BỘ NÃO AI      🗄️ TRÍ NHỚ  │
   │        │                     │        (Ollama)          (Qdrant)  │
   │        │                     │                                    │
   │        └─────────────────────┴──── 📺 CAMERA GIÁM SÁT (Flower)    │
   └──────────────────────────────────────────────────────────────────┘
```

## 2.2. Sáu nhân vật chính

| Nhân vật | Tên kỹ thuật | Nhiệm vụ | Nếu thiếu thì sao? |
|---|---|---|---|
| 🚪 **Lễ tân** | FastAPI | Nhận yêu cầu, trả lời trong < 0,5 giây | Người dùng phải chờ hàng phút |
| 📋 **Bảng phân công** | Redis | Xếp hàng việc + ghi nhớ tiến độ từng job | Mất việc khi hệ thống restart |
| 👷 **Công nhân** | Celery Worker | Xử lý file ở chế độ nền | Server treo khi nạp nhiều file |
| 🧠 **Bộ não AI** | Ollama | Biến chữ thành "toạ độ ý nghĩa" | Chỉ tìm được từ khoá, không hiểu nghĩa |
| 🗄️ **Trí nhớ** | Qdrant | Lưu và tìm kiếm theo ý nghĩa | Không nhớ được gì, mỗi lần phải quét lại |
| 📺 **Camera** | Flower | Cho quản lý nhìn thấy mọi việc | Chạy ngầm mù mờ, lỗi không ai biết |

---

# PHẦN III — TỪNG THƯ MỤC & MODULE LÀM GÌ?

> *Phần này dành cho anh/chị muốn nhìn sâu hơn một chút. Mỗi thư mục trong dự án có một nhiệm vụ rõ ràng, giống các phòng ban trong công ty.*

## 3.1. Bản đồ thư mục tổng quát

```
📁 Dự án
├── 📁 src/app/          ← TOÀN BỘ "BỘ NÃO" CỦA HỆ THỐNG
│   ├── 📄 main.py           Cửa chính — nơi hệ thống khởi động
│   ├── 📁 middleware/       Bảo vệ cổng — gắn mã truy vết cho mỗi yêu cầu
│   ├── 📁 api/routes/       Tổng đài — phân luồng yêu cầu về đúng nơi
│   ├── 📁 controllers/      Điều phối — chứa logic nghiệp vụ
│   ├── 📁 services/         Dây chuyền sản xuất — làm việc thật
│   ├── 📁 clients/          Đường dây nối ra kho dữ liệu bên ngoài
│   ├── 📁 tasks/            Phiếu giao việc cho công nhân chạy nền
│   ├── 📁 core/             Hạ tầng dùng chung (cấu hình, hàng đợi)
│   └── 📁 schemas/          Biểu mẫu chuẩn — đảm bảo dữ liệu đúng khuôn
├── 📁 data/inbox/       ← HÒM THƯ: nơi bỏ tài liệu vào
├── 📁 tests/            ← Bộ bài kiểm tra tự động
├── 📁 scripts/          ← Các kịch bản demo & kiểm thử
├── 📁 docs/             ← Tài liệu (bao gồm file này)
└── 📄 docker-compose.yml ← Bản thiết kế lắp ráp toàn nhà máy
```

## 3.2. Giải thích từng thư mục

### 🚪 `main.py` + `middleware/` — Cửa chính & Bảo vệ
> Mọi yêu cầu đi vào đều được **gắn một mã định danh riêng**. Giống như khách vào toà nhà được phát thẻ ra vào. Nhờ đó khi có sự cố, chúng tôi truy được chính xác yêu cầu nào đã đi qua đâu.

### 📞 `api/routes/` — Tổng đài phân luồng
> Chỉ làm một việc: nhận yêu cầu và chuyển về đúng bộ phận. **Không tự xử lý gì cả.**

| File | Phụ trách | Khách hàng dùng để |
|---|---|---|
| `health.py` | Kiểm tra sức khoẻ | Biết hệ thống có sẵn sàng không |
| `ingest.py` | Nạp tài liệu | Đưa tài liệu vào kho |
| `jobs.py` | Theo dõi công việc | Hỏi "việc tới đâu rồi?" |
| `search.py` | Tìm kiếm | Hỏi và nhận thông tin |

### 🎯 `controllers/` — Bộ điều phối nghiệp vụ
> Chứa "cách làm việc" của hệ thống. Chúng tôi cố tình **tách khỏi tổng đài** để sau này nếu thêm giao diện web hay app di động thì phần lõi vẫn giữ nguyên, không phải viết lại.

### 🏭 `services/` — Dây chuyền sản xuất (quan trọng nhất)

| Module | Vai trò | Ẩn dụ đời thường |
|---|---|---|
| `reader_service` | Quét thư mục, đọc file | **Người bốc hàng** — lấy tài liệu từ hòm thư |
| `parser_service` | Bóc chữ ra khỏi PDF/Word/CSV | **Người đọc** — mở file lấy nội dung |
| `ocr_service` | Nhận diện chữ trong ảnh scan | **Kính lúp** — đọc được cả chữ trên ảnh chụp |
| `identity_service` | Tính "dấu vân tay" nội dung | **Máy quét vân tay** — phát hiện trùng lặp |
| `chunking_service` | Cắt văn bản dài thành mẩu nhỏ | **Người cắt** — chia tài liệu thành đoạn vừa đọc |
| `embedding_service` | Biến chữ thành vector (AI) | **Phiên dịch viên** — dịch chữ sang ngôn ngữ máy hiểu |
| `ingest_pipeline` | Nối tất cả các bước trên | **Nhạc trưởng** — điều phối cả dây chuyền |
| `job_store` | Ghi nhớ trạng thái công việc | **Sổ theo dõi tiến độ** |

### 🔌 `clients/` — Đường dây ra ngoài
> `qdrant_client` là đường dây nối tới kho lưu trữ. Tách riêng để sau này nếu đổi nhà cung cấp kho, chỉ cần sửa **một chỗ duy nhất**.

### 👷 `tasks/` + `core/celery_app.py` — Phiếu giao việc & Điều phối viên
> Nơi định nghĩa **việc gì được chạy nền**. Khi có 200 file, hệ thống chia thành 200 phiếu việc nhỏ, giao cho nhiều công nhân làm **song song** → nhanh hơn nhiều lần.

### ⚙️ `core/` + `schemas/` — Nền móng dùng chung
> - `config` — **một bảng điều khiển tập trung**: đổi một thông số, cả hệ thống theo.
> - `schemas` — **biểu mẫu chuẩn**: mọi dữ liệu ra vào đều đúng khuôn, giảm lỗi.

---

# PHẦN IV — CHÚNG PHỐI HỢP RA SAO?

## 4.1. Luồng 1: NẠP TÀI LIỆU (kể như một câu chuyện)

> *"Anh/chị hình dung: nhân viên bỏ 50 file hợp đồng vào hòm thư rồi bấm nút Nạp."*

```
 ① Người dùng bấm "Nạp"
        │
        ▼
 ② 🚪 LỄ TÂN nhận yêu cầu
    → Ghi ngay 1 phiếu việc vào 📋 BẢNG PHÂN CÔNG
    → Trả lời liền: "Đã nhận! Mã việc của anh là ABC-123"   ⏱️ < 0,5 giây
        │                                     (người dùng đi làm việc khác)
        ▼
 ③ 👷 CÔNG NHÂN thấy phiếu việc → bắt tay vào làm
    → Cập nhật sổ: "đang chạy"
        │
        ▼
 ④ 🏭 DÂY CHUYỀN xử lý TỪNG file (song song nhiều file cùng lúc):
        │
        ├─ 📖 Đọc file  ────────── reader + parser (+ kính lúp OCR nếu là ảnh)
        ├─ 🔍 Quét vân tay ─────── identity
        │      ├─ Vân tay MỚI      → nạp vào          ✅
        │      ├─ Vân tay TRÙNG    → bỏ qua           ⏭️ (tiết kiệm công)
        │      └─ Cùng tên, KHÁC   → xoá bản cũ, nạp lại 🔄
        ├─ ✂️ Cắt nhỏ  ─────────── chunking
        ├─ 🧠 AI hoá  ──────────── embedding → Ollama
        └─ 🗄️ Cất kho  ─────────── qdrant_client → Qdrant
        │
        ▼
 ⑤ Xong hết → cập nhật sổ: "thành công, xử lý 47, bỏ qua 3, cập nhật 0"
        │
        ▼
 ⑥ Người dùng quay lại hỏi mã ABC-123 → thấy đầy đủ kết quả
```

**Điểm cần nhấn với khách:**
> *"Mấu chốt ở bước ②: hệ thống **không bắt người dùng chờ**. Nó nhận việc, đưa mã tra cứu, rồi làm nền. Đây là khác biệt giữa một hệ thống dùng được thật và một bản demo."*

## 4.2. Luồng 2: TÌM KIẾM

```
 ① Người dùng hỏi: "Chính sách nghỉ phép thế nào?"
        │
        ▼
 ② 🚪 LỄ TÂN → chuyển search_controller
        │
        ▼
 ③ 🧠 BỘ NÃO AI dịch câu hỏi sang "toạ độ ý nghĩa"
    ⚠️ Dùng ĐÚNG bộ não đã dùng lúc nạp → mới so sánh được
        │
        ▼
 ④ 🗄️ TRÍ NHỚ tìm các đoạn có toạ độ GẦN NHẤT
        │
        ▼
 ⑤ Trả về danh sách, sắp xếp từ khớp nhất xuống:
    • Nằm ở file nào       (source_file)
    • Mức độ khớp          (score)
    • Đoạn trích xem trước (excerpt — NGUYÊN VĂN, không do AI bịa)
```

> *"Vì sao tìm được 'ngày phép năm' khi hỏi 'nghỉ phép'? Vì hệ thống so **ý nghĩa**, không so mặt chữ. Đó là giá trị của bộ não AI."*

## 4.3. Nguyên tắc thiết kế — nói ngắn gọn cho khách

> *"Mỗi bộ phận làm **đúng một việc** và không dẫm chân nhau. Nhờ vậy:"*
> - Cần chạy nhanh hơn → **thêm công nhân**, không phải viết lại.
> - Muốn đổi kho lưu trữ hay nâng cấp AI → **sửa một chỗ**, phần còn lại nguyên vẹn.
> - Một bộ phận lỗi → **không kéo sập** cả hệ thống.

---

# PHẦN V — CÁC LUỒNG SẼ DEMO & KIỂM THỬ

> **Cách đọc bảng dưới:** mỗi luồng là một "màn" trong buổi demo. Cột *Chứng minh điều gì* là thông điệp anh/chị cần nhớ.

## 5.1. Tổng quan các luồng

| # | Luồng demo | Thời lượng | Chứng minh điều gì | Chạy bằng |
|---|---|---|---|---|
| 0 | Khởi động & Sức khoẻ | 1' | Cài trong 1 lệnh, hệ thống tự báo sẵn sàng | `test_health.sh` |
| 1 | Xem trước bóc tách file | 2' | Đọc được PDF/Word/CSV/ảnh scan | `/ingest/preview` |
| 2 | Chạy thử (dry-run) | 2' | Xem trước hậu quả, **không rủi ro** | `/ingest/run?dry_run=true` |
| 3 | Nạp thật + Chống bấm trùng | 3' | Trả lời tức thì, xử lý nền, tự bảo vệ | `test_e2e_async.sh` |
| 4 | Chống trùng & Cập nhật | 4' | Kho luôn sạch, luôn bản mới nhất | `test_incremental_e2e.sh` |
| 5 | Tìm kiếm ngữ nghĩa | 3' | **Giá trị cuối cùng** khách nhận được | `test_search.sh` |
| 6 | Sự cố & Phục hồi | 3' | Hỏng không mất dữ liệu, bấm là chạy lại | `test_retry.sh` |
| 7 | Camera giám sát | 2' | Vận hành nhìn thấy mọi thứ | Flower `:5555` |
| 8 | *(Nâng cao)* Chịu lỗi | 3' | Tự phục hồi khi AI sập | `test_hardening_e2e.sh` |

**Gợi ý chọn màn theo thời lượng:**
- **Demo 15 phút (khách bận):** luồng 0 → 2 → 3 → 5 → 7
- **Demo 30 phút (đầy đủ):** thêm luồng 1, 4, 6
- **Demo cho đội kỹ thuật:** thêm luồng 8

---

## 5.2. Chi tiết từng luồng

### ▶️ Luồng 0 — Khởi động & Kiểm tra sức khoẻ

**Lời dẫn:**
> *"Toàn bộ hệ thống — 6 dịch vụ — khởi động bằng **đúng một lệnh**. Không cài đặt lằng nhằng, chạy giống hệt nhau trên mọi máy."*

```bash
docker compose up --build -d      # chuẩn bị TRƯỚC khi khách vào phòng
bash scripts/test_health.sh
```

**Sẽ thấy:** `/health` báo còn sống, `/ready` báo đã sẵn sàng phục vụ.

> *"`/ready` không chỉ nói 'tôi còn sống' — nó kiểm tra thật xem kho lưu trữ và AI đã sẵn sàng chưa. Đây là thứ giúp vận hành phát hiện sự cố **trước khi** người dùng phàn nàn."*

---

### ▶️ Luồng 1 — Xem trước khả năng bóc tách file

**Lời dẫn:**
> *"Trước khi nạp, ta xem hệ thống 'đọc' được gì từ tài liệu — không tốn tài nguyên, không ghi gì cả."*

```bash
curl -s http://localhost:8000/ingest/preview                       # liệt kê file
curl -s 'http://localhost:8000/ingest/preview?source=test_rules.csv'   # xem 1 file
```

**Chứng minh:** đọc được cả PDF, Word, CSV, và **ảnh scan** (tự bật OCR).

> 💡 *Mẹo demo ấn tượng:* đưa một **ảnh chụp bằng điện thoại** có chữ tiếng Việt vào `data/inbox/` rồi preview — khách thường rất bất ngờ.

---

### ▶️ Luồng 2 — Chạy thử (Dry-run): xem trước, không rủi ro

**Lời dẫn:**
> *"Sắp nạp 500 file mà không chắc chuyện gì xảy ra? Bấm chạy thử. Hệ thống tính toán đầy đủ nhưng **không ghi gì vào kho**, rồi báo trước kết quả."*

```bash
# 1) Đếm số dữ liệu trong kho TRƯỚC
curl -s -X POST http://localhost:6333/collections/documents/points/count \
  -H 'Content-Type: application/json' -d '{"exact":true}'

# 2) Chạy thử
curl -s -X POST 'http://localhost:8000/ingest/run?dry_run=true' | python3 -m json.tool

# 3) Đếm lại SAU → PHẢI GIỐNG HỆT bước 1
curl -s -X POST http://localhost:6333/collections/documents/points/count \
  -H 'Content-Type: application/json' -d '{"exact":true}'
```

**Đọc kết quả cho khách nghe:**

| Trường | Nói với khách là |
|---|---|
| `files_new` | "Sẽ nạp mới bao nhiêu file" |
| `files_skipped_duplicate` | "Bao nhiêu file trùng, sẽ bỏ qua" |
| `files_to_update` | "Bao nhiêu file đã sửa, sẽ cập nhật" |
| `estimated_chunks` | "Sẽ tạo bao nhiêu mẩu dữ liệu" |
| `vectors_to_create` / `vectors_to_delete` | "Thêm bao nhiêu / xoá bao nhiêu" |
| `dry_run: true` | "Xác nhận: mới chỉ là ước tính" |

> **Câu chốt:** *"Con số đếm trước và sau **y hệt nhau** — chứng minh chạy thử tuyệt đối không đụng vào dữ liệu thật."*

---

### ▶️ Luồng 3 — Nạp thật + Chống bấm trùng ⭐ *(màn quan trọng nhất)*

**Lời dẫn:**
> *"Bây giờ nạp thật. Anh/chị để ý **tốc độ phản hồi**."*

```bash
bash scripts/test_e2e_async.sh     # tự động: nạp → chờ → báo kết quả
```

**Hoặc làm thủ công để khách thấy rõ từng bước:**

```bash
# 1) Nạp — trả về NGAY
curl -X POST http://localhost:8000/ingest/run
#    → {"job_id": "abc-123", "status": "queued"}     ⏱️ chưa tới nửa giây

# 2) BẤM LẠI LẦN NỮA ngay lập tức  ← màn ăn tiền!
curl -X POST http://localhost:8000/ingest/run
#    → 409 Conflict: "A job is already running for this folder."

# 3) Hỏi tiến độ (chạy lại vài lần)
curl -s http://localhost:8000/jobs/abc-123 | python3 -m json.tool
#    → status đổi dần: queued → running → succeeded
```

**Ba thông điệp cần nói:**
1. *"Trả lời dưới nửa giây dù có bao nhiêu file — người dùng được giải phóng ngay."*
2. *"Hai người cùng bấm nút? Hệ thống **tự chặn** lần thứ hai. Không cần ai canh chừng."*
3. *"Trạng thái đi **một chiều**: đã xong là xong, không bao giờ nhảy ngược — số liệu luôn đáng tin."*

---

### ▶️ Luồng 4 — Chống trùng lặp & Cập nhật thông minh ⭐

**Lời dẫn:**
> *"Đây là màn chứng minh kho dữ liệu **luôn sạch**. Chúng tôi chạy 3 kịch bản liên tiếp trên cùng một file."*

```bash
bash scripts/test_incremental_e2e.sh
```

**Script tự chạy 3 kịch bản — thuyết minh khi từng kịch bản hiện ra:**

| Kịch bản | Làm gì | Kết quả mong đợi | Nói với khách |
|---|---|---|---|
| **1. Nạp lần đầu** | File mới | `docs_processed = 1`, kho **+1** | *"File mới → nạp bình thường."* |
| **2. Nạp lại y hệt** | Không đổi gì | `docs_skipped = 1`, kho **không đổi** | *"Trùng → tự bỏ qua. Nạp 3 lần cũng chỉ có 1 bản — không rác."* |
| **3. Sửa nội dung file** | Đổi nội dung | `docs_updated = 1`, bản cũ **bị xoá** | *"Sửa file → tự xoá bản cũ, nạp bản mới. Không bao giờ lẫn cũ–mới."* |

> **Câu chốt mạnh:**
> *"Nhiều hệ thống nạp lại là **nhân đôi dữ liệu** — dùng vài tháng là kho đầy rác và AI trả lời sai. Hệ thống này dùng 'dấu vân tay' theo nội dung nên tuyệt đối không bị."*

---

### ▶️ Luồng 5 — Tìm kiếm ngữ nghĩa ⭐ *(giá trị cuối cùng)*

**Lời dẫn:**
> *"Và đây là thứ khách hàng thật sự trả tiền để có: hỏi một câu, ra đúng thông tin."*

```bash
# Giao diện đẹp, có thanh đo độ liên quan — KHUYÊN DÙNG khi demo
bash scripts/test_search.sh "công ty làm về lĩnh vực gì" 3
```

**Sẽ thấy:** kết quả sắp xếp từ khớp nhất xuống, kèm **thanh màu** đo độ liên quan (xanh = rất liên quan, vàng = liên quan, đỏ = ít liên quan) và đoạn trích tiếng Việt có dấu.

**Hai thông điệp then chốt:**
1. *"Đoạn trích là **văn bản thật trong tài liệu**, không phải câu do AI sinh ra → **không có chuyện bịa thông tin**. Người dùng luôn kiểm chứng được nguồn."*
2. *"Mỗi kết quả đều chỉ rõ **nằm ở file nào** → mở ra đọc nguyên văn được ngay."*

> ⚠️ **Lưu ý cho người chạy demo:** nếu dùng `curl` trực tiếp, **bắt buộc** dùng `-G --data-urlencode` khi câu hỏi có dấu cách/tiếng Việt:
> ```bash
> curl -s -G 'http://localhost:8000/search' \
>   --data-urlencode 'q=chính sách nghỉ phép' --data-urlencode 'top_k=3' | python3 -m json.tool
> ```

**Demo xử lý tình huống biên (nếu khách hỏi vặn):**
- Kho rỗng → trả về mảng rỗng `[]` kèm gợi ý, **không văng lỗi**.
- Xin quá nhiều kết quả (`top_k > 20`) → báo lỗi rõ ràng, **không làm sập hệ thống**.

---

### ▶️ Luồng 6 — Sự cố & Phục hồi

**Lời dẫn:**
> *"Không hệ thống nào chạy hoàn hảo mãi. Điều quan trọng là **khi hỏng thì sao**. Chúng tôi sẽ **cố tình phá** hệ thống ngay trước mặt anh/chị."*

```bash
bash scripts/test_retry.sh
```

**Script tự diễn kịch bản:**
1. **Tắt AI (Ollama)** — giả lập sự cố thật.
2. **Nạp tài liệu** → job báo `failed`, kèm **lý do rõ ràng** trong `error_message`.
3. **Bật lại AI.**
4. **Bấm chạy lại** → tạo mã việc mới, xử lý thành công.

**Thông điệp:**
> *"Ba điều đáng chú ý: (1) Hỏng thì **báo rõ lý do**, không im lặng. (2) Chạy lại tạo **mã việc mới**, giữ nguyên lịch sử cũ để truy vết — không xoá dấu vết. (3) **Một file lỗi không làm sập cả lô** — các file còn lại vẫn xong bình thường."*

---

### ▶️ Luồng 7 — Camera giám sát (Flower)

**Lời dẫn:**
> *"Phần này dành cho bộ phận vận hành."*

```
Mở trình duyệt: http://localhost:5555
```

**Chỉ cho khách xem trên màn hình:**

| Nhìn vào đâu | Nói gì |
|---|---|
| **Workers** | *"Bao nhiêu công nhân đang hoạt động. Cần nhanh hơn → thêm công nhân."* |
| **Queue / Tasks** | *"Hàng đợi còn bao nhiêu việc — biết ngay hệ thống có quá tải không."* |
| **Task history** | *"Lịch sử: việc nào xong, việc nào lỗi, việc nào đã thử lại."* |
| **Click vào 1 task lỗi** | *"Bấm vào là thấy **nguyên nhân chi tiết**. Không còn cảnh 'hệ thống chạy ngầm mà không ai biết nó làm gì'."* |

---

### ▶️ Luồng 8 — *(Nâng cao)* Chịu lỗi & Tự phục hồi

> **Chỉ demo khi có người kỹ thuật trong phòng.** Bốn kịch bản chạy tự động:

```bash
bash scripts/test_hardening_e2e.sh
```

| Kịch bản | Ý nghĩa với khách |
|---|---|
| Cấu hình sai → **chặn ngay từ đầu** | *"Nhập thông số vô lý, hệ thống từ chối khởi động thay vì chạy sai âm thầm."* |
| Tối ưu kho tự động | *"Kho tự tạo chỉ mục để tìm kiếm nhanh — không cần chỉnh tay."* |
| Truy vết log theo mã | *"Mỗi yêu cầu có mã riêng, lần ngược được toàn bộ hành trình."* |
| **AI sập → tự thử lại** | *"AI trục trặc tạm thời, hệ thống tự kiên nhẫn thử lại và tự phục hồi."* |

---

### ▶️ Luồng bao trùm — Kiểm thử hợp đồng (chạy trước buổi demo)

> *"Một lệnh chạy trọn vòng đời: nạp → chờ xong → tìm kiếm → khẳng định có kết quả."*

```bash
bash scripts/test_ingest.sh
```

**Dùng để:** kiểm tra "đèn xanh" **trước khi khách vào phòng**. Xanh là an tâm demo, đỏ là phải sửa trước.

---

# PHẦN VI — CHỐT LẠI

## 6.1. Năm điều khách cần nhớ

1. **Nạp mọi loại tài liệu** — kể cả ảnh scan tiếng Việt — bằng một lệnh.
2. **Trả lời tức thì, xử lý nền** — không ai phải ngồi chờ.
3. **Kho luôn sạch** — tự chống trùng, tự cập nhật bản mới.
4. **Tìm theo ý nghĩa, có trích dẫn** — không bịa thông tin.
5. **Dữ liệu ở lại trong nhà** — AI và kho đều chạy nội bộ.

## 6.2. Câu kết

> *"Đây mới là **nền móng** — phần khó và quan trọng nhất. Trên nền này, bước tiếp theo chúng ta có thể xây một trợ lý Hỏi–Đáp AI hoàn chỉnh cho toàn công ty, và nó sẽ trả lời chính xác **vì dữ liệu bên dưới đã sạch**."*

---

# ✅ CHECKLIST TRƯỚC BUỔI DEMO

- [ ] `docker compose up --build -d` đã chạy, đợi 1–2 phút cho tất cả "healthy".
- [ ] `bash scripts/test_health.sh` → xanh.
- [ ] `bash scripts/test_ingest.sh` → xanh *(kiểm tra trọn luồng)*.
- [ ] Đã bỏ file mẫu đa dạng vào `data/inbox/`: 1 PDF, 1 Word, 1 CSV, **1 ảnh chụp có chữ** *(gây ấn tượng nhất)*.
- [ ] Chuẩn bị sẵn 2–3 câu hỏi tiếng Việt **khớp nội dung file mẫu** (thử trước để chắc ra kết quả đẹp).
- [ ] Mở sẵn tab trình duyệt `http://localhost:5555` (Flower).
- [ ] **Không chạy `test_incremental_e2e.sh` hay `test_retry.sh` song song** với người khác — chúng dọn dẹp dữ liệu và tắt/bật service.

---

# 🚧 GIỚI HẠN HIỆN TẠI CỦA HỆ THỐNG

> **Cách dùng phần này:**
> - **Mục 1** — có thể **nói thẳng với khách**. Chủ động nêu giới hạn kèm lộ trình tạo cảm giác chuyên nghiệp và đáng tin, tốt hơn nhiều so với để khách tự phát hiện.
> - **Mục 2, 3, 4** — **CHỈ NỘI BỘ. Không đọc cho khách.** Đây là backlog kỹ thuật.
>
> *(Danh sách này được đối chiếu trực tiếp với mã nguồn, không phải phỏng đoán.)*

---

## 1. Giới hạn về phạm vi — nói được với khách

> *Cách mở lời:* *"Phiên bản này là **nền móng ingestion** — chúng tôi làm chắc phần khó nhất trước. Sau đây là những gì **chưa** có trong phiên bản này và lộ trình bổ sung."*

| # | Chưa có | Hiện tại thay thế bằng | Lộ trình |
|---|---|---|---|
| 1 | **Chưa sinh câu trả lời bằng AI** — hệ thống *tìm và trích dẫn*, chưa tự viết câu trả lời | Trả về đoạn văn bản gốc + tên file + độ khớp | Sprint sau: ghép LLM sinh câu trả lời có trích dẫn |
| 2 | **Chưa có giao diện web** | Gọi qua API / script terminal | Cần thống nhất phạm vi UI với khách |
| 3 | **Chưa upload file qua API** — phải đặt file vào thư mục được mount | Thư mục `data/inbox/` (map ổ đĩa mạng được) | Bổ sung `POST /ingest/upload` |
| 4 | **Chỉ nạp được 1 thư mục cố định** | Cấu hình qua `INGEST_FOLDER` | Cho phép truyền đường dẫn / chọn file |
| 5 | **Định dạng hỗ trợ**: TXT, MD, PDF, DOCX, CSV, ảnh | Đủ cho phần lớn tài liệu văn phòng | Chưa có XLSX, PPTX, HTML, email |
| 6 | **Xoá file khỏi thư mục thì dữ liệu cũ vẫn còn trong kho** | Phải xoá thủ công | Bổ sung cơ chế dọn dữ liệu mồ côi |
| 7 | **Lịch sử công việc chỉ giữ 24 giờ** | Đủ để theo dõi vận hành hằng ngày | Cần DB riêng nếu muốn lưu lâu dài |

> ⚠️ **Nếu khách hỏi "theo dõi tiến độ real-time được không?"** — trả lời trung thực: hiện chỉ thấy **trạng thái** (đang chờ / đang chạy / xong), **chưa có % hoàn thành**. Các con số (đã xử lý, bỏ qua, cập nhật) chỉ hiện **khi job kết thúc**. Muốn xem chi tiết từng file đang chạy thì nhìn Flower.

---

## 2. Nợ kỹ thuật — 🔴 ƯU TIÊN CAO *(nội bộ)*

| # | Vấn đề | Bằng chứng | Hệ quả |
|---|---|---|---|
| 1 | **Chống trùng chỉ hoạt động khi TRÙNG TÊN FILE.** Hai file **khác tên nhưng cùng nội dung** vẫn bị nạp **2 lần** → vector trùng lặp. | [ingest_pipeline.py:41](src/app/services/ingest_pipeline.py#L41) tra cứu bằng `find_by_source(source)` — tức theo **tên file**, rồi mới so `content_hash`. Không hề có đường tra cứu chéo theo hash. | **Lệch với yêu cầu Sprint 2** ("hash trùng → skip"). Unit test chứng minh 2 file khác tên cho cùng hash — nhưng pipeline **không dùng** hash đó để tra chéo. Hash chỉ dùng để phát hiện *file cùng tên đã đổi nội dung*. |
| 2 | **Retry không lấy folder lock.** | [routes/jobs.py](src/app/api/routes/jobs.py) `retry_job()` gọi thẳng `send_task` mà không `acquire_folder_lock` — trong khi `/ingest/run` có. | Retry chạy **song song** với job khác trên cùng thư mục → xử lý trùng, số liệu sai. Phá vỡ chính đảm bảo mà Folder Lock sinh ra. |
| 3 | **Nạp toàn bộ nội dung file vào RAM rồi gửi qua Celery message.** | [tasks/ingest.py](src/app/tasks/ingest.py) `reader.read_all()` đọc hết → `file_dict["content"]` đưa cả nội dung vào message. | Thư mục lớn → **tràn bộ nhớ** + message Redis khổng lồ. Trớ trêu: `identity_service` đọc 8KB/lần rất cẩn thận để tránh OOM, nhưng ngay sau đó toàn bộ nội dung vẫn bị nạp hết vào RAM. |
| 4 | **Hai nguồn sự thật cho trạng thái job.** | `services/job_manager.py` (state machine, **chỉ `tests/test_job_manager.py` dùng**) vs `core/job_store.py` (luồng thật). | Sửa một bên quên bên kia. Nên hợp nhất trước khi sprint sau chồng code lên. |

---

## 3. Nợ kỹ thuật — 🟡 ƯU TIÊN TRUNG BÌNH *(nội bộ)*

| # | Vấn đề | Chi tiết |
|---|---|---|
| 5 | **Đọc + parse + OCR lại TOÀN BỘ file mỗi lần chạy** | `read_all()` parse hết rồi mới kiểm tra hash để skip. File ảnh bị **OCR lại từ đầu** mỗi lần ingest dù sẽ bị bỏ qua → rất chậm. Nên check hash **trước khi** parse. |
| 6 | **Parse chạy tuần tự, không song song** | Master task parse hết mới fan-out. Chỉ khâu embedding được song song hoá. Nút cổ chai nằm ở parse/OCR. |
| 7 | **Retry chạy lại cả thư mục**, không chỉ file lỗi | Lãng phí khi 1/200 file hỏng. |
| 8 | **`list_jobs` quét toàn bộ Redis rồi lọc/phân trang trong Python** | [job_store.py](src/app/core/job_store.py) `scan_iter("job:*")` + `HGETALL` từng job + sort in-memory. Chậm dần khi job nhiều. |
| 9 | **Folder lock TTL 6 giờ** | Worker crash mà không release → thư mục **bị khoá tới 6 tiếng**, không ingest được. Cần cơ chế gỡ khoá thủ công. |
| 10 | **Không có tiến độ tăng dần** | `create_job` set counters = 0, chỉ `finalize_job` mới ghi số thật. Lúc `running` mọi counter đều 0. |
| 11 | **Code chết** | `services/tasks.py` không module nào import. `scripts/test_rag.sh` gọi `POST /rag/ask` — **endpoint không tồn tại**. |

---

## 4. Chất lượng AI & Bảo mật *(nội bộ)*

### 4.1. Chất lượng tìm kiếm

| # | Vấn đề | Chi tiết |
|---|---|---|
| 12 | 🔴 **Dùng model sinh văn bản để tạo embedding** | [embedding_service.py](src/app/services/embedding_service.py) gọi `/api/embeddings` với `settings.model_name` = **`llama3.2`** — đây là model **chat**, không phải model embedding chuyên dụng. **Đây là đòn bẩy chất lượng lớn nhất hiện có:** đổi sang `nomic-embed-text` hoặc `bge-m3` (đa ngôn ngữ, mạnh tiếng Việt) sẽ cải thiện độ chính xác rõ rệt, đồng thời vector nhẹ hơn nhiều (3072 → 768/1024 chiều) → nhanh và tốn ít RAM hơn. ⚠️ Đổi model thì **phải ingest lại toàn bộ** và sửa `VECTOR_SIZE`. |
| 13 | Chunking cắt cứng theo số ký tự (500/50) | Không theo ngữ nghĩa → có thể cắt ngang ý. |
| 14 | Chưa có reranking | Kết quả top-k chưa được xếp lại bằng cross-encoder. |
| 15 | Chưa có hybrid search | Thuần vector; kết hợp thêm từ khoá (BM25) sẽ tốt hơn với mã sản phẩm, số hợp đồng, tên riêng. |
| 16 | OCR "ảo giác" trên ảnh không phải tài liệu | Ảnh phong cảnh/chân dung → sinh ký tự rác. Cần lọc theo độ tin cậy OCR. |
| 17 | Dùng endpoint Ollama cũ | `/api/embeddings` đã bị thay bằng `/api/embed`. |

### 4.2. Bảo mật & Vận hành

| # | Vấn đề | Mức độ |
|---|---|---|
| 18 | 🔴 **API không có xác thực** — ai truy cập được cổng 8000 đều ingest/search được | Bắt buộc xử lý **trước khi lên production** |
| 19 | 🔴 **Redis không đặt mật khẩu**, cổng 6379 mở ra host | Ai vào được host là đọc/sửa được hàng đợi |
| 20 | 🟡 Flower dùng mật khẩu mặc định `admin:admin123` | Có giảm nhẹ nhờ chỉ bind `127.0.0.1` |
| 21 | 🟡 Chưa có HTTPS | Cần đặt sau reverse proxy |
| 22 | 🟡 **Bắt buộc GPU NVIDIA** | `docker-compose.yml` reserve `driver: nvidia`. Máy không có GPU sẽ **không khởi động được** — cần chuẩn bị trước nếu demo trên máy khách |
| 23 | 🟢 Mặc định chỉ 1 worker | Mở rộng bằng `docker compose up --scale worker=N` |

### 4.3. Sai lệch nhỏ so với đặc tả

| # | Đặc tả yêu cầu | Thực tế |
|---|---|---|
| 24 | `top_k > 20` → HTTP 400 | Trả **422** (FastAPI validate `Query(le=20)`). Vẫn chặn đúng, chỉ khác mã lỗi. |
| 25 | Kho rỗng → `[]` **kèm message gợi ý** `POST /ingest/run` | Chỉ trả `[]`, **không có message** — vì `response_model` là `list[SearchResultItem]` nên không chứa được trường message. |

---

## 5. Đề xuất thứ tự xử lý

| Ưu tiên | Việc | Lý do |
|---|---|---|
| **1** | Đổi sang model embedding chuyên dụng (#12) | Đòn bẩy chất lượng lớn nhất, ảnh hưởng trực tiếp thứ khách cảm nhận được |
| **2** | Retry lấy folder lock (#2) | Lỗi đúng nghĩa, phá vỡ đảm bảo đã hứa |
| **3** | Dedup chéo theo content_hash (#1) | Lệch với yêu cầu Sprint 2 |
| **4** | Thêm xác thực API + mật khẩu Redis (#18, #19) | Chặn cửa trước khi lên production |
| **5** | Check hash trước khi parse (#5) + streaming file (#3) | Cần trước khi gặp dữ liệu thật quy mô lớn |
| **6** | Dọn code chết + hợp nhất job state (#4, #11) | Càng để lâu càng đắt |

---

# ⚠️ GHI CHÚ CHO ĐỘI KỸ THUẬT

| Vấn đề | Chi tiết |
|---|---|
| **`scripts/test_rag.sh` đã lỗi thời** | Script gọi `POST /rag/ask` — endpoint này **không tồn tại** trong mã nguồn hiện tại (chỉ có `/health`, `/health/detailed`, `/ready`, `/ingest/*`, `/jobs/*`, `/search`). **Không dùng script này khi demo** — nó sẽ báo lỗi trước mặt khách. Cần xoá hoặc cập nhật lại. |
| **Script có tác dụng phụ** | `test_incremental_e2e.sh` (di chuyển file + xoá vector), `test_retry.sh` (tắt/bật Ollama), `test_hardening_e2e.sh` (đổi cấu hình). Chỉ chạy khi **một mình**, và để chúng chạy xong phần dọn dẹp. |
| **Folder Lock** | Chỉ 1 job/thư mục tại một thời điểm. Nếu gặp `409` ngoài ý muốn, đợi job hiện tại xong rồi thử lại. |
| **Tìm kiếm bằng curl** | Luôn dùng `-G --data-urlencode` với truy vấn tiếng Việt, nếu không sẽ trả rỗng do lỗi mã hoá URL. |


# --- Source: ingestion_pipeline.md ---

# Kiến Trúc Event-Driven Multi-Source Ingestion Pipeline (5 Nguồn Nạp, Stream-Native, Async & Self-Healing)

Tài liệu này mô tả chi tiết kiến trúc nạp dữ liệu bất đồng bộ hướng sự kiện (**Event-Driven Streaming Ingestion Pipeline**) theo hiện trạng triển khai thực tế (**As-Built Architecture**) cho toàn bộ **5 nguồn nạp dữ liệu** của hệ thống: **Local File Upload**, **Google Drive Storage**, **Telegram Bot**, **Email Inbox (IMAP IDLE)**, và **AWS S3 / LocalStack**.

Hệ thống kết hợp cơ chế phát hiện sự kiện thời gian thực (**Real-Time Webhook / IMAP IDLE / SQS / Linux Inotify**), xử lý song song bất đồng bộ (`asyncio.Semaphore`), nhận diện và chuẩn hóa tiêu đề động (`HeadingService`), khử trùng lặp xuyên nguồn (`Cross-Source Alias Deduplication`), tạo biểu diễn vector lai (**Dense 768d + Sparse BM25** cho Hybrid Search), và cơ chế tự động đối chiếu/phục hồi (**Reconciliation Loop**).

---

## 1. Tổng Quan Kiến Trúc & Sơ Đồ Mermaid

Hệ thống điều phối luồng dữ liệu từ 5 nguồn độc lập vào **Qdrant Vector DB** và **Redis State Store** thông qua hàng đợi sự kiện trung tâm **Apache Kafka (KRaft mode)**:

```mermaid
flowchart TD
    subgraph Ingestion_Sources["1. Các Nguồn Nạp Dữ Liệu (5 Multi-Source Ingestion)"]
        S1["1. Local Upload<br/>(POST /ingest/upload → data/inbox/manual/)"]
        S2["2. Google Drive<br/>(Drive API Webhook / rclone lsjson diff)"]
        S3["3. Telegram Bot<br/>(Bot API Webhook/Polling → data/telegram/)"]
        S4["4. Email Inbox<br/>(IMAP IDLE Socket → data/email/)"]
        S5["5. AWS S3 / LocalStack<br/>(S3 Event Notification → SQS -> data/s3/)"]
    end

    subgraph Producers_And_Bridge["2. Tầng Phát Hiện & Phát Sự Kiện (Watchers & Webhooks)"]
        P1["fpt-file-watcher<br/>(Linux Inotify Watchdog)"]
        P2["GDriveWatchService / Webhook Receiver<br/>(fpt-webhook-receiver + cloudflared)"]
        P3["TelegramWatchService<br/>(trong fpt-scheduler)"]
        P4["EmailWatchService<br/>(trong fpt-scheduler)"]
        P5["S3WatchService<br/>(trong fpt-scheduler)"]
    end

    subgraph Kafka_Event_Bus["3. Tầng Hàng Đợi Sự Kiện (Apache Kafka — KRaft Mode)"]
        K1["Topic: 'document-file-events'<br/>(prefix: manual/, gdrive/, telegram/, email/, s3/)"]
        K3["Topic DLQ: 'document-file-dlq'<br/>(Dead Letter Queue cho file lỗi không thể phục hồi)"]
    end

    subgraph State_And_Cache["4. Tầng Điều Phối & Cache (Redis State Store)"]
        R1[("Redis Job & Task Store<br/>job:xxxx, job_files:xxxx")]
        R2[("Redis Dedup & In-Flight Locks<br/>gdrive:seen, gdrive:in_flight, email:seen...")]
    end

    subgraph Worker_Layer["5. Tầng Thực Thi Nạp Dữ Liệu Song Song (fpt-ingest-worker)"]
        W1["Kafka Consumer Batch Puller<br/>(aiokafka — enable_auto_commit=False)"]
        W2["Asyncio Semaphore Guard (N=4)<br/>(Xử lý đồng thời 4 file song song)"]
        W3["Cross-Source Alias Deduplication<br/>(Kiểm tra hash trùng lặp / tạo source alias)"]
        W4["Parser & Dynamic Heading Normalization<br/>(OCR vie+eng + HeadingService JSON Rules)"]
        W5["Multi-Strategy Chunker<br/>(Gắn metadata section_title từ # Heading)"]
    end

    subgraph AI_Vector_Store["6. Tầng AI & Hybrid Vector Database"]
        E1["Ollama Dense Embedder<br/>(nomic-embed-text 768d micro-batch)"]
        E2["Sparse BM25 Encoder<br/>(Thuần Python IDF BM25 cho Hybrid Search RRF)"]
        Q1[("Qdrant Vector Database<br/>Collection: 'documents' — HNSW Cosine + Sparse Index")]
    end

    %% Luồng phát sự kiện
    S1 --> P1
    S2 --> P2
    S3 --> P3
    S4 --> P4
    S5 --> P5

    P1 -- "manual/..." --> K1
    P2 -- "gdrive/..." --> K1
    P3 -- "telegram/..." --> K1
    P4 -- "email/..." --> K1
    P5 -- "s3/..." --> K1

    %% Processing
    K1 --> W1
    W1 --> W2
    W2 --> W3
    W3 -- "File mới / Cập nhật" --> W4
    W3 -. "Trùng content_hash (khác nguồn)" .-> Q1
    W4 --> W5
    W5 --> E1 & E2
    E1 & E2 --> Q1

    %% State & Commit
    W2 -- "Cập nhật trạng thái Job & lock" --> R1 & R2
    W1 -- "Commit Offset Thủ Công (Batch Safe)" --> K1
    W2 -. "Lỗi vĩnh viễn / Corrupt" .-> K3
```

---

## 2. Chi Tiết 5 Luồng Nạp Dữ Liệu (Detailed Ingestion Flows)

Hệ thống lưu trữ vật lý được thiết kế theo kiến trúc **Clean Architecture** với 5 thư mục con song song trong `data/` (`data/inbox/`, `data/gdrive/`, `data/telegram/`, `data/email/`, `data/s3/`), bảo đảm không chồng lấp hay xung đột sự kiện giám sát.

### 2.1 Luồng 1: Direct File Upload (Manual Upload)
- **Đường đi dữ liệu:** Người dùng hoặc ứng dụng gọi API `POST /ingest/upload` $\rightarrow$ Tệp tin được ghi trực tiếp vào `data/inbox/manual/` $\rightarrow$ Service `fpt-file-watcher` (giám sát Inotify thời gian thực) phát hiện sự kiện tạo mới/chỉnh sửa và phát `FileIngestEvent` với prefix `manual/` vào topic `document-file-events`.
- **Đặc điểm xử lý:** Tệp tin nằm trên đĩa cục bộ, Worker xử lý tức thì với hỗ trợ đa định dạng (`.pdf`, `.docx`, `.pptx`, `.txt`, `.md`).

### 2.2 Luồng 2: Google Drive Ingestion (Drive Sync & Real-Time Webhook)
- **Đường đi dữ liệu (2 cơ chế hoạt động song song):**
  - **Real-Time Push Notification (Chính):** Service `fpt-webhook-receiver` (`/webhooks/gdrive`) thông qua Cloudflare Tunnel nhận thông điệp Push từ Google ngay khi có sự kiện tạo/sửa/xóa tệp tin trên Drive $\rightarrow$ Phát sự kiện `gdrive/...` vào Kafka chỉ sau vài giây.
  - **Reconciliation Polling (Lưới an toàn):** `GDriveWatchService` (trong `fpt-scheduler`) định kỳ chạy lệnh `rclone lsjson` lấy bảng băm MD5 toàn bộ thư mục, đối chiếu diff với Redis (`gdrive:seen`) và Qdrant DB để phát bù các sự kiện bị lỡ.
- **Khóa chống lặp & Stream Mode:**
  - Ngay khi phát sự kiện, hệ thống đặt khóa Redis `gdrive:in_flight:{rel_path}` (TTL 1 giờ) để ngăn các chu kỳ quét tiếp theo phát lặp lại file đang xử lý.
  - Hỗ trợ `GDRIVE_STREAM_MODE=true`: Chỉ tải tạm từng file về đĩa ephemeral (`data/tmp_ingest/`), bóc tách, nhúng vector và **xóa ngay file tạm sau khi hoàn tất**, không mirror toàn bộ dung lượng Drive về máy chủ.

### 2.3 Luồng 3: Email Ingestion (Gmail / Yahoo IMAP IDLE)
- **Đường đi dữ liệu:** `EmailWatchService` (trong `fpt-scheduler`) duy trì kết nối **IMAP IDLE TCP Socket** (hoặc Polling dự phòng) tới máy chủ thư điện tử.
- Khi có email mới chứa tệp tin đính kèm hợp lệ, dịch vụ tự động tải file vào `data/email/<uid>/<filename>`, chuẩn hóa tên tệp và phát sự kiện `email/<uid>/...` vào Kafka.
- Khóa Redis `email:seen` ghi nhận UID các thư đã nạp để bảo đảm không xử lý lại khi kết nối lại socket.

### 2.4 Luồng 4: Telegram Bot Ingestion
- **Đường đi dữ liệu:** `TelegramWatchService` (chạy long-polling trong `fpt-scheduler` hoặc Webhook) tiếp nhận tệp tin do người dùng hoặc nhóm chat gửi qua Bot Telegram.
- Tệp tin được lưu tại `data/telegram/<chat_id>/<file_name>`, sự kiện `telegram/<chat_id>/...` được gửi vào Kafka.
- **Tương tác hai chiều:** Sau khi `IngestWorker` xử lý thành công và nạp vào Qdrant, hệ thống chủ động gọi Telegram SendMessage API thông báo kết quả cho người dùng ngay trong ô chat.

### 2.5 Luồng 5: AWS S3 / LocalStack Ingestion (Real-Time SQS Event)
- **Đường đi dữ liệu:** `S3WatchService` lắng nghe hàng đợi SQS (`s3-ingest-queue`). Khi có tệp tin mới trên S3 Bucket (`fpt-document-inbox`), thông điệp S3 Event Notification lập tức được đẩy vào SQS.
- Dịch vụ nhận thông điệp, tải tệp về `data/s3/` (hoặc Stream mode) và phát sự kiện `s3/...` vào Kafka.
- Hỗ trợ hoàn toàn môi trường giả lập **LocalStack** cho kiểm thử local mà không tốn chi phí cloud.

---

## 3. Nguyên Lý Kỹ Thuật & Thiết Kế Kiến Trúc (Core Engineering Principles)

### 3.1 Khử Trùng Lặp Xuyên Nguồn & Bí Danh Nguồn (Cross-Source Alias Deduplication)
Hệ thống tính toán mã băm MD5/SHA256 (`content_hash`) cho mọi tài liệu trước khi bóc tách. Tại tầng `process_document_file`, cơ chế khử trùng kép được kích hoạt:
1. **Trùng cùng nguồn (`source` + `content_hash`):** Tệp tin không có sự thay đổi nội dung $\rightarrow$ Trả về trạng thái `skipped_duplicate`.
2. **Trùng nội dung từ nguồn khác (`content_hash` trùng nhưng khác `source_file`):** Ví dụ một báo cáo được tải qua cả Telegram lẫn Google Drive. Hệ thống **không** chạy lại OCR hay tạo thêm vector trùng lặp trong Qdrant; thay vào đó gọi `qdrant_client.add_source_alias(content_hash, source)` để liên kết tên tệp mới vào bản ghi vector hiện có $\rightarrow$ Trả về trạng thái `skipped_duplicate_content`.

### 3.2 Nhận Diện Tiêu Đề Động & Chuẩn Hóa Cấu Trúc (`HeadingService`)
- Thay vì định nghĩa cứng biểu thức chính quy (regex) trong mã nguồn, hệ thống sử dụng module `HeadingService` đọc cấu hình từ khóa từ file JSON độc lập **`header_keywords.json`**:
  - `glued_prefixes`: Nhận diện và tách tiêu đề bị dính liền với đoạn văn trên cùng 1 dòng (vd: `Chương 1: Tổng quan...`, `Điều 5. Phạm vi...`).
  - `level1_keywords`, `level1_numbered_keywords`, `level1_prefixes`: Danh sách từ khóa cấp 1 (vd: `Bài tập lớn`, `Tài liệu tham khảo`, `Mục lục`, `Kính gửi`, `Quyết định`...).
  - Các cờ tắt/bật: `enable_roman_numerals`, `enable_numbered_headings`, `enable_letter_headings`.
- **Hot-Reload thời gian thực:** `HeadingService` tự động kiểm tra mtime của file `header_keywords.json` (cache bộ nhớ với ngưỡng kiểm tra đĩa 2 giây), cho phép thêm/xóa từ khóa tiêu đề và áp dụng lập tức cho tài liệu mới mà không cần khởi động lại container.
- Các dòng tiêu đề được chuẩn hóa về cú pháp Markdown (`#`, `##`, `###`) và được `Chunker` bóc tách đưa vào metadata `section_title`, giúp mô hình LLM hiểu chính xác bối cảnh phân cấp tài liệu.

### 3.3 Nhúng Vector Lai (Dense 768d + Sparse BM25 Hybrid Indexing)
Mỗi đoạn văn bản sau khi chia nhỏ (Chunking) được mã hóa thành 2 trường vector đồng thời trong cùng một điểm dữ liệu (`QdrantPoint`):
1. **Dense Vector (768 chiều):** Tạo bởi mô hình Ollama `nomic-embed-text` qua cơ chế xử lý lô (`embed_batch`), thu giữ bối cảnh ngữ nghĩa sâu.
2. **Sparse Vector (BM25 IDF):** Tính toán trực tiếp bằng module thuần Python `SparseEncoder` (không qua mạng), lưu trữ tần suất từ khóa chính xác.
- Sự kết hợp này cho phép tầng Tìm kiếm sử dụng thuật toán **Reciprocal Rank Fusion (RRF)**, vừa bắt đúng từ khóa chuyên ngành, vừa hiểu chính xác ngữ nghĩa câu hỏi.

### 3.4 Xử Lý Song Song Bất Đồng Bộ & Giới Hạn Concurrency
- **Asyncio Semaphore (N=4):** `IngestWorker` tiêu thụ tin nhắn từ Kafka theo lô (`consumer.getmany(max_records=4)`), điều phối thực thi song song qua `asyncio.Semaphore(settings.ingest_max_concurrency=4)`.
- **Ollama GPU & VRAM Budgeting:** Service `fpt-ollama` được tinh chỉnh (`OLLAMA_NUM_PARALLEL=1`, `OLLAMA_KEEP_ALIVE=30m`) bảo đảm không bị tràn VRAM khi chạy đồng thời với mô hình LLM trả lời chat, giữ hiệu năng nạp ổn định.

### 3.5 Cam Kết Lô Thủ Công (Manual Batch Commit) & Dead Letter Queue (DLQ)
- **At-Least-Once Commitment:** Chế độ auto-commit của Kafka bị tắt (`enable_auto_commit=False`). Offset chỉ được commit sau khi toàn bộ tệp tin trong lô đã được upsert thành công vào Qdrant và ghi nhận trạng thái vào Redis.
- **Dead Letter Queue (`document-file-dlq`):** Với các tệp tin hỏng định dạng vĩnh viễn (`ParserError`, PDF corrupt), sau khi retry thất bại đủ số lần (`INGEST_MAX_RETRIES=3`), Worker đánh dấu `"failed"`, chuyển sự kiện sang topic DLQ và commit offset gốc để giải phóng partition, ngăn chặn vòng lặp vô tận (Infinite Retry Loop).

---

## 4. Chi Tiết Các Service Trong Stack (`docker-compose.yml`)

| Service Container | Command / Module | Chức Năng Nhiệm Vụ |
| :--- | :--- | :--- |
| **`fpt-kafka`** | Apache Kafka KRaft | Event Bus trung tâm chứa topic `document-file-events` và `document-file-dlq`. |
| **`fpt-redis`** | Redis 7 Alpine | State Store lưu job metadata (`job:xxx`), khóa dedup (`gdrive:seen`, `email:seen`) và khóa chống lặp (`in_flight`). |
| **`fpt-qdrant`** | Qdrant v1.13 | Hybrid Vector Database quản lý collection `documents` (HNSW Cosine + Sparse BM25 Index). |
| **`fpt-ollama`** | Ollama Engine | Cung cấp mô hình embedding `nomic-embed-text` (768d) và LLM `qwen2.5:3b-instruct` / `llama3.2`. |
| **`fpt-ingest-worker`** | `app.workers.ingest_worker` | Kafka Consumer tiêu thụ sự kiện per-file, gọi `process_document_file`, xử lý OCR, Heading normalizer, Chunking, Hybrid Embedding và Upsert Qdrant. |
| **`fpt-file-watcher`** | `app.workers.file_watcher` | Giám sát Inotify thời gian thực trên thư mục `data/inbox/manual/`, phát sự kiện `manual/...` vào Kafka. |
| **`fpt-scheduler`** | `app.workers.scheduler` | Chạy các Watch Service đồng bộ và real-time: `GDriveWatchService`, `EmailWatchService`, `TelegramWatchService`, `S3WatchService`, cùng vòng lặp **Reconciliation** và **RAG Triad Eval**. |
| **`fpt-webhook-receiver`** | `app.workers.webhook_receiver` | Endpoint FastAPI chuyên biệt (`/webhooks/gdrive`) tiếp nhận Push Notification từ Google Drive API theo thời gian thực. |
| **`fpt-cloudflared`** & **`fpt-tunnel-registrar`** | Cloudflare Tunnel | Tự động tạo đường hầm HTTPS public cho Webhook Receiver và đăng ký URL tự động, không cần cấu hình thủ công. |
| **`fpt-localstack`** | LocalStack 3.8 | Giả lập AWS S3 + SQS cho luồng S3 Event Notification cục bộ. |

---

## 5. Bảo Đảm Tính Toàn Vẹn & Khả Năng Phục Hồi (Reliability & Self-Healing)

| Kịch Bản Sự Cố | Cơ Chế Bảo Vệ / Phục Hồi | Hành Vi Hệ Thống |
| :--- | :--- | :--- |
| **Worker Crash khi đang xử lý file** | Kafka Manual Commit (`enable_auto_commit=False`) + TTL `in_flight` (1 giờ) | Offset chưa commit được Kafka redeliver cho Worker khác. Khóa `in_flight` tự hết hạn, dữ liệu upsert idempotent vào Qdrant dựa trên `point_id` deterministic. |
| **Tệp tin hỏng / Lỗi bóc tách (ParserError)** | Exponential Retry + Dead Letter Queue (`document-file-dlq`) | Thử lại 3 lần thất bại, Worker ghi nhận log lỗi, gửi message sang DLQ và commit offset để tiếp tục xử lý các file khác trong lô. |
| **Khởi động lại toàn bộ Stack / Mất đồng bộ** | `Qdrant.ensure_collection` + Reconciliation Loop | Collection Qdrant tự khởi tạo chỉ mục chuẩn; vòng lặp Reconciliation tự động phát hiện file thiếu vector để nạp bù hoặc xóa dọn vector mồ côi (`op='d'`) khi file đã bị xóa ở nguồn. |
| **Cập nhật từ khóa tiêu đề khi hệ thống đang chạy** | `HeadingService` Hot-Reloading (`header_keywords.json`) | Ngay khi chỉnh sửa file `header_keywords.json`, các tệp tài liệu tiếp theo tự động áp dụng từ khóa mới mà không cần khởi động lại `fpt-ingest-worker`. |


# --- Source: rag_pipeline.md ---

# Lý Thuyết & Hướng Dẫn Tối Ưu RAG Nâng Cao (Advanced RAG Theory & As-Built Practice)

Tài liệu này tổng hợp lý thuyết nền tảng và cách áp dụng thực tế trong dự án cho các kỹ thuật RAG nâng cao (**Advanced RAG**): **Hierarchical Chunking & Dynamic Heading Recognition (HeadingService)**, **Cross-Source Alias Deduplication**, **Hybrid Search (Dense + Pure Python BM25)**, **Reciprocal Rank Fusion (RRF)**, **Pluggable Cross-Encoder Reranking (ONNX & Cloud API)**, **Streaming Response (SSE)** và **One-Command Bootstrapper Automation**.

---

## 0. So Sánh Tổng Quan: Basic RAG vs. Advanced RAG

Sơ đồ dưới đây minh họa sự khác biệt kiến trúc toàn diện giữa mô hình RAG cơ bản (Basic RAG) và mô hình RAG Nâng cao (Advanced RAG) đang được triển khai trong dự án này:

```mermaid
flowchart TD
    subgraph Basic["Basic RAG Pipeline (Truyền thống)"]
        direction LR
        BQ("Câu hỏi") --> BRet["Dense Retrieval\n(Vector Search)"]
        BRet --> BTopK["Top-K Chunks"]
        BTopK --> BLLM["LLM Generation"]
        BLLM --> BAns("Câu trả lời")
    end

    subgraph Advanced["Advanced RAG Pipeline (Dự án hiện tại)"]
        direction TB

        subgraph Phase0["Phase 0: Ingestion & Document Processing (Nạp & Xử lý Tài liệu)"]
            direction LR
            ADoc("Tài liệu gốc\n(5 Nguồn Nạp)") --> ADedup["Cross-Source\nAlias Dedup"]
            ADedup --> AHead["HeadingService\n(Dynamic JSON Rules)"]
            AHead --> AChunk["Hierarchical Chunker\n(section_title Metadata)"]
            AChunk --> AEmbed["Dense 768d +\nSparse BM25 Python"]
        end

        subgraph Phase1["Phase 1: Retrieval (Tìm kiếm & Truy xuất Lai)"]
            direction LR
            AQ("Câu hỏi") --> AMem["Conversational\nMemory"]
            AMem --> AHyb{"Hybrid Search\n(Dense Cosine + Sparse BM25)"}
            AHyb --> ARRF["RRF Fusion\n(Trộn hạng Reciprocal)"]
        end

        subgraph Phase2["Phase 2: Rerank & Generation (Tinh lọc & Sinh SSE)"]
            direction LR
            ARRF ==> ARerank["Cross-Encoder\nReranker (ONNX/Cohere)"]
            ARerank --> ATopK["Top-K Chunks\n(Chính xác cao)"]
            ATopK --> AGuard{"Confidence\nGuardrail"}
            AGuard -- "Pass (max score ≥ min)" --> ALLM["LLM Generation\n(Streaming SSE)"]
            AGuard -. "Fail" .-> AFail["Báo 'Không tìm thấy'"]
            ALLM --> AAns("Câu trả lời\n(kèm Citations)")
        end
    end
```

---

## 1. Lý Thuyết Cấu Trúc Hóa Tài Liệu & Nhận Diện Tiêu Đề Động (Hierarchical Chunking & Dynamic Heading Recognition)

### 1.1 Nguyên lý vì sao Basic Chunking thất bại
Trong các hệ thống RAG cơ bản, văn bản thường bị cắt cơ học theo độ dài ký tự cố định (Character Text Splitting). Cách làm này dẫn đến 3 điểm yếu lớn:
- **Cắt đứt ngữ nghĩa câu/đoạn:** Một định nghĩa hoặc điều khoản pháp lý bị chặt đôi vào giữa 2 chunk khác nhau.
- **Mất bối cảnh phân cấp (Context Fragmentation):** Khi đọc một chunk nằm ở giữa tài liệu, mô hình AI không biết đoạn văn đó thuộc "Chương I" hay "Chương V", thuộc "Điều 3" hay "Điều 10".
- **Hạn chế truy vấn tiêu đề:** Khi người dùng đặt câu hỏi nhắm vào cơ cấu bài viết (ví dụ: *"Chương 2 nói về vấn đề gì?"*), tìm kiếm Dense thông thường gặp khó khăn vì chunk không chứa từ khóa *"Chương 2"*.

### 1.2 Áp dụng vào Dự án: `HeadingService` & Alias Dedup
- **File mã nguồn:** [heading_service.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/heading_service.py) | [header_keywords.json](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/header_keywords.json) | [chunking_service.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/chunking_service.py) | [ingest_pipeline.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/ingest_pipeline.py)
- **Dynamic Heading Normalization:** Thay vì định nghĩa regex trong mã nguồn Python, `HeadingService` tải tập quy tắc từ khóa từ file `header_keywords.json` (`glued_prefixes`, `level1_keywords`, `level1_numbered_keywords`, `level1_prefixes`...) và tự động làm mới thời gian thực (**Hot-Reload**) khi file JSON bị thay đổi.
- **Hierarchical Section Metadata:** Các tiêu đề được chuẩn hóa về định dạng Markdown (`#`, `##`, `###`), sau đó `LangChainMultiChunker` (`MarkdownHeaderTextSplitter`) bóc tách và gắn chính xác tiêu đề của phần đó vào metadata `section_title` của từng chunk.
- **Cross-Source Alias Deduplication:** Khi một tài liệu được tải lên từ nhiều nguồn (Telegram, Google Drive, Email...), thay vì nhúng lại và tạo vector trùng lặp trong Qdrant, hệ thống liên kết bí danh nguồn (`add_source_alias`), giữ cho không gian vector luôn sạch và chính xác.

---

## 2. Lý Thuyết Hybrid Search: Dense Vector vs. Sparse Vector (BM25)

### 2.1 Nguyên lý
Trong hệ thống Retrieval-Augmented Generation (RAG) chuẩn Production, việc chỉ sử dụng một phương pháp tìm kiếm duy nhất thường bộc lộ những nhược điểm cố hữu:

- **Dense Vector Search (Ngữ nghĩa):**
  - **Cơ chế:** Biến đổi câu văn thành Vector đa chiều (`768` chiều với `nomic-embed-text`) và tìm kiếm theo khoảng cách góc Cosine Similarity.
  - **Ưu điểm:** Hiểu được ngữ nghĩa, từ đồng nghĩa, ý định người dùng (ví dụ: *"xe hơi"* tự động khớp với *"ô tô"*).
  - **Nhược điểm:** Dễ bỏ sót các từ khóa chính xác tuyệt đối như mã sản phẩm, số hiệu hợp đồng, tên riêng, thuật ngữ viết tắt (`ERR-502`, `HD-2024-X9`, `Nguyễn Văn A`).

- **Sparse Vector / BM25 Search (Từ khóa chính xác):**
  - **Cơ chế:** Dựa trên thuật toán BM25 (Best Matching 25) tính toán tần suất xuất hiện từ (Term Frequency - TF) và tần suất nghịch đảo tài liệu (Inverse Document Frequency - IDF) để đại diện cho văn bản dưới dạng Vector thưa (Sparse Vector).
  - **Ưu điểm:** Bắt chính xác 100% các từ khóa độc nhất, mã định danh, số hiệu.
  - **Nhược điểm:** Không hiểu ngữ nghĩa, thất bại khi người dùng dùng từ đồng nghĩa hoặc cách diễn đạt khác.

- **Hybrid Search (Kết hợp Lai):**
  - Kết hợp sức mạnh của cả 2 phương pháp: Vừa không bỏ sót từ khóa chính xác (BM25), vừa bắt trọn ngữ nghĩa thông minh (Dense Vector).

### 2.2 Áp dụng vào Dự án: Pure Python BM25 Sparse Encoder
- **File mã nguồn:** [sparse_encoder.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/sparse_encoder.py) | [qdrant_client.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/clients/qdrant_client.py) | [retriever.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/retriever.py)
- Khác với nhiều hệ thống phụ thuộc vào các thư viện bên ngoài nặng nề (như Rust/ONNX/FastEmbed cho BM25 gây tốn RAM và xung đột phụ thuộc), dự án này xây dựng **Pure Python Deterministic BM25 Sparse Encoder (`SparseEncoder`)**:
  - Sử dụng `hashlib.blake2b` để ánh xạ ổn định (deterministic) từng token từ tiếng Việt/Unicode sang chỉ số uint32.
  - Tính toán trọng số thành phần **Term Frequency (TF)** ngay tại phía client, trong khi Qdrant tự tính **Inverse Document Frequency (IDF)** phía server thông qua thiết lập chỉ mục sparse `modifier: "idf"`.
  - Hai vector được lưu song song trong mỗi `QdrantPoint` thuộc collection `documents`:
    - **Dense Vector (`768d`):** sinh bởi Ollama `nomic-embed-text`.
    - **Sparse Vector (BM25 indices & values):** sinh bởi `SparseEncoder`.

---

## 3. Thuật Toán Reciprocal Rank Fusion (RRF)

### 3.1 Nguyên lý
Khi thực hiện Hybrid Search, hai phương pháp Dense và Sparse trả về các điểm số (Scores) thuộc hai thang đo hoàn toàn khác nhau (Cosine Score từ `0..1` vs. BM25 Score từ `0..100+`). Không thể cộng trực tiếp 2 điểm số này với nhau.

**Reciprocal Rank Fusion (RRF)** giải quyết vấn đề này bằng cách chỉ dựa vào **Thứ hạng (Rank)** của tài liệu trong từng danh sách kết quả thay vì dựa vào điểm số gốc:

$$RRF\_Score(d) = \sum_{m \in M} \frac{1}{k + r_m(d)}$$

Trong đó:
- $M$: Tập hợp các phương pháp tìm kiếm (Dense, Sparse).
- $r_m(d)$: Thứ hạng (0-based hoặc 1-based) của tài liệu $d$ trong danh sách kết quả của phương pháp $m$.
- $k$: Hằng số làm dịu (Smoothing Constant), thường chọn $k = 60$. Hằng số này giúp giảm khoảng cách quá lớn giữa thứ hạng đầu và thứ hạng sau.

### 3.2 Áp dụng vào Dự án & Bảo vệ Guardrail
- **File mã nguồn:** [rank_fusion.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/rank_fusion.py) | [rag_service.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/rag_service.py)
- **Điểm sáng bảo vệ Guardrail:** Điểm RRF phản ánh thứ hạng tổng hợp nhưng làm mất đi giá trị Cosine Similarity tuyệt đối. Do đó, hệ thống giữ lại điểm Cosine gốc từ nhánh Dense Search và dùng `max(cosine_score)` để kiểm tra với ngưỡng `RAG_MIN_SCORE` trước khi cho phép LLM sinh câu trả lời, đảm bảo tính năng chống **Hallucination** (ảo giác AI) hoạt động chuẩn xác 100%.

---

## 4. Kiến Trúc Pluggable Reranker (ONNX Quantization & Cohere Cloud API)

### 4.1 Lý thuyết Cross-Encoder Reranking
Sau khi Hybrid Search trả về danh sách Top 20 chunks (Recall cao), việc đưa cả 20 chunks vào LLM dễ gây ra hiện tượng nhiễu ngữ cảnh (*Lost in the Middle*). Mô hình **Cross-Encoder Reranker** sẽ đọc đồng thời cặp `(Câu hỏi, Chunk)` để chấm lại điểm tương quan chính xác tuyệt đối, chọn ra Top 3-5 chunks tốt nhất.

### 4.2 Thiết kế Pluggable Architecture (Strategy Pattern)
- **File mã nguồn:** [reranker.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/reranker.py)
- Hệ thống thiết kế theo mẫu **Strategy Pattern** linh hoạt, cho phép chuyển đổi chế độ Reranker qua file cấu hình `.env` (`RERANKER_TYPE`):

```
                        ┌────────────────────────┐
                        │    RerankerFactory     │
                        └───────────┬────────────┘
                                    │ (.env RERANKER_TYPE)
                                    ▼
                        ┌────────────────────────┐
                        │      BaseReranker      │
                        └───────────┬────────────┘
         ┌──────────────────────────┼──────────────────────────┐
         ▼                          ▼                          ▼
┌──────────────────┐       ┌──────────────────┐       ┌──────────────────┐
│   ONNXReranker   │       │  CohereReranker  │       │   NullReranker   │
│  (Quantized Local)│       │   (Cloud API)    │       │   (Pass-through) │
└──────────────────┘       └──────────────────┘       └──────────────────┘
```

1. **`ONNXReranker` (Chạy Local siêu nhẹ):**
   - **Kỹ thuật:** Sử dụng `onnxruntime` kết hợp mô hình nén `bge-reranker-base.onnx`.
   - **Tối ưu:** Giảm dung lượng thư viện từ 2GB (PyTorch) xuống ~50MB, RAM tiêu tốn `< 200MB`, độ trễ `< 300ms` trên CPU. Hoàn toàn an toàn cho môi trường Docker/WSL2 không lo tràn RAM.
2. **`CohereReranker` (Cloud SaaS API):**
   - **Kỹ thuật:** Sử dụng SDK chính thức `cohere.ClientV2` kết nối tới Cohere Cloud API.
   - **Tối ưu:** Tốn **0MB RAM local**, độ chính xác chuẩn quốc tế.
3. **`NullReranker` (Không Rerank / Fallback):**
   - Giữ nguyên thứ tự từ Hybrid Search RRF khi `RERANKER_TYPE=none`. Đóng vai trò Graceful Fallback tự động khi gặp lỗi mạng hoặc API.

---

## 5. Real-Time Streaming Response (Server-Sent Events)

### 5.1 Lý thuyết SSE (Server-Sent Events)
Khác với WebSockets (truyền thông 2 chiều), **SSE (Server-Sent Events)** là giao thức đơn hướng nhẹ trên nền HTTP tiêu chuẩn (`text/event-stream`). Máy chủ đẩy từng token chữ về cho trình duyệt/client ngay khi LLM vừa sinh xong.

### 5.2 Áp dụng vào Dự án
- **File mã nguồn:** [ollama_client.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/clients/ollama_client.py) | [rag_service.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/rag_service.py) | [memory_service.py](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/src/app/services/memory_service.py)
- API `POST /rag/stream` trả về `StreamingResponse`. `OllamaClient.stream_generate` bắt luồng NDJSON từ Ollama và yield chuẩn SSE `data: {"content": "...", "is_final": false}\n\n`.
- Khi kết thúc luồng, tự động tính tổng Token Usage, Latency và lưu lượt chat vào Redis Memory (`MemoryService`).

---

## 6. One-Command Bootstrapper Pattern

### 6.1 Nguyên lý & Lợi ích
Đối với dự án Production hoặc bài thi demo, việc yêu cầu người dùng gõ chuỗi lệnh thủ công (bật container, pull từng AI model, chờ healthcheck) là điểm trừ lớn về trải nghiệm (UX/DX).

**One-Command Bootstrapper Pattern** tự động hóa toàn bộ vòng đời khởi động trong một lệnh duy nhất:
- Tự kiểm tra môi trường (WSL2, RAM, Docker daemon).
- Khởi động Docker Stack (`docker compose up -d`).
- Chờ dịch vụ `/ready` sống lại.
- Tự động kiểm tra và pull các AI models bị thiếu (`llama3.2`, `nomic-embed-text`).
- Tự động chạy nạp liệu ban đầu (Ingest).

### 6.2 Áp dụng vào Dự án
- **File mã nguồn:** [Makefile](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/Makefile) | [run_project.sh](file:///home/tatee/project/hoibantron-document-ingestion-pipeline-with-monitoring/run_project.sh)
- Người dùng chỉ cần gõ `make up` hoặc `./run_project.sh` là toàn bộ hệ thống sẵn sàng sử dụng.


# --- Source: streaming_pipeline_architecture.md ---

# Streaming Ingestion Pipeline — Kiến trúc AS-BUILT

> Tài liệu này mô tả **đúng hiện trạng code** trên nhánh `feature/streaming_pipeline` sau khi
> hoàn tất big-bang bỏ Celery + streaming ephemeral + song song. Nó **thay thế**
> [streaming_pipeline_plan.md](streaming_pipeline_plan.md) về mặt "hiện trạng" — file kia là
> bản kế hoạch ban đầu (dùng Google Drive Changes API), còn pipeline **thực tế được build**
> dùng cơ chế khác (rclone `lsjson`-diff). Xem mục 15 để biết chỗ khác biệt.
>
> Đối tượng đọc: dev onboard vào codebase, hoặc chính người viết code khi cần tra cứu lại sau
> vài tháng.

---

## 1. Tóm tắt điều hành

Ba trục thay đổi kiến trúc lớn nhất trong đợt này:

1. **Bỏ Celery hoàn toàn → Kafka-native workers.** Không còn `celery_app.py`, `tasks/*.py`,
   Beat schedule, hay Flower. Thay bằng 3 tiến trình asyncio thuần: `IngestWorker`,
   `FileWatcher`, `Scheduler` — mỗi cái là 1 container riêng, giao tiếp qua Kafka + Redis.
2. **Ephemeral streaming từ Google Drive** (không mirror). Trước đây `rclone sync` tải **toàn
   bộ** folder Drive về đĩa `data/inbox/gdrive` — với corpus 1TB+ sẽ tràn đĩa. Giờ:
   `GDriveChangeDetector` chỉ đọc **metadata** (`rclone lsjson`), phát hiện file mới/đổi/xóa,
   rồi `IngestWorker` **tải TẠM đúng 1 file** đó (`rclone copyto` → temp), chunk → embed →
   upsert Qdrant → **xóa temp ngay**. Đĩa đỉnh ≈ *concurrency × file lớn nhất*, không phụ thuộc
   tổng dung lượng corpus.
3. **Song song thật trong 1 worker** (semaphore N=4, khớp `OLLAMA_NUM_PARALLEL` — Ollama giờ
   chạy GPU). Một worker process xử lý tối đa N file cùng lúc thay vì tuần tự, và **commit
   Kafka offset theo batch** (không phải per-message) để giữ đúng bán at-least-once khi các
   file hoàn tất lệch thứ tự.

Toàn bộ nghiệp vụ lõi (parse/OCR, chunking, embedding, deterministic point-id, RAG) **không đổi**
— chỉ đổi *cách kích hoạt* và *cách chuyển dữ liệu* tới nó.

---

## 2. Động lực (vì sao đổi)

| Vấn đề cũ | Hệ quả |
| --- | --- |
| `rclone sync` mirror **cả folder** Drive về đĩa | 1TB+ dữ liệu → tràn đĩa container/host |
| Trigger theo lịch Celery Beat (30 phút) | Độ trễ tới 30' trước khi file mới được thấy |
| 1 Kafka event = "nạp cả folder" → `FolderReader.read_all()` | Nạp toàn bộ nội dung folder vào RAM mỗi lần → OOM khi corpus lớn |
| Celery + Flower + Redis result backend | Thêm tầng vận hành nặng (broker, beat, flower UI) chỉ để làm việc mà asyncio + Kafka làm được gọn hơn |
| Ollama chạy CPU, xử lý tuần tự từng file | Không tận dụng được GPU vừa bật, throughput thấp |

---

## 3. Bản đồ AS-IS → AS-BUILT

### Thêm mới
| File | Vai trò |
| --- | --- |
| `src/app/services/gdrive_change_detector.py` | Phát hiện thay đổi Drive bằng `lsjson`-diff, KHÔNG tải nội dung |
| `src/app/services/ingestion_dispatch.py` | Logic dùng chung: tạo job + phát per-file event (dùng bởi `/ingest/run` và `/jobs/{id}/retry`) |
| `src/app/workers/file_watcher.py` | inotify trên `data/inbox` (nhánh watcher local) → phát event per-file |
| `src/app/workers/ingest_worker.py` | Consumer Kafka per-file, thay `tasks/ingest.py` (Celery task) |
| `src/app/workers/scheduler.py` | Thay Celery Beat: vòng lặp gdrive-sync + RAG Triad eval |
| `src/app/schemas/streaming.py` | `FileIngestEvent` — schema event 1-file (có field `remote_ref`) |

### Xóa
| File/thư mục | Lý do |
| --- | --- |
| `src/app/core/celery_app.py` | Không còn Celery |
| `src/app/tasks/{evaluation,gdrive_task,ingest}.py` | Logic dồn về `services/` + `workers/` thuần asyncio |
| `src/app/services/kafka_consumer.py`, `services/tasks.py` | Thay bằng `IngestWorker` |
| `flower_custom/` (toàn bộ) | Flower là UI riêng cho Celery — không giám sát được worker Kafka |

### Đổi tên
| Cũ | Mới |
| --- | --- |
| `src/app/tasks/__init__.py` | `src/app/workers/__init__.py` |

### Sửa quan trọng
- `core/config.py` — thêm `ingest_max_concurrency`, `gdrive_stream_mode`, `gdrive_temp_dir`,
  `gdrive_sync_interval_seconds`, `kafka_topic_file_events/dlq`, `ingest_consumer_group`,
  `ingest_max_retries`, `embed_batch_size`, `watch_debounce_seconds`.
- `docker-compose.yml` — bỏ service `flower`; thêm `ingest-worker`, `file-watcher`, `scheduler`;
  Ollama bật GPU; 3-network model (`frontend`/`backend`/`ragnet`).
- `services/reader_service.py` — thêm `read_one()` (đọc đúng 1 file) và `list_sources()`
  (enumerate không đọc nội dung) bên cạnh `read_all()` cũ.
- `services/ingest_pipeline.py` — giữ nguyên `process_document_file()` làm lõi tái dùng
  (không đổi logic dedup/chunk/embed/upsert).

---

## 4. Kiến trúc tổng thể

```mermaid
flowchart TB
  subgraph sources["3 nguồn phát event (đều ghi vào CÙNG 1 topic)"]
    direction TB
    sch["Scheduler<br/>(vòng lặp mỗi GDRIVE_SYNC_INTERVAL_SECONDS=20s)"]
    det["GDriveChangeDetector<br/>rclone lsjson-diff (metadata only)"]
    fw["FileWatcher<br/>inotify data/inbox (watchdog)"]
    api["POST /ingest/run · /ingest/gdrive · /ingest/event<br/>· /jobs/{id}/retry"]
  end

  sch -->|"gọi mỗi vòng"| det
  det -->|"emit-then-mark<br/>(Kafka trước, Redis sau)"| topic
  fw -->|"debounce rồi emit"| topic
  api -->|"enumerate + emit"| topic

  topic(["Kafka: document-file-events<br/>key = doc_id (giữ thứ tự per-file)"])

  topic --> worker["IngestWorker<br/>getmany(max_records=N) → semaphore N → gather"]

  worker -->|"remote_ref? → rclone copyto tmp"| tmp[("temp dir<br/>(xóa ngay sau xử lý)")]
  worker -->|"process_document_file()"| qdrant[("Qdrant")]
  worker -->|"lỗi non-retryable / hết retry"| dlq(["Kafka: document-file-dlq"])
  worker -->|"cộng counter"| jobstore[("Redis: job:{id}<br/>(job_store)")]

  jobstore -.->|"GET /jobs, /jobs/{id}"| user["Người vận hành"]
```

---

## 5. Các thành phần

| Thành phần | File | Vai trò chính |
| --- | --- | --- |
| **Scheduler** | [workers/scheduler.py](../src/app/workers/scheduler.py) | Vòng lặp vô hạn: mỗi `GDRIVE_SYNC_INTERVAL_SECONDS` gọi `GDriveChangeDetector.compute_changes()` (stream mode) hoặc `rclone sync` mirror (fallback); song song đó chạy `_eval_loop` cho RAG Triad. |
| **GDriveChangeDetector** | [services/gdrive_change_detector.py](../src/app/services/gdrive_change_detector.py) | `rclone lsjson` lấy metadata (path/size/modtime/**md5**) → diff với Redis hash `gdrive:seen` → emit CREATED/REMOVED kèm `remote_ref`. |
| **FileWatcher** | [workers/file_watcher.py](../src/app/workers/file_watcher.py) | inotify trên `data/inbox` (đĩa thật) — bắt file do `rclone sync` mirror mode hoặc upload thủ công tạo ra; debounce `WATCH_DEBOUNCE_SECONDS`; quét bù lúc khởi động. |
| **IngestWorker** | [workers/ingest_worker.py](../src/app/workers/ingest_worker.py) | Consumer Kafka duy nhất xử lý mọi event: tải-tạm (nếu `remote_ref`) hoặc đọc trực tiếp, gọi `process_document_file`, retry + DLQ, cộng job counter, commit theo batch. |
| **ingestion_dispatch** | [services/ingestion_dispatch.py](../src/app/services/ingestion_dispatch.py) | Dùng chung cho `POST /ingest/run` và `POST /jobs/{id}/retry`: acquire folder lock → tạo job → `set_docs_total` → phát event từng file. |
| **job_store** | [core/job_store.py](../src/app/core/job_store.py) | State machine Lua trong Redis (`queued→running→succeeded/failed`), `increment_and_maybe_finalize` (HINCRBY atomic, an toàn khi nhiều worker cộng dồn song song), TTL 24h. |
| **FileIngestEvent** | [schemas/streaming.py](../src/app/schemas/streaming.py) | Schema Pydantic: `doc_id`, `source_path` (khóa logic Qdrant), `change_type`, `job_id`, và **`remote_ref`** (nếu có → worker biết phải tải-tạm từ đâu). |
| **process_document_file** | [services/ingest_pipeline.py](../src/app/services/ingest_pipeline.py) | Lõi nghiệp vụ KHÔNG đổi: dedup `content_hash` → `Chunker.split` → embed micro-batch (`EMBED_BATCH_SIZE`) → sparse BM25 → upsert Qdrant (named vectors dense+sparse). |

---

## 6. Luồng chi tiết per-file (Drive ephemeral — nhánh chính)

```mermaid
sequenceDiagram
  participant D as Scheduler+Detector
  participant K as Kafka (document-file-events)
  participant W as IngestWorker
  participant R as rclone (Drive)
  participant Q as Qdrant
  participant J as job_store (Redis)

  loop mỗi 20s
    D->>D: rclone lsjson -R --hash (metadata, KHÔNG tải file)
    D->>D: diff vs Redis "gdrive:seen"
    alt có thay đổi
      D->>J: create_job + set_docs_total(N)
      D->>K: send(FileIngestEvent{remote_ref, doc_id}) — EMIT trước
      D->>D: HSET gdrive:seen (mark SAU khi ack) — nếu crash giữa chừng, vòng sau re-emit
    end
  end

  W->>K: getmany(max_records=N)
  par xử lý song song (semaphore N)
    W->>R: rclone copyto <remote_ref> temp/<doc_id>/file (kèm --drive-root-folder-id)
    R-->>W: bytes ghi vào temp
    W->>W: FolderReader.read_one() → parse/OCR
    W->>Q: find_by_source() so content_hash
    alt content_hash trùng
      W->>W: skipped_duplicate (không re-embed)
    else khác/mới
      W->>W: chunk → embed batch → upsert (dense+sparse)
    end
    W->>W: xóa temp (finally — LUÔN chạy kể cả lỗi)
    W->>J: increment_and_maybe_finalize(job_id, result)
  end
  W->>K: commit offset (CHỈ khi TOÀN BỘ batch an toàn)
```

**Các bước bằng lời** (khớp code):

1. `GDriveChangeDetector._list_remote()` chạy `rclone lsjson -R --drive-root-folder-id <id>
   --drive-export-formats pdf,docx,xlsx,csv --files-only --hash` — trả JSON metadata, **không
   tải nội dung file**.
2. `compute_changes()` diff `{rel_path: md5}` hiện tại với Redis hash `gdrive:seen` → danh sách
   `changed` (mới hoặc md5 đổi) và `removed` (biến mất khỏi Drive).
3. `Scheduler._run_stream_cycle()`: nếu có thay đổi → tạo `job_id`, `job_store.set_docs_total()`
   **trước khi phát event** (tránh worker finalize sớm khi `docs_total` còn 0) → chuyển
   `running` → phát từng event.
4. **Emit-then-mark**: `emit_changed()`/`emit_removed()` gọi `kafka_producer.send_event()`
   (chờ ack) **trước**, rồi mới `HSET`/`HDEL` vào `gdrive:seen`. Nếu tiến trình chết giữa
   `send` và `HSET` → state chưa cập nhật → vòng poll kế tiếp coi file đó vẫn "changed" → phát
   lại. Không mất, tối đa xử lý lại 1 lần (idempotent).
5. `IngestWorker.run_forever()`: `consumer.getmany(max_records=ingest_max_concurrency)` kéo tối
   đa N message/lượt → tạo N task `_guarded()` (mỗi task bọc bởi `asyncio.Semaphore(N)`) →
   `asyncio.gather()`.
6. `_handle_created_modified()` thấy `event.remote_ref` khác `None` → gọi `_handle_remote()`:
   - Tạo `tmp_dir = GDRIVE_TEMP_DIR/<doc_id>` (namespace theo `doc_id` để N file song song
     không đụng file tạm của nhau).
   - `rclone copyto <remote_ref> <tmp>` kèm `--drive-root-folder-id` (bắt buộc — thiếu cờ này
     rclone tìm nhầm ở gốc My Drive mà Service Account không thấy → lỗi exit 3) và
     `--drive-export-formats` (cho Google Docs/Sheets xuất ra pdf/docx/xlsx).
   - `FolderReader(tmp_dir).read_one(tmp)` → parse/OCR như luồng cũ.
   - `_process_doc(event.source_path, ...)` — chú ý: **source dùng cho Qdrant là
     `event.source_path`** (khóa logic ổn định, vd `gdrive/sub/a.pdf`), **không phải** đường
     dẫn temp — giữ `find_by_source`/`delete_by_source` hoạt động đúng qua các lần re-index.
   - `finally: shutil.rmtree(tmp_dir)` — **luôn xóa temp**, kể cả khi copyto/parse/upsert lỗi.
7. `process_document_file()` (không đổi): so `content_hash` → nếu trùng thì
   `skipped_duplicate`; nếu không, chunk → embed theo micro-batch `EMBED_BATCH_SIZE` → sparse
   BM25 → `qdrant.upsert()` (xóa vector cũ trước nếu là update).
8. Kết quả map sang nhãn counter (`processed`/`updated`/`skipped`/`failed`) →
   `job_store.increment_and_maybe_finalize()` — `HINCRBY` atomic, tự finalize job khi tổng đã
   xử lý == `docs_total` (an toàn dù nhiều file finalize gần như đồng thời, nhờ Lua state
   machine chỉ cho phép 1 lần `running → final`).
9. **Commit theo batch**: chỉ `consumer.commit()` khi *toàn bộ* task trong batch trả `True`
   (đã xử lý xong hoặc đã đẩy DLQ có chủ đích). Nếu có lỗi ngoài dự kiến (vd Kafka/DLQ hỏng)
   → không commit → Kafka redeliver cả batch ở lần poll sau (idempotency ở bước 7 lo phần đã
   xong).

---

## 7. Song song trong 1 worker (Option C)

- `IngestWorker.sem = asyncio.Semaphore(settings.ingest_max_concurrency)` — tạo trong
  `start()` để bám đúng event loop đang chạy.
- `INGEST_MAX_CONCURRENCY` (mặc định 4) nên **khớp `OLLAMA_NUM_PARALLEL`** (biến môi trường
  của service `ollama` trong compose) — vừa đủ số request embedding chạy song song trên GPU,
  không thừa (tranh chấp VRAM) không thiếu (GPU idle).
- **Vì sao commit-theo-batch chứ không commit-per-message:** với xử lý song song, các file có
  thể hoàn tất **lệch thứ tự** (file nhỏ xong trước file lớn dù vào sau). Nếu commit ngay khi
  1 message xong, có thể vô tình commit offset của message **sau** trong khi message **trước**
  còn đang xử lý dở → nếu worker chết ngay lúc đó, message trước bị mất (không redeliver được
  vì offset đã nhảy qua). Gom cả batch, chỉ commit khi **tất cả** xong, giữ đúng bán chất
  at-least-once.
- Đĩa đỉnh (`GDRIVE_TEMP_DIR`) ≈ `INGEST_MAX_CONCURRENCY × kích thước file lớn nhất đang xử
  lý` — không phụ thuộc tổng dung lượng corpus trên Drive.

---

## 8. Độ bền & phục hồi sự cố

### (A) Kiểm soát tiến trình per-file
- Temp file **chỉ bị xóa trong khối `finally`** của `_handle_remote()` — tức là **sau khi**
  toàn bộ chunk→embed→upsert hoàn tất (hoặc raise lỗi để đi DLQ), không bao giờ xóa sớm.
- `job_store` cộng dồn 4 counter riêng (`docs_processed/failed/skipped/updated`) theo từng
  file — `GET /jobs/{id}` cho biết chính xác đã xong bao nhiêu/N.

### (B) Phục hồi khi crash (Qdrant chết / Ollama sập / mất điện)
| Cơ chế | Vai trò |
| --- | --- |
| Kafka `enable_auto_commit=False` + commit-theo-batch | Message chưa xử lý xong không mất offset → Kafka redeliver khi worker restart |
| Emit-then-mark ở detector | Nếu scheduler crash giữa emit và mark Redis → vòng poll sau tự phát lại |
| `_sweep_temp_dir()` lúc `start()` | Dọn sạch mọi temp mồ côi từ lần crash trước, đảm bảo đĩa sạch mỗi lần worker khởi động |
| **3 tầng idempotency** (xem dưới) | Redelivery/re-emit không tạo dữ liệu trùng |

**3 tầng idempotency:**
```
rclone checksum (md5, tầng mạng)     → không tải lại file không đổi trên Drive
content_hash (sha256, tầng xử lý)    → không re-embed file có nội dung trùng (find_by_source)
point_id = uuid5(source:chunk_index) → upsert Qdrant đè lên chính nó, không tạo vector trùng
```

**Bảng kịch bản drill:**

| Kịch bản | Hành vi hệ thống |
| --- | --- |
| Qdrant chết giữa upsert | `_process_one` raise → `_process_with_retry` retry `INGEST_MAX_RETRIES` lần (backoff `2^n`, tối đa 10s) → nếu vẫn lỗi, batch không commit → Kafka giữ offset → redeliver khi Qdrant sống lại |
| Ollama sập | Tương tự trên (lỗi hạ tầng → retry → redeliver) |
| Mất điện giữa chừng | Worker restart: `_sweep_temp_dir` dọn temp cũ; offset Kafka chưa commit → redeliver; `content_hash`/`point_id` đảm bảo không nhân đôi |
| File corrupt (`ParserError`/`OSError`/`UnicodeDecodeError`) | KHÔNG retry (`_NON_RETRYABLE`) → đẩy thẳng `document-file-dlq` kèm lý do → **vẫn commit** để giải phóng partition, không chặn file khác |
| Kafka/DLQ tự nó lỗi | `_process_one` trả `False` → batch không commit → toàn bộ batch redeliver ở lần poll sau |

---

## 9. Phát hiện thay đổi trên Drive (chi tiết)

- **Không dùng Changes API** (khác với kế hoạch ban đầu) — dùng `rclone lsjson -R --hash`,
  đơn giản hơn, không cần OAuth quyền rộng, tận dụng luôn Service Account read-only sẵn có.
- `--hash` khiến rclone điền `Hashes.md5` từ **metadata Drive trả sẵn** (`md5Checksum`) —
  **không tải nội dung file**, vẫn rẻ như liệt kê thường.
- `change_key = md5 or f"{ModTime}|{Size}"` — ưu tiên md5 (phát hiện đúng cả khi sửa nội dung
  giữ nguyên kích thước); fallback `modtime|size` chỉ dùng cho Google-native docs (Docs/Sheets)
  vốn không có md5 khi export.
- State lưu ở Redis hash `gdrive:seen` (`rel_path → change_key`), **không có TTL** — persist
  qua restart nhờ volume `redis_data`. Lần chạy đầu tiên = full backfill (mọi file coi là
  "changed"); các lần sau chỉ phát phần thực sự đổi.
- **Ghi chú migration một lần:** nếu từng chạy với version cũ (so bằng size), lần poll đầu sau
  khi có md5 sẽ thấy toàn bộ key đổi → phát lại 1 loạt CREATED, nhưng `content_hash` ở tầng
  `process_document_file` sẽ khớp vector đã có → `skipped_duplicate`, không re-embed thật.

---

## 10. Cấu hình (biến môi trường mới)

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `INGEST_MAX_CONCURRENCY` | `4` | Số file xử lý song song / worker; cũng là `max_records` mỗi `getmany`. Nên khớp `OLLAMA_NUM_PARALLEL`. |
| `GDRIVE_STREAM_MODE` | `false` | `true` = ephemeral (không mirror); `false` = giữ hành vi `rclone sync` mirror cũ. |
| `GDRIVE_TEMP_DIR` | `/app/data/tmp_ingest` | Thư mục tải-tạm; quét dọn lúc worker khởi động. |
| `GDRIVE_SYNC_INTERVAL_SECONDS` | `0` (tắt, dùng phút) | Chu kỳ poll giây, ưu tiên hơn `GDRIVE_SYNC_INTERVAL_MINUTES` nếu > 0. |
| `KAFKA_TOPIC_FILE_EVENTS` | `document-file-events` | Topic chính, 1 message = 1 file. |
| `KAFKA_TOPIC_FILE_DLQ` | `document-file-dlq` | Topic file lỗi sau khi hết retry / non-retryable. |
| `INGEST_CONSUMER_GROUP` | `file-ingest-group` | Consumer group của `IngestWorker`. |
| `INGEST_MAX_RETRIES` | `3` | Số lần retry tại chỗ cho lỗi hạ tầng trước khi đẩy DLQ. |
| `EMBED_BATCH_SIZE` | `64` | Số chunk gom mỗi lần gọi Ollama `/api/embed`. |
| `WATCH_DEBOUNCE_SECONDS` | `2.0` | Gom event ghi-dở của cùng 1 file (FileWatcher) trước khi phát. |

*(Các biến Drive cũ `GDRIVE_ENABLED`, `GDRIVE_FOLDER_ID`, `GDRIVE_SYNC_INTERVAL_MINUTES` giữ
nguyên ý nghĩa.)*

---

## 11. Docker Compose

**Services hiện tại:** `qdrant`, `ollama`, `redis`, `kafka`, `ingest-worker`, `file-watcher`,
`scheduler`, `api`. Không còn `flower`, không còn service Celery worker/beat.

- **Ollama** bật GPU: `deploy.resources.reservations.devices: [{driver: nvidia, count: all,
  capabilities: [gpu]}]` + `OLLAMA_NUM_PARALLEL: 4` — nền tảng cho song song thật ở mục 7.
- **ingest-worker** (bug đã vá): cần mount `config/rclone.conf` + file key Service Account
  (đường dẫn, không phải nội dung — xem lưu ý bảo mật cuối tài liệu) + network `frontend` để
  tự chạy `rclone copyto` gọi Internet ra Drive. Thiếu 1 trong 2 → `copyto` fail âm thầm,
  vector không tăng dù detector vẫn thấy thay đổi.
- **3-network model:**
  - `frontend` (bridge, có Internet) — service nào cần gọi ra ngoài (Ollama tải model,
    rclone gọi Drive) đứng ở đây.
  - `backend` (bridge, `internal: true`) — cô lập Qdrant/Ollama khỏi Internet, chỉ nội bộ.
  - `ragnet` (bridge) — kênh nói chuyện Redis/Kafka giữa các service.
- Cả `scheduler` lẫn `ingest-worker` mount `./src/app:/app/app` (live code) — sửa code cần
  `docker compose up -d --force-recreate <service>` để nạp lại (không tự hot-reload).

---

## 12. Giám sát & vận hành (thay cho Flower)

Flower đã bị gỡ (chỉ giám sát được Celery task states, không giám sát được worker Kafka).
Thay bằng:

| Nhu cầu | Cách xem |
| --- | --- |
| Trạng thái/tiến trình 1 job | `GET /jobs/{job_id}` — `status, docs_total, docs_processed, docs_failed, docs_skipped, docs_updated, duration_seconds` |
| Danh sách job (phân trang, filter) | `GET /jobs?status=running&limit=20&offset=0` |
| Log realtime của worker | `docker logs -f fpt-ingest-worker` / `fpt-scheduler` / `fpt-file-watcher` |
| Tổng số vector hiện có | `GET /metrics/basic` → field `vectors_count` (đếm qua `QdrantClient.count_points()`) |
| File lỗi sau khi hết retry | Kafka topic `document-file-dlq` (đọc bằng `kafka-console-consumer` hoặc `POST /ingest/event` để replay thủ công) |
| Thử lại 1 job đã fail | `POST /jobs/{job_id}/retry` (chỉ nhận job có `status=failed`) |
| Nạp tức thì không chờ poll | `POST /ingest/run` (toàn `INGEST_FOLDER`) hoặc `POST /ingest/gdrive` (đồng bộ Drive ngay) |

> Chưa có sẵn UI đo **consumer-group lag** (số message tồn trong `document-file-events`) —
> hiện tại chỉ xem qua CLI `kafka-consumer-groups.sh --describe --group file-ingest-group`.
> Nếu cần một dashboard đồ họa kiểu Flower cho kiến trúc Kafka, có thể cân nhắc thêm
> `provectuslabs/kafka-ui` hoặc Redpanda Console vào compose (chưa hiện thực, chỉ là gợi ý).

---

## 13. Ma trận khóa/namespace

| Khóa | Định dạng | Dùng ở đâu |
| --- | --- | --- |
| `doc_id` | `uuid5(NAMESPACE_URL, "doc:" + source)` | Kafka message key (giữ thứ tự per-file cùng partition); namespace temp dir |
| `source_path` | `gdrive/<rel_path>` (Drive) hoặc path tương đối trong `data/inbox` | Khóa logic ổn định trong Qdrant payload (`source_file`) — dùng cho `find_by_source`/`delete_by_source` qua mọi lần re-index |
| `remote_ref` | `gdrive:<rel_path>` | Chỉ có ở stream mode; worker dùng làm nguồn cho `rclone copyto` |
| `point_id` | `uuid5(NAMESPACE_URL, f"{source}:{chunk_index}")` | ID điểm vector trong Qdrant — deterministic, đảm bảo upsert idempotent |

---

## 14. Đánh đổi & giới hạn đã biết

- **Chỉ Google Drive** ở nguồn ephemeral hiện tại — S3/SharePoint đã bàn tới nhưng
  **cố ý hoãn** ("hiện thực plan trước, chưa cần đến đây đâu"); kiến trúc event-driven hiện có
  (schema `FileIngestEvent` + `POST /ingest/event`) đã đủ tổng quát để thêm connector khác sau
  mà không đổi phần lõi worker.
- **Polling 20s, không phải push webhook** — đơn giản hơn, không cần endpoint HTTPS public,
  đủ cho demo/vận hành hiện tại; đổi lại độ trễ tối đa ~1 chu kỳ poll thay vì tức thời tuyệt
  đối.
- **Service Account chỉ `drive.readonly`** — không upload được lên Drive qua chính pipeline
  (đúng thiết kế: pipeline chỉ nên đọc). Test cần thêm file phải thao tác thủ công qua tài
  khoản Google Drive thật, không thể tự động qua rclone của pipeline.
- **`gdrive:seen` không có TTL** — persist vĩnh viễn trong Redis `redis_data` volume; xóa thủ
  công (`DEL gdrive:seen`) nếu muốn ép full-rescan.

---

## 15. Ghi chú

- Tài liệu này là **AS-BUILT** (đúng code hiện tại). [streaming_pipeline_plan.md](streaming_pipeline_plan.md)
  là bản **kế hoạch ban đầu** (chọn Google Drive Changes API + `drive_streamer.py`/
  `file_consumer.py`) — khi hiện thực, đội đã chuyển sang phương án `rclone lsjson`-diff đơn
  giản hơn và không cần OAuth phạm vi rộng. Giữ file kế hoạch cũ lại để tham khảo lịch sử
  quyết định, nhưng **về mặt kiến trúc hiện tại hãy coi tài liệu này là nguồn đúng**.
- Bảo mật: file key Service Account (`capable-pixel-...json`) và `config/rclone.conf` chỉ
  được **tham chiếu bằng đường dẫn** trong toàn bộ tài liệu này — không bao giờ chép nội dung
  secret vào đây hay bất kỳ tài liệu nào khác.
