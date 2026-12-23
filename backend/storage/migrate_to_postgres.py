"""Migrate existing data from SQLite (data/leadgen.db) into local PostgreSQL."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from backend.storage import pg_adapter

ROOT_DIR = Path(__file__).resolve().parents[2]
SQLITE_PATH = ROOT_DIR / "data" / "leadgen.db"

_TEXT_KEY_TABLES = (
    ("leads", "id"),
    ("outreach_queue", "id"),
    ("suppression_list", "email"),
    ("rotation_state", "key"),
    ("sending_accounts", "email"),
)

_SERIAL_TABLES = (
    "lead_emails",
    "website_audits",
    "enrichment_history",
    "outreach_events",
    "sent_log",
    "smtp_send_events",
)


def migrate_sqlite_to_postgres(
    sqlite_path: Path = SQLITE_PATH,
    dsn: str | None = None,
) -> dict[str, int]:
    """Copy all rows from SQLite leadgen.db into PostgreSQL idempotently."""
    target_dsn = dsn or pg_adapter.get_postgres_dsn()
    if not target_dsn:
        raise RuntimeError("PostgreSQL is not configured in .env (set DATABASE_URL or PGHOST/PGDATABASE/PGUSER/PGPASSWORD).")
    if not sqlite_path.exists():
        return {}

    pg_adapter.init_pg_schema(target_dsn)
    scon = sqlite3.connect(str(sqlite_path), timeout=30)
    scon.row_factory = sqlite3.Row
    pcon = pg_adapter.PgConnWrapper(target_dsn)

    counts: dict[str, int] = {}
    try:
        for tbl, _pk in _TEXT_KEY_TABLES:
            try:
                rows = scon.execute(f"SELECT * FROM {tbl}").fetchall()
            except sqlite3.Error:
                continue
            inserted = 0
            for r in rows:
                d = dict(r)
                if tbl == "leads" and not d.get("category_slug"):
                    from backend.storage.lead_store import normalize_category_slug

                    d["category_slug"] = normalize_category_slug(d.get("category", ""), d.get("name", ""))
                cols = list(d.keys())
                placeholders = ", ".join(["?"] * len(cols))
                col_list = ", ".join(cols)
                cur = pcon.execute(
                    f"INSERT INTO {tbl} ({col_list}) VALUES ({placeholders}) ON CONFLICT DO NOTHING",
                    tuple(d[c] for c in cols),
                )
                inserted += int(cur.rowcount or 0)
            counts[tbl] = inserted

        for tbl in _SERIAL_TABLES:
            try:
                rows = scon.execute(f"SELECT * FROM {tbl}").fetchall()
            except sqlite3.Error:
                continue
            existing_cnt = pcon.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            if existing_cnt > 0:
                counts[tbl] = 0
                continue
            inserted = 0
            for r in rows:
                d = dict(r)
                d.pop("id", None)
                if not d:
                    continue
                cols = list(d.keys())
                placeholders = ", ".join(["?"] * len(cols))
                col_list = ", ".join(cols)
                cur = pcon.execute(
                    f"INSERT INTO {tbl} ({col_list}) VALUES ({placeholders}) ON CONFLICT DO NOTHING",
                    tuple(d[c] for c in cols),
                )
                inserted += int(cur.rowcount or 0)
            counts[tbl] = inserted

        pcon.commit()
    finally:
        scon.close()
        pcon.close()
    return counts


if __name__ == "__main__":
    summary = migrate_sqlite_to_postgres()
    print("SQLite -> PostgreSQL migration complete:", summary)
