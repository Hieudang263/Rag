#!/usr/bin/env bash
# ==============================================================================
#  run_project.sh — Khởi động một-chạm cho ai không quen `make`.
#  Tương đương `make up`: dựng stack → chờ healthy → pull model Ollama → ingest.
#
#  Dùng:
#     ./run_project.sh            # dựng & sẵn sàng dùng
#     ./run_project.sh down       # dừng stack (giữ dữ liệu)
#     ./run_project.sh reindex    # ingest lại từ đầu
#     ./run_project.sh test       # chạy unit test
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

GREEN='\033[32m'; RED='\033[31m'; NC='\033[0m'

# Ưu tiên dùng Makefile để tránh lặp logic.
if command -v make >/dev/null 2>&1; then
    target="${1:-up}"
    printf "${GREEN}▶ make %s${NC}\n" "$target"
    exec make "$target"
fi

# Fallback nếu máy không có `make`: gọi trực tiếp docker compose.
printf "${RED}Không tìm thấy 'make' — chạy chế độ fallback (chỉ dựng stack).${NC}\n"
command -v docker >/dev/null 2>&1 || { printf "${RED}✗ Docker chưa cài.${NC}\n"; exit 1; }
docker info >/dev/null 2>&1 || { printf "${RED}✗ Docker daemon chưa chạy.${NC}\n"; exit 1; }

case "${1:-up}" in
    down)  docker compose down ;;
    *)
        [ -f "./scripts/setup_warp_tunnel.sh" ] && ./scripts/setup_warp_tunnel.sh
        docker compose up -d --build
        printf "${GREEN}✔ Stack đang lên. Cài 'make' để tự pull model + ingest,${NC}\n"
        printf "${GREEN}  hoặc chạy thủ công: docker exec fpt-ollama ollama pull llama3.2 && ... ${NC}\n"
        ;;
esac
