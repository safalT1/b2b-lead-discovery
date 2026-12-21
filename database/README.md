# Database (`database/`)

This directory holds database configuration, Alembic schema migrations, and local SQLite runtime files (ignored by Git).

## Structure

- `alembic.ini` — Alembic configuration pointing to `database/migrations/` and `backend/app/`
- `migrations/` — Versioned SQLAlchemy/Alembic schema migrations for PostgreSQL & SQLite
- `leadbot.db` — Local development SQLite database (auto-created at runtime, gitignored via `*.db`)
- `migrate_sqlite_to_postgres.py` — Safe copy of existing SQLite rows into the PostgreSQL database set in `DATABASE_URL`

## Common Commands

Run from the repository root:

```bash
# Apply all migrations
alembic -c database/alembic.ini upgrade head

# Create a new migration after editing backend/app/models.py
alembic -c database/alembic.ini revision --autogenerate -m "describe change"
```

## Moving local SQLite data to PostgreSQL (Supabase)

```bash
# 1. Create the PostgreSQL tables
alembic -c database/alembic.ini upgrade head

# 2. Report what would be copied (no writes)
python database/migrate_sqlite_to_postgres.py --dry-run

# 3. Copy the rows
python database/migrate_sqlite_to_postgres.py
```

The script opens `leadbot.db` read-only, keeps primary keys and foreign keys, skips rows that already exist, and moves the id sequences past the copied rows. It never drops or truncates tables, so it is safe to run again.
