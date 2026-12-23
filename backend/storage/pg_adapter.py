"""PostgreSQL connection adapter and configuration loader for D:\\leadgen.

Reads DATABASE_URL or PGHOST/PGPORT/PGDATABASE/PGUSER/PGPASSWORD from .env / os.environ.
Provides a sqlite3-compatible wrapper around psycopg so lead_store.py works
transparently on PostgreSQL or SQLite.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT_DIR / ".env"

_PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    category TEXT DEFAULT '',
    category_slug TEXT DEFAULT '',
    city TEXT DEFAULT '',
    address TEXT DEFAULT '',
    website TEXT DEFAULT '',
    phone_raw TEXT DEFAULT '',
    phone_e164 TEXT DEFAULT '',
    phone_type TEXT DEFAULT 'invalid',
    whatsapp_number TEXT DEFAULT '',
    whatsapp_status TEXT DEFAULT 'unavailable',
    whatsapp_source_url TEXT DEFAULT '',
    primary_email TEXT DEFAULT '',
    primary_email_status TEXT DEFAULT '',
    contact_status TEXT DEFAULT 'EMAIL_NOT_FOUND',
    quality_score INTEGER DEFAULT 0,
    tier TEXT DEFAULT 'C',
    score_breakdown_json TEXT DEFAULT '{}',
    recommended_services_json TEXT DEFAULT '[]',
    outreach_priority TEXT DEFAULT 'ENRICH_QUEUE',
    outreach_status TEXT DEFAULT 'new',
    why TEXT DEFAULT '',
    pitch TEXT DEFAULT '',
    owner_name TEXT DEFAULT '',
    source TEXT DEFAULT '',
    source_url TEXT DEFAULT '',
    source_file TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lead_emails (
    id SERIAL PRIMARY KEY,
    lead_id TEXT NOT NULL,
    email TEXT NOT NULL,
    is_primary INTEGER DEFAULT 0,
    verification_status TEXT DEFAULT 'unverified',
    verification_reason TEXT DEFAULT '',
    source_url TEXT DEFAULT '',
    discovered_at TEXT NOT NULL,
    UNIQUE(lead_id, email)
);

CREATE TABLE IF NOT EXISTS website_audits (
    id SERIAL PRIMARY KEY,
    lead_id TEXT NOT NULL,
    reachable INTEGER DEFAULT 0,
    https INTEGER DEFAULT 0,
    mobile_viewport INTEGER DEFAULT 0,
    load_ms INTEGER,
    builder TEXT DEFAULT '',
    copyright_year INTEGER,
    has_enquiry_form INTEGER DEFAULT 0,
    has_ecommerce INTEGER DEFAULT 0,
    has_booking INTEGER DEFAULT 0,
    needs_js_render INTEGER DEFAULT 0,
    cloudflare_blocked INTEGER DEFAULT 0,
    audited_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS enrichment_history (
    id SERIAL PRIMARY KEY,
    lead_id TEXT NOT NULL,
    method TEXT NOT NULL,
    pages_checked INTEGER DEFAULT 0,
    emails_found INTEGER DEFAULT 0,
    status TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outreach_events (
    id SERIAL PRIMARY KEY,
    lead_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    action TEXT NOT NULL,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sent_log (
    id SERIAL PRIMARY KEY,
    timestamp TEXT NOT NULL,
    email TEXT NOT NULL,
    business TEXT DEFAULT '',
    category TEXT DEFAULT '',
    city TEXT DEFAULT '',
    tier TEXT DEFAULT '',
    subject TEXT DEFAULT '',
    status TEXT DEFAULT 'sent',
    source_file TEXT DEFAULT '',
    error TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS outreach_queue (
    id TEXT PRIMARY KEY,
    idempotency_key TEXT DEFAULT '',
    status TEXT DEFAULT 'queued',
    scheduled_for_utc TEXT DEFAULT '',
    approved INTEGER DEFAULT 0,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS suppression_list (
    email TEXT PRIMARY KEY,
    reason TEXT DEFAULT '',
    source TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rotation_state (
    key TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sending_accounts (
    email TEXT PRIMARY KEY,
    account_type TEXT NOT NULL DEFAULT 'gmail_free',
    smtp_host TEXT NOT NULL DEFAULT 'smtp.gmail.com',
    daily_message_limit INTEGER NOT NULL DEFAULT 500,
    daily_recipient_limit INTEGER NOT NULL DEFAULT 500,
    restricted_until TEXT DEFAULT '',
    restriction_reason TEXT DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS smtp_send_events (
    id SERIAL PRIMARY KEY,
    sender_email TEXT NOT NULL,
    message_id TEXT UNIQUE,
    recipient_count INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'accepted',
    smtp_code INTEGER,
    error_text TEXT DEFAULT '',
    sent_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_logs (
    id SERIAL PRIMARY KEY,
    timestamp TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'INFO',
    module TEXT NOT NULL DEFAULT 'app',
    action TEXT NOT NULL DEFAULT '',
    recipient TEXT DEFAULT '',
    business TEXT DEFAULT '',
    status TEXT DEFAULT '',
    message TEXT NOT NULL,
    details_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    name TEXT DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'admin',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_leads_created ON leads(created_at DESC, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_leads_cat_slug ON leads(category_slug);
CREATE INDEX IF NOT EXISTS idx_leads_priority ON leads(outreach_priority, quality_score DESC);
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(outreach_status, contact_status);
CREATE INDEX IF NOT EXISTS idx_lead_emails_email ON lead_emails(email);
CREATE INDEX IF NOT EXISTS idx_sent_log_email ON sent_log(email);
CREATE INDEX IF NOT EXISTS idx_queue_status ON outreach_queue(status, scheduled_for_utc);
CREATE INDEX IF NOT EXISTS idx_smtp_events_sender_time ON smtp_send_events(sender_email, status, sent_at);
CREATE INDEX IF NOT EXISTS idx_app_logs_time ON app_logs(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_app_logs_module ON app_logs(module, timestamp DESC);
"""


def _read_env(env_path: Path = ENV_PATH) -> dict[str, str]:
    vals: dict[str, str] = {}
    if env_path.exists():
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k:
                vals[k] = v
    for k, v in os.environ.items():
        if v:
            vals[k] = v
    return vals


def get_postgres_dsn(env_path: Path = ENV_PATH) -> str:
    """Return PostgreSQL connection DSN if configured, else empty string."""
    env = _read_env(env_path)
    url = (env.get("DATABASE_URL") or "").strip()
    if url.startswith(("postgres://", "postgresql://")):
        return url
    host = (env.get("PGHOST") or "").strip()
    db = (env.get("PGDATABASE") or "").strip()
    user = (env.get("PGUSER") or "").strip()
    pw = (env.get("PGPASSWORD") or "").strip()
    port = (env.get("PGPORT") or "5432").strip()
    if host and db and user and pw:
        return f"postgresql://{user}:{pw}@{host}:{port}/{db}"
    return ""


def is_postgres_configured(env_path: Path = ENV_PATH) -> bool:
    return bool(get_postgres_dsn(env_path))


class DualRow(dict):
    """Dict subclass that also supports integer indexing like sqlite3.Row."""

    def __init__(self, mapping: dict[str, Any]):
        super().__init__(mapping)
        self._values = list(mapping.values())

    def __getitem__(self, key: str | int) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


class PgCursorWrapper:
    def __init__(self, cur: Any):
        self._cur = cur
        self.rowcount = getattr(cur, "rowcount", 0)

    def fetchone(self) -> DualRow | None:
        row = self._cur.fetchone()
        return DualRow(row) if isinstance(row, dict) else row

    def fetchall(self) -> list[DualRow]:
        rows = self._cur.fetchall()
        return [DualRow(r) if isinstance(r, dict) else r for r in rows]


def _translate_sql(sql: str) -> str:
    # Convert sqlite-style INSERT OR IGNORE to PostgreSQL ON CONFLICT DO NOTHING
    out = re.sub(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", sql, flags=re.IGNORECASE)
    if re.search(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", sql, flags=re.IGNORECASE):
        out = out.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    # Replace ? placeholders outside single-quoted string literals with %s
    parts: list[str] = []
    in_quote = False
    i = 0
    while i < len(out):
        ch = out[i]
        if ch == "'" and (i == 0 or out[i - 1] != "\\"):
            in_quote = not in_quote
            parts.append(ch)
        elif ch == "?" and not in_quote:
            parts.append("%s")
        else:
            parts.append(ch)
        i += 1
    return "".join(parts)


import threading

_THREAD_LOCAL = threading.local()


class PgConnWrapper:
    def __init__(self, dsn: str):
        import psycopg
        from psycopg.rows import dict_row

        con = getattr(_THREAD_LOCAL, "pg_con", None)
        if con is not None and getattr(_THREAD_LOCAL, "pg_dsn", None) == dsn and not con.closed:
            self._con = con
            self._reused = True
        else:
            self._con = psycopg.connect(dsn, row_factory=dict_row)
            _THREAD_LOCAL.pg_con = self._con
            _THREAD_LOCAL.pg_dsn = dsn
            self._reused = False

    def execute(self, sql: str, params: tuple | list = ()) -> PgCursorWrapper:
        translated = _translate_sql(sql)
        cur = self._con.execute(translated, tuple(params) if params else None)
        return PgCursorWrapper(cur)

    def executescript(self, script: str) -> None:
        for stmt in script.split(";"):
            clean = stmt.strip()
            if clean:
                self._con.execute(clean)

    def commit(self) -> None:
        self._con.commit()

    def close(self) -> None:
        # Keep thread-local connection open for reuse; rollback any uncommitted read txn
        try:
            if not self._con.closed:
                self._con.rollback()
        except Exception:
            pass


_INIT_LOCK = threading.Lock()
_INITIALIZED_DSNS: set[str] = set()


def init_pg_schema(dsn: str) -> None:
    if dsn in _INITIALIZED_DSNS:
        return
    with _INIT_LOCK:
        if dsn in _INITIALIZED_DSNS:
            return
        con = PgConnWrapper(dsn)
        try:
            con.executescript(_PG_SCHEMA)
            con.execute("ALTER TABLE leads ADD COLUMN IF NOT EXISTS category_slug TEXT DEFAULT ''")
            con.commit()
            _INITIALIZED_DSNS.add(dsn)
        except Exception:
            con.close()
            raise
        finally:
            con.close()
