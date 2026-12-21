"""Copy data from the local SQLite database into the configured PostgreSQL database.

Safety rules:
  * The SQLite file is opened READ-ONLY (URI mode=ro). It is never modified.
  * The target database is never truncated or dropped.
  * Rows are copied with their original primary keys and foreign keys.
  * Existing rows are skipped (ON CONFLICT DO NOTHING), so the script is idempotent.
  * Identity sequences are set past the highest copied id.

Usage (from the project root):
    python database/migrate_sqlite_to_postgres.py --dry-run   # report only
    python database/migrate_sqlite_to_postgres.py             # copy data
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import MetaData, Table, create_engine, func, inspect, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "backend"))

from app.config import get_settings, normalize_database_url  # noqa: E402

# Parent tables must be copied before their children (foreign keys).
TABLE_ORDER = [
    "users",
    "suppressions",
    "campaigns",
    "field_configs",
    "campaign_runs",
    "companies",
    "campaign_companies",
    "contacts",
    "people",
    "crawl_jobs",
    "lead_activities",
]


def sqlite_engine(path: Path):
    if not path.exists():
        raise SystemExit(f"SQLite database not found: {path}")
    # mode=ro guarantees the original file cannot be changed.
    return create_engine(f"sqlite:///file:{path}?mode=ro&uri=true")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", default=str(ROOT_DIR / "database" / "leadbot.db"))
    parser.add_argument("--dry-run", action="store_true", help="report row counts only")
    args = parser.parse_args()

    settings = get_settings()
    target_url = normalize_database_url(settings.database_url)
    if target_url.startswith("sqlite"):
        raise SystemExit("DATABASE_URL points at SQLite. Set it to your PostgreSQL URL first.")

    src = sqlite_engine(Path(args.sqlite))
    dst = create_engine(target_url, pool_pre_ping=True)

    src_insp = inspect(src)
    dst_insp = inspect(dst)
    src_tables = set(src_insp.get_table_names())
    dst_tables = set(dst_insp.get_table_names())

    print(f"Source: {args.sqlite} (read-only)")
    print(f"Target: PostgreSQL {dst.url.host}:{dst.url.port}/{dst.url.database}")
    print(f"Dry run: {args.dry_run}")

    with src.connect() as s_conn, dst.begin() as d_conn:
        total_rows = 0
        for name in TABLE_ORDER:
            if name not in src_tables:
                print(f"  skip {name}: not in SQLite")
                continue
            if name not in dst_tables:
                print(f"  skip {name}: not in PostgreSQL (run alembic upgrade head)")
                continue

            s_table = Table(name, MetaData(), autoload_with=src)
            d_table = Table(name, MetaData(), autoload_with=dst)
            shared = [c.name for c in d_table.columns if c.name in s_table.columns]
            before = d_conn.execute(select(func.count()).select_from(d_table)).scalar_one()
            source_rows = s_conn.execute(select(*[s_table.c[c] for c in shared])).mappings().all()

            if args.dry_run:
                print(f"  {name}: SQLite={len(source_rows)} PostgreSQL={before}")
                total_rows += len(source_rows)
                continue

            inserted = 0
            if source_rows:
                records = [dict(r) for r in source_rows]
                # Chunked upsert-ignore, keeps original ids and skips duplicates.
                for start in range(0, len(records), 500):
                    chunk = records[start : start + 500]
                    # RETURNING gives an exact count; psycopg reports -1 for rowcount here.
                    stmt = (
                        pg_insert(d_table)
                        .values(chunk)
                        .on_conflict_do_nothing()
                        .returning(*d_table.primary_key.columns)
                    )
                    inserted += len(d_conn.execute(stmt).fetchall())
            after = d_conn.execute(select(func.count()).select_from(d_table)).scalar_one()
            total_rows += inserted
            print(f"  {name}: SQLite={len(source_rows)} inserted={inserted} PostgreSQL={before}->{after}")

        if not args.dry_run:
            # Move identity sequences past the highest existing id.
            for name in TABLE_ORDER:
                if name not in dst_tables:
                    continue
                d_table = Table(name, MetaData(), autoload_with=dst)
                pk = [c.name for c in d_table.primary_key.columns]
                if len(pk) != 1 or pk[0] != "id":
                    continue
                d_conn.execute(
                    text(
                        f'SELECT setval(pg_get_serial_sequence(:t, :c), '
                        f'COALESCE((SELECT MAX(id) FROM "{name}"), 1), '
                        f'(SELECT MAX(id) IS NOT NULL FROM "{name}"))'
                    ),
                    {"t": name, "c": "id"},
                )

    print(f"{'Would copy' if args.dry_run else 'Copied'}: {total_rows} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
