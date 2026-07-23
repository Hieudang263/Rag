#!/usr/bin/env bash
set -euo pipefail

QUESTION="What is this document about?"
QUESTION="Quy định đi trễ như thế nào?"
QUESTION="Hieudang có đẹp trai không"
echo "Asking question: $QUESTION"
curl -s -f -X POST http://localhost:8000/rag/chat \
  -H "Content-Type: application/json" \
  -d "{\"session_id\": \"test-session-123\", \"question\": \"$QUESTION\"}" | python3 -m json.tool || { echo "RAG request failed"; exit 1; }
echo -e "\nQuery completed successfully!"
