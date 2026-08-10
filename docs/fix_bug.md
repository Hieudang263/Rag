

# --- Source: infra_outage_testing_guide.md ---

# Hướng Dẫn Test: Điều Gì Xảy Ra Khi Redis/Kafka/Qdrant Sập

Tài liệu này giải thích **hành vi thực tế** của hệ thống khi bạn chủ động tắt
từng thành phần hạ tầng (Redis, Kafka, Qdrant) trong lúc đang chạy — để biết
đường test đúng chỗ, xem đúng log, và không hoảng khi thấy hành vi "lạ" (một
số thứ là **thiết kế có chủ đích**, không phải bug).

> Đây là tài liệu vận hành đi kèm 3 fix hardening đã triển khai (health-gate
> Redis, retry Kafka theo connector, DLQ replay cho Qdrant). Nếu bạn thấy hành
> vi khác với mô tả ở đây, đó là dấu hiệu có regression — báo lại ngay.

---

## 🧭 Bảng tổng quan (đọc trước khi test)

| Hạ tầng | File vẫn lên Qdrant được không? | Cơ chế tự phục hồi | Cần tay chân gì không? |
|---|---|---|---|
| **Redis** | ✅ Có (chỉ mất job tracking/dashboard) | Tự động, ngay khi Redis sống lại | Không |
| **Kafka** | ⚠️ Tùy connector | gdrive/s3 tự động; email tự động (≤ vài phút); file-watcher tự động (~5s); **telegram KHÔNG tự động** | Telegram: người dùng phải gửi lại |
| **Qdrant** | ⚠️ Tùy thời gian sập | Sập <13s: tự động ngay. Sập tới ~21 phút: tự động qua DLQ replay (3'/6'/12'). Sập lâu hơn: KHÔNG | Sau 3 lần replay thất bại: phải nạp lại thủ công |

---

## 1️⃣ Redis sập

### Cách ngắt
```bash
docker compose stop redis
```

### Điều gì xảy ra
- **Luồng chính (parse → embed → upsert Qdrant) không bị ảnh hưởng** — file vẫn
  lên Qdrant bình thường nếu bạn trigger ingest trong lúc Redis chết, **miễn là
  Kafka/Qdrant vẫn sống**.
- `ingest-worker` tự phát hiện Redis chết trong vòng ~3 giây và **pause nhận
  message mới** từ Kafka (không xử lý "chui" mất job_id) — nhưng vẫn giữ kết
  nối consumer group bình thường, **không bị rebalance**.
- Dashboard (WebSocket `/ws/pipeline-status`) đứng hình — không còn cập nhật
  realtime vì kênh pub/sub nằm ở Redis.
- `GET /jobs`, `GET /metrics/dlq`, health check sẽ báo lỗi hoặc dữ liệu cũ.
- Nếu bạn gọi `POST /ingest/run` **trong lúc Redis đang chết**: request sẽ
  **fail ngay lập tức** (`FolderBusyError`/lỗi tạo job) — không tạo job, không
  phát event nào. Đây là chủ đích (fail-closed cho batch job).

### Log cần xem
Trong log `ingest-worker`:
```
Redis mất kết nối — TẠM DỪNG nhận message mới (pause partition) cho tới khi Redis sống lại.
```
(chỉ in **đúng 1 lần** lúc mất, không spam)

### Khôi phục
```bash
docker compose start redis
```
Trong vòng ~3 giây, log sẽ in:
```
Redis đã hồi phục — tiếp tục tiêu thụ Kafka.
```
Mọi message đã tồn đọng trong Kafka (nếu bạn có up file lúc Redis chết qua
connector nào đó không cần job_id, ví dụ file-watcher/gdrive/s3) sẽ được xử lý
tiếp — **không mất**.

### Cách test cụ thể
1. `docker compose stop redis`
2. Copy 1 file vào `data/inbox/` (dùng file-watcher, không qua `/ingest/run`)
3. Xem log `ingest-worker` — sẽ thấy dòng "TẠM DỪNG nhận message mới"
4. `docker compose start redis`
5. Xem log lại — sẽ thấy "đã hồi phục", rồi thấy file được xử lý và lên Qdrant
   (kiểm bằng `GET /metrics/basic` hoặc dashboard)

### Việc KHÔNG nên làm khi test
Đừng gọi `POST /ingest/run` lúc Redis đang tắt rồi mong nó chạy — nó **sẽ báo
lỗi ngay**, đây là hành vi đúng, không phải bug.

---

## 2️⃣ Kafka sập

Đây là kịch bản có hành vi **khác nhau theo từng connector** — quan trọng nhất
cần nhớ.

### Cách ngắt
```bash
docker compose stop kafka
```

### Bảng hành vi theo connector

| Connector | Test bằng cách nào | Kỳ vọng sau khi bật Kafka lại |
|---|---|---|
| **file-watcher** (copy file vào `data/inbox/`) | Copy file trong lúc Kafka tắt | File tự lên Qdrant trong ~5 giây sau khi Kafka sống lại — **không cần restart container** |
| **gdrive** | Đổi 1 file trong Drive lúc Kafka tắt | Vòng poll kế tiếp (hoặc webhook) tự phát hiện lại, tự phục hồi hoàn toàn |
| **s3** | Upload file lên bucket lúc Kafka tắt | SQS giữ message, tự redeliver, tự phục hồi hoàn toàn |
| **email** | Gửi 1 mail (nhiều đính kèm) đúng lúc Kafka tắt | Vòng IDLE kế tiếp (gần như ngay lập tức) tự thử lại **toàn bộ** mail, kể cả đính kèm đã gửi được trước đó. Tối đa 3 lần thử, nếu vẫn lỗi thì log ERROR và **bỏ mail đó** |
| **telegram** | Gửi file cho bot lúc Kafka tắt | ⚠️ **KHÔNG tự phục hồi** — bot sẽ trả lời ngay 1 tin nhắn báo lỗi (`⚠️ Lỗi hệ thống, chưa nhận được '<file>'. Vui lòng gửi lại.`). Bạn phải tự gửi lại file sau khi Kafka sống |

### Log cần xem

**file-watcher:**
```
Không phát được event cho '<path>': ... — sẽ thử lại sau 5s.
```

**email** (log trong `scheduler`):
```
EmailWatch: mail uid=<uid> lỗi giữa chừng (...) — giữ lại để thử lại, KHÔNG đánh dấu \Seen.
```
Nếu lỗi 3 lần liên tiếp cho cùng 1 mail:
```
EmailWatch: mail uid=<uid> ('<message-id>') thất bại 3 lần — BỎ QUA HẲN, người gửi cần gửi lại.
```

**telegram**: không có log đặc biệt phía server ngoài `TelegramWatch: gửi Kafka lỗi cho '<file>': ...` — tín hiệu quan trọng nhất là **tin nhắn trong chat Telegram**.

### Cách test cụ thể (khuyên làm theo thứ tự này)

1. `docker compose stop kafka`
2. Copy file vào `data/inbox/` (test file-watcher)
3. Gửi file cho bot Telegram (test telegram) — xem có tin nhắn lỗi trong chat không
4. Gửi 1 email có 2-3 file đính kèm, tiêu đề `INGEST ...` (test email)
5. `docker compose start kafka`
6. Đợi vài giây, kiểm tra:
   - File ở bước 2: đã lên Qdrant chưa (nên có, tự động)
   - Telegram: gửi lại file thủ công (vì bước 3 sẽ KHÔNG tự phục hồi)
   - Email: đợi tới vòng IDLE tiếp theo, kiểm tra đủ số file đính kèm đã lên Qdrant chưa

---

## 3️⃣ Qdrant sập

Có **2 lớp retry khác nhau** — cần phân biệt để không test sai kỳ vọng thời gian:

- **Lớp 1 (trong-tiến-trình, ~13 giây):** `ingest-worker` tự retry tại chỗ tối
  đa 3 lần (backoff `1s → 2s → 4s`, trần 10s) khi đang xử lý 1 file — dành cho
  Qdrant "khục khặc" chớp nhoáng. Không cần làm gì, tự êm.
- **Lớp 2 (ngoài tiến trình, tới ~21 phút):** nếu Qdrant sập lâu hơn lớp 1 chịu
  được, file rơi vào **DLQ**, và `scheduler` sẽ **tự phát lại** theo lịch
  **3 phút → 6 phút → 12 phút** (tổng 3 lần, ~21 phút). Sau lần thứ 3 vẫn lỗi
  → **dừng hẳn, coi như mất file, log ERROR rõ ràng, bạn phải tự nạp lại**.

### Cách ngắt
```bash
docker compose stop qdrant
```

### Cách test lớp 1 (retry ngắn, tự động, không cần chờ lâu)
1. `docker compose stop qdrant`
2. Trigger ingest 1 file
3. `docker compose start qdrant` **trong vòng ~13 giây**
4. File vẫn lên Qdrant bình thường — không có gì rơi vào DLQ

### Cách test lớp 2 (DLQ replay — cần kiên nhẫn hoặc rút ngắn để test)

**Test đầy đủ (mất ~21 phút, đáng làm ít nhất 1 lần):**
1. `docker compose stop qdrant` và **để tắt luôn trong suốt bài test**
2. Trigger ingest 1 file
3. Sau ~13s, log `ingest-worker` sẽ in:
   ```
   Đẩy '<file>' sang DLQ [reason=qdrant_unavailable]: ...
   dlq_replay: '<doc_id>' lỗi Qdrant (lần 1/3) — thử lại sau 3 phút.
   ```
4. Đợi 3 phút → log `scheduler`:
   ```
   dlq_replay: đã phát lại '<doc_id>' (lần 1/3).
   ```
   rồi lại thấy DLQ lần 2 với "thử lại sau 6 phút"
5. Đợi 6 phút → tương tự, "thử lại sau 12 phút"
6. Đợi 12 phút → log ERROR cuối:
   ```
   dlq_replay: '<doc_id>' đã retry đủ 3 lần vẫn lỗi Qdrant — DỪNG HẲN, coi như MẤT FILE. Người dùng cần tự gửi/nạp lại.
   ```
7. Kiểm tra hàng đợi đã sạch:
   ```bash
   docker compose exec redis redis-cli ZCARD dlq_replay:queue   # phải = 0
   ```

**Test rút gọn (khuyên dùng để verify nhanh, không cần chờ 21 phút):**
- Làm bước 1-3 ở trên, xác nhận log "reason=qdrant_unavailable" + "thử lại sau
  3 phút" xuất hiện đúng — đây là phần quan trọng nhất để verify (phân loại lỗi
  đúng). Sau đó `docker compose start qdrant` ngay để không phải đợi hết chu kỳ.
- Muốn test "tự phục hồi giữa chừng": `docker compose start qdrant` **trong
  vòng 3 phút đầu** (trước lần replay 1) → xác nhận file lên Qdrant ở lần
  replay đầu tiên, **không cần đợi hết cả 3 lần**.

### Log/lệnh kiểm tra hữu ích
```bash
# Xem còn bao nhiêu file đang chờ replay
docker compose exec redis redis-cli ZRANGE dlq_replay:queue 0 -1 WITHSCORES

# Xem chi tiết 1 item (thay <doc_id> bằng ID thật lấy từ log)
docker compose exec redis redis-cli HGETALL dlq_replay:item:<doc_id>

# Xem log DLQ tổng quan qua API (có field "reason")
curl -s http://127.0.0.1:8000/metrics/dlq | jq
```

### Phân biệt lỗi để không hiểu nhầm
Không phải MỌI lỗi khi ingest đều được replay. Chỉ **`reason=qdrant_unavailable`**
(Qdrant sập/quá tải thật — mất kết nối, 502/503/504) mới vào diện replay 3'/6'/12'.
Các lý do khác **không** được replay tự động (đúng thiết kế, không phải thiếu sót):

| `reason` | Ý nghĩa | Có replay không? |
|---|---|---|
| `qdrant_unavailable` | Qdrant sập/quá tải thật | ✅ Có, 3 lần, 3'/6'/12' |
| `qdrant_rejected` | Qdrant từ chối request (payload/schema sai — lỗi code/data) | ❌ Không — retry cũng vô ích |
| `file_corrupt` | File hỏng, không đọc được | ❌ Không — retry cũng vô ích |
| `other_infra_error` | Hạ tầng khác chết (vd Ollama) | ❌ Không — ngoài phạm vi hiện tại |

Test nhanh cho hàng "không replay": tắt Qdrant, trigger ingest 1 file **PDF cố
tình hỏng** (byte rác) → log sẽ ra `reason=file_corrupt`, và
`redis-cli ZCARD dlq_replay:queue` phải **= 0** (không có gì được đăng ký replay).

---

## 🎯 Cheat sheet — lệnh ngắt/bật nhanh

```bash
# Ngắt từng cái
docker compose stop redis
docker compose stop kafka
docker compose stop qdrant

# Ngắt cả 3 cùng lúc (test compound-failure — xem mục Giới hạn bên dưới)
docker compose stop redis kafka qdrant

# Bật lại
docker compose start redis kafka qdrant

# Theo dõi log realtime trong lúc test
docker compose logs -f ingest-worker scheduler file-watcher
```

---

## ⚠️ Giới hạn đã biết (không phải bug, đừng báo lại những cái này)

1. **Redis + Qdrant cùng chết một lúc**: cơ chế đếm/lịch của DLQ replay nằm
   trong Redis — nếu Redis cũng chết đúng lúc Qdrant chết, file sẽ rơi thẳng
   vào DLQ vĩnh viễn (không được đăng ký replay), giống hành vi cũ trước khi
   có fix này. Đây là rủi ro đã biết trước, chưa xử lý.
2. **Job batch bị lệch counter nếu file của nó được replay muộn**: nếu 1 file
   thuộc `job_id` nào đó rơi DLQ rồi được replay thành công sau vài phút, số
   liệu `docs_processed`/`docs_total` của job đó (đã finalize `failed` từ
   trước) có thể lệch nhẹ trên dashboard. Vector vẫn lên Qdrant đúng, chỉ số
   liệu hiển thị job cũ có thể sai.
3. **File-watcher sập cùng lúc Kafka sập**: nếu container `file-watcher` (khác
   với Kafka) tự nó chết/restart trong lúc đang chờ retry, các file đang chờ
   trong bộ nhớ (`_pending`) mất — nhưng `_startup_rescan()` lúc restart sẽ
   quét lại toàn bộ nên không mất vĩnh viễn, chỉ trễ tới lần restart kế tiếp.
4. **Telegram không có cơ chế tự động nào** — đây là chủ đích thiết kế (file
   tham chiếu qua Telegram có thời hạn, retry tự động không đáng tin bằng báo
   lỗi ngay để người dùng gửi lại).
5. **Ollama sập** không nằm trong phạm vi 3 kịch bản này — lỗi sẽ rơi vào DLQ
   với `reason=other_infra_error` và **không** được replay tự động.
