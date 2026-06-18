#!/usr/bin/env bash
set -euo pipefail

echo "Testing /health endpoint..."
curl -s -f http://localhost:8000/health || { echo "/health check failed"; exit 1; }
echo -e "\n/health check passed!"

echo "Testing /ready endpoint..."
curl -s -f http://localhost:8000/ready || { echo "/ready check failed"; exit 1; }
echo -e "\n/ready check passed!"
