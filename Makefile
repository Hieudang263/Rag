# ==============================================================================
#  Document Ingestion Pipeline with Monitoring — Makefile
#  Khởi động, vận hành và kiểm thử toàn bộ stack (Qdrant + Ollama + Redis +
#  API + Kafka workers) bằng các lệnh ngắn gọn.
#
#  Lệnh một-chạm:   make up      (dựng stack → pull model → ingest → sẵn sàng)
#  Xem tất cả:      make help
# ==============================================================================

SHELL := /bin/bash
.DEFAULT_GOAL := help

-include .env

# ── Cấu hình (override được: `make up LLM_MODEL=...`) ─────────────────────────
COMPOSE          ?= docker compose --profile webhook --profile s3
OLLAMA_CONTAINER ?= fpt-ollama
API_URL          ?= http://127.0.0.1:8000
QDRANT_URL       ?= http://127.0.0.1:6333
LLM_MODEL        ?= $(or $(OLLAMA_LLM_MODEL),qwen2.5:3b-instruct)
EMBED_MODEL      ?= $(or $(OLLAMA_EMBED_MODEL),nomic-embed-text)
COLLECTION       ?= documents
HEALTH_TIMEOUT   ?= 180   # giây chờ stack healthy
INGEST_TIMEOUT   ?= 600   # giây chờ ingest xong

# Màu cho log
CYAN  := \033[36m
GREEN := \033[32m
YELL  := \033[33m
RED   := \033[31m
NC    := \033[0m

.PHONY: help up down stop restart rebuild ps logs logs-api logs-ingest-worker \
        logs-watcher logs-scheduler logs-kafka \
        check models ensure-collection ingest reindex wait-health \
        ui-up ui-down logs-ui dash-dev dash-build \
        test lint fmt shell-api clean

## help: Hiển thị danh sách lệnh
help:
	@printf "$(CYAN)Document Ingestion Pipeline — Makefile$(NC)\n\n"
	@printf "Lệnh một-chạm: $(GREEN)make up$(NC)\n\n"
	@grep -E '^## ' $(MAKEFILE_LIST) | sed 's/## /  /' | \
		awk -F': ' '{printf "  $(GREEN)%-18s$(NC) %s\n", $$1, $$2}'

# ── Một-chạm ─────────────────────────────────────────────────────────────────
## up: Dựng toàn bộ stack → pull model → ingest → sẵn sàng dùng ngay
up: check dirs
	@printf "$(CYAN)[1/5] Build & khởi động stack...$(NC)\n"
	@$(COMPOSE) up -d --build
	@$(MAKE) --no-print-directory wait-health
	@$(MAKE) --no-print-directory models
	@$(MAKE) --no-print-directory ingest
	@printf "$(GREEN)✔ Sẵn sàng! API: $(API_URL)/docs$(NC)\n"

## dirs: Tạo sẵn các thư mục bind-mount (nếu thiếu, Docker tạo với quyền root)
dirs:
	@mkdir -p data/inbox/openwebui data/inbox/manual data/gdrive data/s3 data/email data/telegram

## check: Kiểm tra Docker daemon sẵn sàng
check:
	@command -v docker >/dev/null 2>&1 || { printf "$(RED)✗ Docker chưa cài / không có trong PATH.$(NC)\n"; exit 1; }
	@$(COMPOSE) version >/dev/null 2>&1 || { printf "$(RED)✗ 'docker compose' không khả dụng.$(NC)\n"; exit 1; }
	@docker info >/dev/null 2>&1 || { printf "$(RED)✗ Docker daemon chưa chạy. Hãy bật Docker Desktop.$(NC)\n"; exit 1; }
	@printf "$(GREEN)✔ Docker sẵn sàng.$(NC)\n"

## wait-health: Chờ Qdrant + Ollama + Redis + Kafka + API healthy
wait-health:
	@printf "$(CYAN)[2/5] Chờ dịch vụ healthy (tối đa $(HEALTH_TIMEOUT)s)...$(NC)\n"
	@deadline=$$(( $$(date +%s) + $(HEALTH_TIMEOUT) )); \
	until [ "$$(docker inspect -f '{{.State.Health.Status}}' fpt-qdrant 2>/dev/null)" = "healthy" ]; do \
		[ $$(date +%s) -ge $$deadline ] && { printf "$(RED)✗ Qdrant không lên.$(NC)\n"; exit 1; }; sleep 3; done; \
	printf "  $(GREEN)• Qdrant OK$(NC)\n"; \
	until docker exec $(OLLAMA_CONTAINER) ollama list >/dev/null 2>&1; do \
		[ $$(date +%s) -ge $$deadline ] && { printf "$(RED)✗ Ollama không lên.$(NC)\n"; exit 1; }; sleep 3; done; \
	printf "  $(GREEN)• Ollama OK$(NC)\n"; \
	until docker exec fpt-kafka bash -c "cat < /dev/null > /dev/tcp/127.0.0.1/9092" >/dev/null 2>&1; do \
		[ $$(date +%s) -ge $$deadline ] && { printf "$(RED)✗ Kafka không lên.$(NC)\n"; exit 1; }; sleep 3; done; \
	printf "  $(GREEN)• Kafka KRaft OK$(NC)\n"; \
	until curl -sf -m 2 $(API_URL)/health >/dev/null 2>&1; do \
		[ $$(date +%s) -ge $$deadline ] && { printf "$(RED)✗ API không lên.$(NC)\n"; exit 1; }; sleep 3; done; \
	printf "  $(GREEN)• API OK$(NC)\n"

## models: Kiểm tra & pull model Ollama (LLM + embedding) nếu còn thiếu
models:
	@printf "$(CYAN)[3/5] Kiểm tra model Ollama...$(NC)\n"
	@for m in $(LLM_MODEL) $(EMBED_MODEL); do \
		if docker exec $(OLLAMA_CONTAINER) ollama list 2>/dev/null | grep -q "$$m"; then \
			printf "  $(GREEN)• %s đã có$(NC)\n" "$$m"; \
		else \
			printf "  $(YELL)• Đang pull %s ...$(NC)\n" "$$m"; \
			docker exec $(OLLAMA_CONTAINER) ollama pull "$$m"; \
		fi; \
	done

## ensure-collection: Tạo collection Qdrant (dense+sparse) nếu chưa có
ensure-collection:
	@docker exec fpt-api python -c "from app.clients.qdrant_client import QdrantClient; QdrantClient().ensure_collection(); print('collection OK')"

## ingest: Nạp tài liệu trong INGEST_FOLDER rồi chờ job hoàn tất
ingest: ensure-collection
	@printf "$(CYAN)[4/5] Ingest tài liệu...$(NC)\n"
	@job=$$(curl -s -X POST $(API_URL)/ingest/run | python3 -c "import sys,json; data=json.load(sys.stdin); print(data.get('job_id') or data.get('active_job_id') or '')" 2>/dev/null); \
	if [ -z "$$job" ]; then printf "$(YELL)⚠ Đã có job ingest đang chạy hoặc không có file mới.$(NC)\n"; exit 0; fi; \
	printf "  job_id=%s — đang xử lý...\n" "$$job"; \
	deadline=$$(( $$(date +%s) + $(INGEST_TIMEOUT) )); \
	while :; do \
		st=$$(curl -sf $(API_URL)/jobs/$$job | python3 -c "import sys,json;print(json.load(sys.stdin).get('status',''))" 2>/dev/null); \
		case "$$st" in \
			completed|succeeded|success|done) printf "  $(GREEN)• Ingest xong (%s)$(NC)\n" "$$st"; break;; \
			failed|error) printf "$(RED)✗ Ingest thất bại (%s).$(NC)\n" "$$st"; exit 1;; \
		esac; \
		[ $$(date +%s) -ge $$deadline ] && { printf "$(YELL)⚠ Hết thời gian chờ, kiểm tra 'make logs-ingest-worker'.$(NC)\n"; break; }; \
		sleep 4; \
	done; \
	cnt=$$(curl -sf $(QDRANT_URL)/collections/$(COLLECTION) | python3 -c "import sys,json;print(json.load(sys.stdin)['result'].get('points_count',0))" 2>/dev/null); \
	printf "$(CYAN)[5/5] Qdrant có %s điểm vector.$(NC)\n" "$$cnt"

## reindex: Xoá collection và ingest lại từ đầu (dùng khi đổi model/chiều vector)
reindex:
	@printf "$(YELL)⚠ Xoá collection '$(COLLECTION)', reset GDrive state và ingest lại...$(NC)\n"
	@curl -sf -X DELETE $(QDRANT_URL)/collections/$(COLLECTION) >/dev/null 2>&1 || true
	@curl -sf -X POST $(API_URL)/ingest/gdrive/reset-state >/dev/null 2>&1 || true
	@$(MAKE) --no-print-directory ingest
	@printf "$(GREEN)✔ Reindex hoàn tất (Inbox local + GDrive self-healing)!$(NC)\n"




# ── Vận hành ─────────────────────────────────────────────────────────────────
## down: Dừng & xoá container (giữ volume/dữ liệu)
down:
	@$(COMPOSE) down

## stop: Tạm dừng container (không xoá)
stop:
	@$(COMPOSE) stop

## restart: Khởi động lại toàn bộ dịch vụ
restart:
	@$(COMPOSE) restart

## rebuild: Build lại image và khởi động lại (api + workers Kafka)
rebuild:
	@$(COMPOSE) up -d --build --force-recreate --remove-orphans api ingest-worker file-watcher scheduler


## ps: Trạng thái các container
ps:
	@$(COMPOSE) ps

## logs: Xem log toàn bộ stack (Ctrl-C để thoát)
logs:
	@$(COMPOSE) logs -f --tail=100

## logs-api: Xem log API
logs-api:
	@$(COMPOSE) logs -f --tail=100 api

## logs-ingest-worker: Xem log IngestWorker (Kafka per-file consumer)
logs-ingest-worker:
	@$(COMPOSE) logs -f --tail=100 ingest-worker

## logs-kafka: Xem log Kafka broker
logs-kafka:
	@$(COMPOSE) logs -f --tail=100 kafka

## logs-watcher: Xem log FileWatcher (inotify → Kafka)
logs-watcher:
	@$(COMPOSE) logs -f --tail=100 file-watcher

## logs-scheduler: Xem log Scheduler (rclone sync + reconcile + RAG Triad eval)
logs-scheduler:
	@$(COMPOSE) logs -f --tail=100 scheduler

## eval: Chạy ngay 1 chu kỳ chấm điểm RAG Triad và in kết quả
eval:
	@curl -sf -X POST $(API_URL)/eval/rag-triad/run | python3 -m json.tool || \
		printf "$(RED)✗ Không gọi được endpoint eval (API đã chạy chưa?)$(NC)\n"

## gdrive-tunnel-up: Bật webhook-receiver + Cloudflare Tunnel + tunnel-registrar
## (tự dò URL, tự đăng ký kênh Drive — KHÔNG cần dán tay .env)
gdrive-tunnel-up:
	@$(COMPOSE) --profile webhook up -d --build webhook-receiver cloudflared tunnel-registrar
	@printf "$(YELL)Chờ ~10s rồi chạy 'make gdrive-tunnel-url' để xem URL đã tự đăng ký.$(NC)\n"

## gdrive-tunnel-url: In URL public hiện tại (đã tự ghi vào Redis bởi tunnel-registrar)
gdrive-tunnel-url:
	@docker exec fpt-redis redis-cli GET gdrive:watch:base_url || \
		printf "$(RED)✗ Chưa có URL — 'make gdrive-tunnel-up' trước, chờ vài giây rồi thử lại.$(NC)\n"

## gdrive-tunnel-down: Tắt cụm webhook (quay về poll thuần)
gdrive-tunnel-down:
	@$(COMPOSE) --profile webhook stop webhook-receiver cloudflared tunnel-registrar

## logs-tunnel: Xem log cả cụm webhook (registrar tự dò URL + cloudflared + receiver)
logs-tunnel:
	@$(COMPOSE) logs -f --tail=100 tunnel-registrar cloudflared webhook-receiver

## s3-up: Bật LocalStack (giả lập S3+SQS, KHÔNG cần tài khoản AWS thật) + rebuild
## scheduler/ingest-worker (đọc connector S3 mới). Nhớ set S3_ENABLED=true trong .env.
s3-up:
	@$(COMPOSE) --profile s3 up -d --build localstack scheduler ingest-worker
	@printf "$(YELL)Chờ LocalStack healthy rồi thử 'make s3-seed FILE=<path>'.$(NC)\n"

## s3-down: Tắt LocalStack
s3-down:
	@$(COMPOSE) --profile s3 stop localstack

## s3-seed: Upload 1 file mẫu vào bucket LocalStack để test real-time ingestion
## (ví dụ: make s3-seed FILE=data/inbox/sample.pdf)
s3-seed:
	@docker cp "$(FILE)" fpt-localstack:/tmp/$(notdir $(FILE))
	@docker exec fpt-localstack awslocal s3 cp "/tmp/$(notdir $(FILE))" "s3://$${S3_BUCKET_NAME:-documents}/$(notdir $(FILE))"

## logs-s3: Xem log LocalStack + scheduler (SQS long-poll) + ingest-worker
logs-s3:
	@$(COMPOSE) logs -f --tail=100 localstack scheduler ingest-worker

## ui-up: Bật Open WebUI (Phương án B — tách biệt, KHÔNG chung network với stack
## chính). Cần OPENAI_COMPAT_API_KEY trong .env trước khi chạy (xem .env.example).
ui-up:
	@docker compose -f docker-compose.ui.yml up -d
	@printf "$(GREEN)✔ Open WebUI: http://localhost:3000$(NC)\n"

## ui-down: Tắt Open WebUI
ui-down:
	@docker compose -f docker-compose.ui.yml down

## logs-ui: Xem log Open WebUI
logs-ui:
	@docker compose -f docker-compose.ui.yml logs -f --tail=100

## dash-dev: Chạy dashboard Next.js chế độ dev (hot-reload) qua Docker — WSL không
## có Node nên KHÔNG chạy `npm` trực tiếp được. Cổng 3001 vì 3000 đã bị Open WebUI
## chiếm. Cần `make up` trước để API 8000 có sẵn cho WebSocket/fetch.
dash-dev:
	@printf "$(CYAN)Dashboard dev → http://localhost:3001 (Ctrl-C để dừng)$(NC)\n"
	@docker run --rm -it -v "$(PWD)/src/frontend":/frontend -w /frontend \
		-u "$$(id -u):$$(id -g)" -e npm_config_cache=/tmp/.npm -p 3001:3000 \
		node:20-alpine sh -c "npm install && npm run dev -- -H 0.0.0.0"

## dash-build: Build static export dashboard (ra src/frontend/out) để kiểm tra
## trước khi `docker compose build api` nhúng vào image.
dash-build:
	@docker run --rm -v "$(PWD)/src/frontend":/frontend -w /frontend \
		-u "$$(id -u):$$(id -g)" -e npm_config_cache=/tmp/.npm \
		node:20-alpine sh -c "npm install && npm run build"
	@printf "$(GREEN)✔ Build xong: src/frontend/out$(NC)\n"

## shell-api: Mở shell trong container API
shell-api:
	@docker exec -it fpt-api /bin/bash

# ── Chất lượng ───────────────────────────────────────────────────────────────
## test: Chạy unit test (nhanh, xác định — bỏ qua E2E cần service sống)
test:
	@poetry run pytest tests/ -q

## test-integration: Chạy E2E test (cần 'make up' trước — API/Redis/Ollama sống)
test-integration:
	@poetry run pytest tests/ -q -m integration

## lint: Kiểm tra code bằng ruff
lint:
	@python3 -m ruff check src tests

## fmt: Tự động format bằng ruff
fmt:
	@python3 -m ruff format src tests
	@python3 -m ruff check --fix src tests

## sync-gdrive: Đồng bộ file từ Google Drive về inbox (ví dụ: make sync-gdrive FOLDER_ID=xxx)
sync-gdrive:
	@poetry run python scripts/sync_gdrive.py $(FOLDER_ID)

## clean: Dừng & xoá container KÈM volume (MẤT dữ liệu Qdrant/Redis)
clean:
	@printf "$(RED)⚠ Sẽ xoá toàn bộ dữ liệu (Qdrant, Redis, model Ollama).$(NC)\n"
	@read -p "Gõ 'yes' để xác nhận: " ok && [ "$$ok" = "yes" ] && $(COMPOSE) down -v || printf "Đã huỷ.\n"
