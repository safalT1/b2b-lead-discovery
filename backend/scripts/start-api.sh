#!/bin/sh
set -e
# Apply database migrations, then start the API.
alembic -c database/alembic.ini upgrade head
exec uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --proxy-headers --workers "${API_WORKERS:-2}"
