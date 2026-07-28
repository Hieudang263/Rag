#!/usr/bin/env bash
# ==============================================================================
#  setup_warp_tunnel.sh — Tự động kiểm tra Cloudflare WARP & 6tunnel bridge
#  Cho phép Debezium (Docker) kết nối Supabase Postgres IPv6 qua host.docker.internal:5433
# ==============================================================================
set -euo pipefail

CYAN='\033[36m'
GREEN='\033[32m'
YELL='\033[33m'
RED='\033[31m'
NC='\033[0m'

REMOTE_HOST="${SUPABASE_REMOTE_HOST:-db.kkqwkqqudospczslfyrc.supabase.co}"
REMOTE_PORT="${SUPABASE_REMOTE_PORT:-5432}"
LOCAL_PORT="${SUPABASE_TUNNEL_PORT:-5433}"

printf "${CYAN}[WARP & 6tunnel Setup] Kiểm tra hạ tầng kết nối Supabase IPv6...${NC}\n"

# 1. Kiểm tra & Cài đặt Cloudflare WARP (nếu thiếu)
if ! command -v warp-cli >/dev/null 2>&1; then
    printf "  ${YELL}• Cloudflare WARP (warp-cli) chưa được cài đặt. Đang cài đặt qua Cloudflare APT repo...${NC}\n"
    curl -fsSL https://pkg.cloudflareclient.com/pubkey.gpg | sudo gpg --yes --dearmor --output /usr/share/keyrings/cloudflare-warp-archive-keyring.gpg
    echo "deb [signed-by=/usr/share/keyrings/cloudflare-warp-archive-keyring.gpg] https://pkg.cloudflareclient.com/ $(lsb_release -cs 2>/dev/null || echo "noble") main" | sudo tee /etc/apt/sources.list.d/cloudflare-client.list >/dev/null
    sudo apt-get update -qq && sudo apt-get install -y cloudflare-warp -qq
    printf "  ${GREEN}✔ Cài đặt Cloudflare WARP thành công.${NC}\n"
    warp-cli registration new 2>/dev/null || true
fi

warp_status=$(warp-cli status 2>&1 || true)
if echo "$warp_status" | grep -iq "Connected"; then
    printf "  ${GREEN}• Cloudflare WARP: Connected${NC}\n"
else
    printf "  ${YELL}• Cloudflare WARP chưa kết nối, đang thử kết nối...${NC}\n"
    warp-cli registration new 2>/dev/null || true
    warp-cli connect >/dev/null 2>&1 || true
    sleep 2
fi

# 2. Kiểm tra & Cài đặt 6tunnel
if ! command -v 6tunnel >/dev/null 2>&1; then
    printf "  ${YELL}• 6tunnel chưa được cài đặt. Đang cài đặt qua apt...${NC}\n"
    if sudo -n true 2>/dev/null; then
        sudo apt-get update -qq && sudo apt-get install -y 6tunnel -qq
    else
        sudo apt-get update && sudo apt-get install -y 6tunnel
    fi
    printf "  ${GREEN}✔ Cài đặt 6tunnel thành công.${NC}\n"
fi

# 3. Kiểm tra xem port local (5433) đã kết nối được chưa
if python3 -c "import socket; s = socket.create_connection(('127.0.0.1', ${LOCAL_PORT}), timeout=1); s.close()" 2>/dev/null; then
    printf "  ${GREEN}• 6tunnel bridge (127.0.0.1:${LOCAL_PORT} -> ${REMOTE_HOST}:${REMOTE_PORT}): Đang hoạt động.${NC}\n"
else
    printf "  ${YELL}• Khởi động 6tunnel bridge (127.0.0.1:${LOCAL_PORT} -> ${REMOTE_HOST}:${REMOTE_PORT})...${NC}\n"
    pkill -f "6tunnel.*${LOCAL_PORT}" 2>/dev/null || true
    sleep 0.5

    6tunnel "${LOCAL_PORT}" "${REMOTE_HOST}" "${REMOTE_PORT}"
    sleep 1

    if python3 -c "import socket; s = socket.create_connection(('127.0.0.1', ${LOCAL_PORT}), timeout=2); s.close()" 2>/dev/null; then
        printf "  ${GREEN}✔ 6tunnel bridge đã khởi động thành công trên cổng ${LOCAL_PORT}!${NC}\n"
    else
        printf "  ${RED}✗ Không thể kết nối tới port ${LOCAL_PORT} qua 6tunnel. Vui lòng kiểm tra kết nối WARP IPv6.${NC}\n"
        exit 1
    fi
fi
