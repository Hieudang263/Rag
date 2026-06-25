#!/usr/bin/env bash
set -euo pipefail

# Get the directory of this script
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$REPO_ROOT"

RED='\033[31m'
GREEN='\033[32m'
NC='\033[0m'

fail_check() {
    local issue="$1"
    local remedy="$2"

    printf '%b%s%b\n' "$RED" "[WARN] $issue" "$NC" >&2
    printf '%b%s%b\n' "$RED" "       Fix: $remedy" "$NC" >&2
    exit 1
}

check_wsl2() {
    if [[ ! -r /proc/version ]] || ! grep -qi microsoft /proc/version; then
        fail_check \
            "This script must be run inside WSL2." \
            "Open the project from a WSL2 distro and rerun the script there."
    fi

    if ! grep -qi 'WSL2' /proc/version && ! grep -qi 'WSL2' /proc/sys/kernel/osrelease 2>/dev/null; then
        fail_check \
            "WSL2 is not active." \
            "Switch to a WSL2 distro or enable WSL2 for your current environment, then rerun the script."
    fi
}

check_docker_daemon() {
    if ! command -v docker &> /dev/null; then
        fail_check \
            "Docker CLI is not installed or not in PATH." \
            "Install Docker Desktop / Docker Engine and ensure the docker command is available in PATH."
    fi

    if ! docker info &> /dev/null; then
        fail_check \
            "Docker daemon is not running or not reachable." \
            "Start Docker Desktop or the Docker daemon, then rerun the script."
    fi
}

check_available_memory() {
    local available_kb
    available_kb="$(awk '/MemAvailable:/ {print $2}' /proc/meminfo)"

    if [[ -z "$available_kb" ]]; then
        fail_check \
            "Unable to determine available memory from /proc/meminfo." \
            "Check that /proc/meminfo is readable inside WSL2 and rerun the script."
    fi

    if (( available_kb < 3145728 )); then
        fail_check \
            "At least 3GB of available RAM is required before bootstrap. Current available RAM: $(( available_kb / 1024 )) MB." \
            "Close memory-heavy applications or increase the available WSL2 memory, then rerun the script."
    fi
}

check_wsl2
check_docker_daemon
check_available_memory

if ! command -v pre-commit &> /dev/null; then
    fail_check \
        "pre-commit is not installed or not in PATH." \
        "Install pre-commit, make sure it is available in PATH, then rerun the script."
fi

echo "Installing pre-commit hooks..."
pre-commit install
pre-commit install-hooks
printf '%b%s%b\n' "$GREEN" "Environment OK, ready to run docker compose up -d" "$NC"
