

# Cơ chế Parsing văn bản & OCR ra plain text

> [!info] Tài liệu này
> Giải thích **cơ chế** — *bằng cách nào* pipeline trích được **plain text** từ nhiều định dạng (TXT/MD, PDF text-based, PDF scan, DOCX, ảnh), **bao gồm cả OCR** — chứ không đi vào chi tiết code. Mỗi phần: **nguyên lý trước**, rồi callout "Áp dụng trong project" trỏ tới thư viện/file thật. Đây là bước `parse` đứng **trước** [[Chunking]] → [[Embeddings]] → [[Qdrant]] trong [[RAG]].

#parsing #ocr #unicode

---

## 🧭 Khái niệm nền tảng (đọc trước)

> [!abstract] Mục tiêu của "parsing"
> Máy học ([[Embeddings]], [[RAG]]) chỉ làm việc được với **chuỗi ký tự thuần** (plain text). Nhưng file thật đủ kiểu: `.txt`, `.pdf`, `.docx`, ảnh chụp... Mỗi định dạng **lưu chữ theo một cách khác nhau**, thậm chí có định dạng *không hề chứa chữ* (ảnh scan chỉ là điểm ảnh). **Parsing** là quá trình bóc lớp định dạng đó ra để lấy về đúng **plain text**.

### Byte, ký tự và bảng mã (encoding)

> [!note] Máy tính không lưu "chữ", nó lưu **số**
> - Trên đĩa, mọi thứ là **byte** (số 0–255).
> - **Encoding (bảng mã)** là quy ước "số nào ↔ ký tự nào". Phổ biến nhất là **UTF-8**: một ký tự có thể chiếm 1–4 byte; chữ Latin cơ bản 1 byte, chữ tiếng Việt có dấu thường 2–3 byte.
> - **Decode** = dịch dãy byte → chuỗi ký tự bằng đúng bảng mã. Dùng sai bảng mã sẽ ra "ký tự rác" (mojibake).
>
> Đây là mấu chốt: với file text, "parsing" thực chất chỉ là **decode đúng bảng mã**. Với PDF/DOCX/ảnh thì phức tạp hơn nhiều.

### Ba nhóm cơ chế

Dù có 5 loại file, cơ chế trích quy về **3 nhóm**:

| Nhóm | Text nằm ở đâu | Cách lấy |
| --- | --- | --- |
| **1. Text có sẵn** (TXT/MD) | Chính nội dung file là chuỗi ký tự | **Decode** bảng mã |
| **2. Text trong cấu trúc** (PDF text, DOCX) | Nhúng trong định dạng phức tạp | **Bóc tách** theo đặc tả định dạng |
| **3. Không có text** (ảnh, PDF scan) | Chỉ có pixel, KHÔNG có chữ | **OCR**: suy ra chữ từ hình ảnh |

Toàn bộ luồng trong project:

```mermaid
flowchart TD
    A["File trong data/inbox"] --> B{"Đuôi file?"}
    B -->|".txt / .md"| C["Decode UTF-8"]
    B -->|".pdf"| D{"Có text layer?"}
    B -->|".docx"| E["Đọc XML trong ZIP"]
    B -->|"ảnh (.png/.jpg...)"| F["OCR"]
    D -->|"Có"| G["Trích text layer (pypdf)"]
    D -->|"Không (bản scan)"| H["Render trang → ảnh → OCR"]
    C --> N["Chuẩn hóa Unicode NFC"]
    G --> N
    E --> N
    H --> N
    F --> N
    N --> O["plain text (list[str])"]
    O --> P["→ Chunking → Embedding → Qdrant"]
```

> [!tip] Điểm chung quan trọng
> Mọi nhánh đều kết thúc ở **cùng một dạng**: `list[str]` (danh sách block text) đã **chuẩn hóa NFC**. Nhờ vậy các bước sau (chunk/embed) không cần biết file gốc là gì.

---

## 1. TXT / MD — cơ chế đơn giản nhất

File `.txt`/`.md` **bản thân đã là plain text**: từng byte trong file, khi decode bằng UTF-8, ra thẳng chuỗi ký tự. Markdown (`.md`) cũng chỉ là text thường có thêm ký hiệu (`#`, `*`) — với mục đích embed, ta coi như text thô.

> [!example] Áp dụng — `src/app/services/reader_service.py`
> Đọc byte của file → decode **UTF-8** → chuẩn hóa **NFC** → strip. Không cần thư viện parse nào. Nếu sau khi strip mà rỗng → coi như file rỗng, bỏ qua.

Cơ chế duy nhất cần đúng ở đây là **chọn đúng bảng mã** (UTF-8). #encoding

---

## 2. PDF text-based — bóc "text layer"

> [!abstract] PDF thực sự lưu gì?
> PDF **không** lưu văn bản như một đoạn text liền mạch. Nó là một ngôn ngữ mô tả **trang in**: "đặt **glyph** (hình vẽ của một ký tự) của font X, cỡ Y, tại toạ độ (x, y)". Nội dung nằm trong **content stream** gồm các **toán tử vẽ chữ** như `Tj` / `TJ`.

Vấn đề: glyph là *hình dạng*, không phải *ký tự*. Làm sao biết glyph này là chữ "A"? Nhờ **`ToUnicode CMap`** — một bảng ánh xạ *mã glyph → code point Unicode* nhúng trong PDF. Thư viện parse:

1. Đọc content stream, lấy chuỗi glyph theo thứ tự vẽ.
2. Tra `ToUnicode CMap` để đổi mỗi glyph → ký tự Unicode.
3. Dựa vào **toạ độ** để suy ra khoảng trắng và ngắt dòng (vì PDF **không có khái niệm "từ" hay "dòng"** — chỉ có vị trí).

> [!warning] Vì sao PDF "khó" và đôi khi trích ra text lộn xộn
> - Nếu PDF **thiếu `ToUnicode CMap`** (font nhúng lạ), glyph không map được → ra ký tự rác hoặc rỗng.
> - Vì text được suy ra từ **toạ độ**, bố cục nhiều cột / bảng có thể bị trộn thứ tự.
> - Khoảng trắng giữa từ là *suy đoán* từ khoảng cách, không phải ký tự thật.

> [!example] Áp dụng — `parse_pdf` (thư viện `pypdf==5.1.0`)
> Duyệt `PdfReader(path).pages`, gọi `page.extract_text()` cho **từng trang** → mỗi trang là một block text. Trang nào rỗng thì bỏ. File hỏng (`PdfReadError`) → ghi cảnh báo và báo lỗi để bỏ qua file, không làm sập cả job.

#pdf

---

## 3. PDF scan — không có text layer → chuyển sang OCR

Không phải PDF nào cũng có glyph text. **PDF bản scan** (chụp/scan giấy) thực chất là **ảnh nhét trong vỏ PDF**: mỗi trang là một bức ảnh, **không có content stream chữ**, không có `ToUnicode`. Trích text layer sẽ ra **rỗng**.

> [!abstract] Cơ chế phát hiện & fallback
> Không có cờ "đây là bản scan" đáng tin. Cách nhận biết thực dụng: **thử trích text layer trước**; nếu **mọi trang đều rỗng** → kết luận là bản scan (hoặc PDF không có text) → **chuyển sang OCR**.

Để OCR được, phải biến trang PDF thành **ảnh bitmap** đã: đây là bước **render**. Công cụ `poppler` (qua `pdf2image`) vẽ lại từng trang thành ảnh ở độ phân giải `OCR_DPI`, rồi đưa ảnh đó cho OCR (xem [[#6. OCR — biến ảnh thành chữ]]).

> [!example] Áp dụng — `parse_pdf` → `ocr_service.ocr_pdf`
> Khi text layer rỗng và `OCR_ENABLED=true`: `pdf2image.convert_from_path(path, dpi=OCR_DPI)` render trang → ảnh, rồi OCR từng ảnh. Cần binary hệ thống **`poppler-utils`** (cài trong `Dockerfile`). Nếu `OCR_ENABLED=false` → trả rỗng như PDF thường.

#pdf #ocr

---

## 4. DOCX — đọc XML trong file ZIP

> [!abstract] DOCX thực chất là một file ZIP
> Đổi đuôi `.docx` thành `.zip` và giải nén, bạn sẽ thấy một cây thư mục **XML** — đây là chuẩn **OOXML** (Office Open XML). Nội dung chữ nằm ở **`word/document.xml`**.

Cấu trúc XML của phần thân (đơn giản hóa):

```xml
<w:body>
  <w:p>                      <!-- paragraph: một đoạn -->
    <w:r>                    <!-- run: một mẩu cùng định dạng -->
      <w:t>Xin chào</w:t>    <!-- text: chữ thật nằm ở đây -->
    </w:r>
  </w:p>
  <w:tbl> ... </w:tbl>       <!-- table: bảng, chứa ô, ô lại chứa <w:p> -->
</w:body>
```

Cơ chế trích: **giải nén ZIP → parse cây XML → gom nội dung các thẻ `<w:t>`**, ghép theo paragraph. Vì chữ nằm ở text node có cấu trúc rõ ràng, DOCX trích **sạch hơn PDF nhiều** — có sẵn ranh giới đoạn, không phải suy đoán từ toạ độ.

> [!example] Áp dụng — `parse_docx` (thư viện `python-docx==1.1.2`)
> Duyệt `document.paragraphs` (mỗi paragraph → 1 block) **và** `document.tables` → duyệt từng `row`/`cell` để không bỏ sót chữ trong bảng. Bỏ block rỗng, chuẩn hóa NFC.

#docx #ooxml

---

## 5. Ảnh — cửa ngõ vào OCR

Ảnh (`.png/.jpg/.jpeg/.tiff/.bmp`) là **lưới điểm ảnh (pixel)** thuần túy — hoàn toàn **không chứa ký tự** nào. Muốn có text, chỉ còn cách **suy ra chữ từ hình ảnh**: đó chính là **OCR**. Ảnh được mở bằng **Pillow (PIL)** rồi đưa thẳng vào pipeline OCR ở mục 6.

> [!example] Áp dụng — `parse_image` → `ocr_service.ocr_image`
> `PIL.Image.open(path)` → tiền xử lý → Tesseract. Ra text thì trả `["<text>"]`; ảnh không có chữ → `[]` (không lỗi).

---

## 6. OCR — biến ảnh thành chữ

**OCR** (Optical Character Recognition) = nhận dạng ký tự quang học: nhìn ảnh, đoán ra chuỗi ký tự. Project dùng engine **Tesseract** (qua `pytesseract`).

### 6.1 Trực quan trước (nắm ý tưởng)

> [!tip] Hình dung đơn giản
> 1. Ảnh là một **lưới pixel** sáng/tối.
> 2. Máy **khoanh vùng** đâu là chữ, đâu là nền → tách ra từng **dòng**, từng **chữ**.
> 3. Với mỗi vùng chữ, máy **so hình dạng** với những gì đã học để đoán "đây là ký tự nào".
> 4. **Ghép** các ký tự lại thành từ, thành dòng → ra text.

Bốn ý trên tương ứng 4 bước kỹ thuật dưới đây.

### 6.2 Tiền xử lý ảnh (giúp máy "nhìn" rõ hơn)

Ảnh gốc thường nhiễu, nghiêng sáng, nền bẩn → nhận diện sai. Nên **làm sạch trước**:

- **Grayscale** — bỏ màu, chỉ giữ độ sáng: chữ vốn phân biệt bằng đậm/nhạt, màu chỉ gây nhiễu.
- **Autocontrast** — kéo giãn tương phản để chữ **đen rõ**, nền **trắng rõ**.
- **Binarize (nhị phân hóa)** — ép mỗi pixel về **hẳn đen hoặc hẳn trắng** theo một ngưỡng (project dùng ngưỡng **180**): tốt cho scan nền sạch tương phản cao, nhưng **hại** với scan mờ (mất nét).

> [!example] Áp dụng — `_preprocess` trong `ocr_service.py`
> Bật/tắt qua `OCR_PREPROCESS` (grayscale + autocontrast) và `OCR_BINARIZE` (ngưỡng 180). Mặc định preprocess bật, binarize tắt.

### 6.3 Page segmentation — tách bố cục (PSM)

Trước khi đọc chữ, Tesseract phải **hiểu bố cục trang**: đâu là khối văn bản, chia thành **dòng**, mỗi dòng thành **từ/ký tự**. Tham số điều khiển việc này là **PSM** (Page Segmentation Mode).

> [!note] `OCR_PSM=3` (auto)
> PSM=3 để Tesseract **tự động** phân tích bố cục đầy đủ — hợp với đa số tài liệu nhiều đoạn. Nếu ảnh chỉ là *một khối text đồng nhất* thì PSM=6 có thể tốt hơn. Chọn sai PSM là nguyên nhân phổ biến khiến OCR ra lộn xộn.

### 6.4 Nhận diện ký tự — mạng LSTM + CTC (đi sâu)

Đây là "trái tim" của OCR hiện đại. Tesseract 4/5 **không** cắt rời từng ký tự rồi so khớp mẫu (cách cũ, dễ sai khi chữ dính nhau). Thay vào đó nó dùng **mạng nơ-ron hồi quy LSTM**:

> [!abstract] Vì sao LSTM đọc *cả dòng theo chuỗi*
> - **LSTM** (Long Short-Term Memory) là mạng nơ-ron xử lý **chuỗi tuần tự** và **nhớ ngữ cảnh** hai bên. Nó quét ảnh dòng chữ từ trái sang phải như mắt người đọc.
> - Nhờ nhớ ngữ cảnh, nó xử lý tốt chữ **dính nhau, nghiêng, khác cỡ** — những chỗ mà việc cắt rời từng ký tự thất bại.
>
> Nhưng có một khó khăn: ảnh dòng chữ dài (nhiều cột pixel) phải khớp với chuỗi ký tự **ngắn hơn** và ta **không biết trước** mỗi ký tự chiếm bao nhiêu cột pixel. Giải pháp là **CTC**:

> [!abstract] CTC — căn chỉnh pixel ↔ ký tự
> **CTC** (Connectionist Temporal Classification) cho phép mạng dự đoán một ký tự (hoặc "khoảng trống") cho **mỗi cột pixel**, rồi **gộp các dự đoán trùng lặp liền nhau** lại thành ký tự cuối cùng. Nhờ vậy không cần cắt ảnh thành từng ô ký tự trước — mạng tự học ranh giới. Ví dụ chuỗi cột dự đoán `H-H-e-e-e-l-l-o` → gộp thành `Helo`... (CTC dùng ký hiệu trống để tách chữ đôi như `ll`).

> [!example] Áp dụng — `OCR_OEM=1`
> **OEM** (OCR Engine Mode) chọn engine. `OEM=1` = **chỉ dùng LSTM** (mạng nơ-ron) — chính xác nhất cho văn bản thường, kể cả tiếng Việt có dấu.

### 6.5 Mô hình ngôn ngữ + từ điển

Nhận diện hình ảnh đôi khi **nhập nhằng** (chữ `rn` giống `m`, `0` giống `O`). Tesseract dùng thêm **mô hình ngôn ngữ + từ điển** của từng ngôn ngữ để **chọn phương án hợp lý nhất** theo văn cảnh — đây là lý do phải nạp đúng gói ngôn ngữ.

> [!example] Áp dụng — `OCR_LANGUAGES=vie+eng`
> Nạp đồng thời model **tiếng Việt** + **tiếng Anh** (binary `tesseract-ocr-vie`, `tesseract-ocr-eng` trong `Dockerfile`) → đọc tốt tài liệu song ngữ. Thêm `preserve_interword_spaces=1` để **giữ khoảng trắng** giữa các từ đúng như bản gốc.

### 6.6 DPI ảnh hưởng thế nào

**DPI** (dots per inch) = số pixel trên mỗi inch khi **render PDF scan → ảnh**. DPI cao → mỗi ký tự có **nhiều pixel** hơn → mạng nhìn rõ nét → **chính xác hơn**, nhưng ảnh nặng → **chậm và tốn RAM** hơn.

> [!example] Áp dụng — `OCR_DPI=400`
> Project chọn **400 DPI** (thay vì mặc định 300). Kết quả kiểm chứng trên scan tiếng Việt (xem [[parsing_changes|docs/parsing_changes.md]]): 300 DPI ra lỗi dấu như `dam bảo`, `cham điểm`; **400 DPI + grayscale + autocontrast** cho `đảm bảo`, `chấm điểm` đúng dấu. Đánh đổi: chậm/tốn RAM ~1.5–2× → tinh chỉnh qua `.env` để cân bằng.

#tesseract #ocr

---

## 7. Chuẩn hóa Unicode (NFC) — bước cuối bắt buộc

Sau khi trích được text từ *bất kỳ* nguồn nào, project luôn chạy **một bước chuẩn hóa Unicode về dạng NFC**. Đây là chi tiết dễ bị bỏ qua nhưng cực quan trọng với **tiếng Việt**.

> [!abstract] Vì sao "ế" có thể có hai cách lưu
> Unicode cho phép biểu diễn cùng một chữ có dấu theo **hai cách**:
> - **NFC (precomposed):** một code point duy nhất cho cả chữ + dấu, ví dụ `ế` = `U+1EBF`.
> - **NFD (decomposed):** chữ nền + các **dấu tổ hợp (combining chars)** rời, ví dụ `e` + `◌̂` + `◌́`.
>
> Nhìn trên màn hình **giống hệt nhau**, nhưng với máy tính là **hai chuỗi byte khác nhau**. Nếu không chuẩn hóa, cùng một từ nhưng lưu hai kiểu sẽ bị coi là **khác nhau** khi so khớp / [[Embeddings|embed]] / [[Chunking|chunk]] / search → giảm độ chính xác của [[RAG]].

> [!example] Áp dụng — `unicodedata.normalize("NFC", text)`
> Gọi ở **mọi** parser (`reader_service`, `parser_service`, `ocr_service`) ngay sau khi có text thô. Đưa tất cả về **một dạng NFC nhất quán** trước khi xuống pipeline.

#unicode

---

## 8. Bảng tổng hợp: Định dạng → Cơ chế → Công cụ

| Định dạng | Text nằm ở đâu | Cơ chế trích | Thư viện / binary |
| --- | --- | --- | --- |
| `.txt` / `.md` | Chính file, dạng ký tự | **Decode** UTF-8 | (chuẩn thư viện Python) |
| `.pdf` (text) | Content stream: glyph + `ToUnicode` | Trích **text layer**, map glyph→Unicode | `pypdf` |
| `.pdf` (scan) | Chỉ là ảnh nhúng | Render trang→ảnh rồi **OCR** | `pdf2image` + `poppler` + Tesseract |
| `.docx` | `word/document.xml` (`<w:t>`) trong ZIP | Giải nén ZIP, **duyệt cây XML** | `python-docx` |
| Ảnh | Pixel, không có chữ | **OCR** (preprocess→segment→LSTM/CTC→dict) | `Pillow` + `pytesseract` + `tesseract` |
| *(mọi loại)* | — | **Chuẩn hóa NFC** cuối cùng | `unicodedata` |

---

## 9. Tổng kết

> [!summary] Ba nhóm cơ chế, một đích đến
> - **Decode** (TXT/MD): text đã có sẵn, chỉ cần đúng **bảng mã**.
> - **Bóc tách cấu trúc** (PDF text, DOCX): text nhúng trong định dạng phức tạp — PDF ánh xạ **glyph→Unicode** theo toạ độ, DOCX **duyệt XML** trong ZIP.
> - **OCR** (ảnh, PDF scan): không có chữ → **suy ra từ pixel** qua chuỗi *tiền xử lý → phân vùng → LSTM+CTC → mô hình ngôn ngữ*.
>
> Dù cơ chế khác nhau, mọi nhánh đều quy về **`list[str]` đã chuẩn hóa NFC**, sẵn sàng cho [[Chunking]] → [[Embeddings]] → [[Qdrant]].

---

## Liên kết / Xem thêm

- [[Chunking]] — bước tiếp theo: chia plain text thành chunk
- [[Embeddings]] — biến chunk thành vector
- [[RAG]] — bức tranh tổng thể pipeline
- [[Async Jobs Celery]] — parser được gọi bên trong Celery task ingest
- [[Qdrant]] — nơi lưu vector cuối cùng
- Khái niệm nền: [[Unicode]] · [[OCR]] · [[PDF]] · [[OOXML]] · [[Encoding]]
