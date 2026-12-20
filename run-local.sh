#!/bin/sh
# Gurkha Labs LeadBot - run on macOS/Linux without Docker (SQLite, single process, built-in scheduler).
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r backend/requirements.txt
fi
if [ ! -f .env ]; then
  cp .env.example .env
  printf "DATABASE_URL=sqlite:///./database/leadbot.db\nTASK_ALWAYS_EAGER=true\n" >> .env
fi
echo "Gurkha Labs LeadBot is starting at http://localhost:8000"
exec .venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
