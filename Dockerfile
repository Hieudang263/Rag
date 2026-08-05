# ── Stage 1: Build Next.js Static Export trong Docker ─────────────────────────
FROM node:20-alpine AS frontend-builder
WORKDIR /frontend
COPY src/frontend/package*.json ./
RUN npm ci
COPY src/frontend ./
RUN npm run build

# ── Stage 2: Python API + FastAPI Web Server ──────────────────────────────────
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Binary hệ thống cho OCR: tesseract (+ gói ngôn ngữ vie/eng), poppler (pdf2image) và rclone (Google Drive sync).
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-vie tesseract-ocr-eng poppler-utils rclone \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir poetry

COPY pyproject.toml poetry.lock ./
RUN poetry config virtualenvs.create false && \
    poetry install --only main --no-interaction --no-ansi

COPY src/app ./app
COPY *.json ./

# Copy static export của Next.js vào /app/static — PHẢI nằm NGOÀI /app/app vì
# docker-compose bind-mount ./src/app:/app/app sẽ đè mất mọi thứ bên trong đó
# (host không có src/app/static/), khiến dashboard 404 dù image đã build đúng.
COPY --from=frontend-builder /frontend/out ./static

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
