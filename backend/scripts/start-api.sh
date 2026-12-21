#!/bin/sh
set -e
# Apply database migrations safely before starting the API server.
# Use the active interpreter so this works when the venv/bin dir is not on PATH.
python -m alembic -c database/alembic.ini upgrade head
exec python -m uvicorn app.main:app \
  --app-dir backend \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --proxy-headers \
  --forwarded-allow-ips='*' \
  --workers "${API_WORKERS:-1}"
