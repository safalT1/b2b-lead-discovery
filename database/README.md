# Database (`database/`)

This directory holds database configuration, Alembic schema migrations, and local SQLite runtime files (ignored by Git).

## Structure

- `alembic.ini` — Alembic configuration pointing to `database/migrations/` and `backend/app/`
- `migrations/` — Versioned SQLAlchemy/Alembic schema migrations for PostgreSQL & SQLite
- `leadbot.db` — Local development SQLite database (auto-created at runtime, gitignored via `*.db`)

## Common Commands

Run from the repository root:

```bash
# Apply all migrations
alembic -c database/alembic.ini upgrade head

# Create a new migration after editing backend/app/models.py
alembic -c database/alembic.ini revision --autogenerate -m "describe change"
```
