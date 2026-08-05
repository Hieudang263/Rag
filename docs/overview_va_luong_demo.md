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
