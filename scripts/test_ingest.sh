#!/usr/bin/env bash
set -euo pipefail

echo "Triggering document ingestion..."
curl -s -f -X POST http://localhost:8000/ingest/run || { echo "Ingestion request failed"; exit 1; }
echo -e "\nIngestion triggered successfully!"
