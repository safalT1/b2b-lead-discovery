@echo off
REM Gurkha Labs LeadBot - run on Windows without Docker (SQLite, single process, built-in scheduler).
REM First run creates a virtual environment and installs dependencies.
cd /d "%~dp0"
if not exist .venv (
  echo Creating virtual environment...
  python -m venv .venv || goto :error
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\pip install -r backend\requirements.txt || goto :error
)
if not exist .env (
  copy .env.example .env >nul
  echo DATABASE_URL=sqlite:///./database/leadbot.db>> .env
  echo TASK_ALWAYS_EAGER=true>> .env
  echo Created .env - edit ADMIN_EMAIL / ADMIN_PASSWORD before first login if you like.
)
echo.
echo Gurkha Labs LeadBot is starting at http://localhost:8000  (Ctrl+C to stop)
.venv\Scripts\uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
goto :eof
:error
echo Setup failed. Make sure Python 3.10+ is installed and on PATH.
pause
