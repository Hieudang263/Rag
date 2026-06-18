#!/usr/bin/env bash
set -euo pipefail

QUESTION="What is this document about?"
echo "Asking question: $QUESTION"
curl -s -f -X POST http://localhost:8000/rag/ask \
  -H "Content-Type: application/json" \
  -d "{\"question\": \"$QUESTION\"}" || { echo "RAG request failed"; exit 1; }
echo -e "\nQuery completed successfully!"
