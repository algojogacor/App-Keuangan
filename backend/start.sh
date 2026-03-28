#!/bin/bash
# FinTrack FastAPI Production Startup
# See ARCHITECTURE.md §10: 512MB RAM constraint — single worker is MANDATORY.

set -euo pipefail

echo "Starting FinTrack API..."

exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port 8000 \
  --workers 1 \
  --loop uvloop \
  --limit-concurrency 20 \
  --timeout-keep-alive 10
