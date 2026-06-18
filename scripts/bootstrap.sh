#!/usr/bin/env bash
set -euo pipefail

# Get the directory of this script
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$REPO_ROOT"

if ! command -v pre-commit &> /dev/null; then
    echo "Error: pre-commit is not installed. Please install it first, then rerun this script." >&2
    exit 1
fi

echo "Installing pre-commit hooks..."
pre-commit install
pre-commit install-hooks
echo "Bootstrap completed successfully!"
