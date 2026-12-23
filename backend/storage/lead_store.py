"""SQLite persistence layer for GenPixel leads, multi-emails, audits, and outreach."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.storage import pg_adapter
from backend.pipeline.india_utils import normalize_indian_phone
from backend.pipeline.scoring_v2 import compute_outreach_priority, score_lead_v2
from backend.outreach.whatsapp_composer import (
    build_whatsapp_message,
    build_whatsapp_url,
    resolve_whatsapp_contact,
)

ROOT_DIR = Path(__file__).resolve().parents[2]
DB_PATH = ROOT_DIR / "data" / "leadgen.db"

_SCHEMA = """
PRAGMA journal_mode=WAL;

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
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id TEXT NOT NULL,
    method TEXT NOT NULL,
    pages_checked INTEGER DEFAULT 0,
    emails_found INTEGER DEFAULT 0,
    status TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outreach_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    action TEXT NOT NULL,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sent_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    email TEXT NOT NULL,
    business TEXT DEFAULT '',
    category TEXT DEFAULT '',
    category_slug TEXT DEFAULT '',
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
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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


_CATEGORY_SLUG_RULES: list[tuple[tuple[str, ...], str]] = [
    (("clinic", "clinics", "dentist", "dental", "hospital", "doctor", "medical", "physio", "pharmacy", "diagnostic", "health", "vet"), "clinic"),
    (("restaurant", "restaurants", "cafe", "cafes", "coffee", "bakery", "bakeries", "pizza", "bistro", "diner", "food", "catering", "hotel", "bar"), "restaurant"),
    (("salon", "salons", "beauty", "spa", "hair", "barber", "nail", "parlour", "parlor"), "salon"),
    (("gym", "gyms", "fitness", "yoga", "pilates", "crossfit"), "gym"),
    (("real_estate", "real estate", "realtor", "property", "builder", "broker"), "real_estate"),
    (("auto_repair", "auto", "garage", "car", "mechanic", "motors"), "auto_repair"),
    (("startup", "tech", "software", "saas", "app"), "startup"),
    (("agency", "marketing", "digital_agency", "creative", "design"), "agency"),
    (("ecommerce", "shop", "store", "boutique", "retail", "clothing", "jewel"), "ecommerce"),
    (("consulting", "consult", "legal", "lawyer", "accountant", "ca", "finance"), "consulting"),
]


def normalize_category_slug(category: str, name: str = "") -> str:
    """Return a canonical category slug (e.g. 'clinic', 'restaurant', 'real_estate')."""
    text = re.sub(r"[^a-z0-9]+", " ", f"{category or ''} {name or ''}".lower()).strip()
    if not text:
        return "other"
    for keywords, slug in _CATEGORY_SLUG_RULES:
        if any(re.search(rf"\b{re.escape(kw.replace('_', ' '))}\b", text) for kw in keywords):
            return slug
    raw_slug = re.sub(r"[^a-z0-9]+", "_", (category or "").lower()).strip("_")
    return raw_slug or "other"


def _use_postgres(db_path: Path = DB_PATH) -> str:
    if "unittest" in sys.modules:
        return ""
    try:
        if Path(db_path).resolve() == DB_PATH.resolve():
            return pg_adapter.get_postgres_dsn()
    except Exception:
        pass
    return ""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect(db_path: Path = DB_PATH):
    dsn = _use_postgres(db_path)
    if dsn:
        return pg_adapter.PgConnWrapper(dsn)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path), timeout=30)
    con.row_factory = sqlite3.Row
    return con


def init_db(db_path: Path = DB_PATH) -> None:
    dsn = _use_postgres(db_path)
    if dsn:
        pg_adapter.init_pg_schema(dsn)
        return
    con = _connect(db_path)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(leads)").fetchall()}
        if cols and "category_slug" not in cols:
            con.execute("ALTER TABLE leads ADD COLUMN category_slug TEXT DEFAULT ''")
        con.executescript(_SCHEMA)
        if not cols or "category_slug" not in cols:
            rows = con.execute("SELECT id, category, name FROM leads WHERE category_slug = '' OR category_slug IS NULL").fetchall()
            for r in rows:
                con.execute(
                    "UPDATE leads SET category_slug = ? WHERE id = ?",
                    (normalize_category_slug(r["category"], r["name"]), r["id"]),
                )
        con.commit()
    finally:
        con.close()


def _norm_name(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def compute_lead_id(row: dict[str, Any]) -> str:
    name = _norm_name(str(row.get("Business") or row.get("name") or ""))
    city = _norm_name(str(row.get("City") or row.get("city") or ""))
    site = str(row.get("Website") or row.get("website") or "").strip().lower()
    phone = re.sub(r"\D", "", str(row.get("Phone") or row.get("phone") or ""))[-10:]
    raw = f"{name}|{city}|{site or phone}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _map_existing_email_status(raw_status: str) -> str:
    s = (raw_status or "").strip().lower()
    if s in ("deliverable", "verified"):
        return "verified"
    if s in ("likely_valid", "likely valid"):
        return "likely_valid"
    if s in ("risky",):
        return "risky"
    if s in ("invalid", "undeliverable", "rejected"):
        return "invalid"
    return "unverified"


def upsert_leads_from_rows(
    rows: list[dict[str, Any]],
    *,
    source_file: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """Import/upsert exported lead rows into SQLite."""
    init_db(db_path)
    now = _now_iso()
    inserted = 0
    updated = 0

    con = _connect(db_path)
    try:
        for row in rows:
            name = str(row.get("Business") or row.get("name") or "").strip()
            if not name:
                continue
            lead_id = compute_lead_id(row)
            city = str(row.get("City") or row.get("city") or "").strip()
            category = str(row.get("Category") or row.get("category") or "").strip()
            category_slug = normalize_category_slug(category, name)
            address = str(row.get("Address") or row.get("address") or "").strip()
            website = str(row.get("Website") or row.get("website") or "").strip()
            phone_raw = str(row.get("Phone") or row.get("phone") or "").strip()
            why = str(row.get("Why a lead") or row.get("why") or "").strip()
            pitch = str(row.get("Pitch") or row.get("opener") or "").strip()
            owner_name = str(row.get("owner_name") or "").strip()
            source = str(row.get("Source") or row.get("source") or "").strip()
            source_url = str(row.get("Source URL") or row.get("source_url") or "").strip()

            wa_info = resolve_whatsapp_contact(phone_raw)
            email = str(row.get("Email") or row.get("email") or "").strip().lower()
            raw_em_status = str(row.get("email_status") or "").strip()
            em_status = _map_existing_email_status(raw_em_status) if email else ""

            if email and em_status != "invalid":
                contact_status = {
                    "verified": "EMAIL_VERIFIED",
                    "likely_valid": "EMAIL_LIKELY_VALID",
                    "risky": "EMAIL_RISKY",
                    "unverified": "EMAIL_UNVERIFIED",
                }.get(em_status, "EMAIL_UNVERIFIED")
            elif wa_info["phone_e164"] or wa_info["whatsapp_number"]:
                contact_status = "EMAIL_NOT_FOUND"
            else:
                contact_status = "NO_CONTACT_INFO"

            scored = score_lead_v2(
                {
                    "name": name,
                    "category": category,
                    "website": website,
                    "why": why,
                    "phone": wa_info["phone_e164"] or phone_raw,
                    "address": address or city,
                    "owner_name": owner_name,
                }
            )
            priority = compute_outreach_priority(
                quality_score=scored["quality_score"],
                contact_status=contact_status,
                whatsapp_status=wa_info["whatsapp_status"],
                phone_e164=wa_info["phone_e164"],
            )

            existing = con.execute("SELECT id, outreach_status FROM leads WHERE id = ?", (lead_id,)).fetchone()
            if existing:
                updated += 1
                con.execute(
                    """
                    UPDATE leads SET
                        category = COALESCE(NULLIF(?, ''), category),
                        category_slug = COALESCE(NULLIF(?, ''), category_slug),
                        address = COALESCE(NULLIF(?, ''), address),
                        website = COALESCE(NULLIF(?, ''), website),
                        phone_raw = COALESCE(NULLIF(?, ''), phone_raw),
                        phone_e164 = COALESCE(NULLIF(?, ''), phone_e164),
                        phone_type = CASE WHEN ? != 'invalid' THEN ? ELSE phone_type END,
                        whatsapp_number = COALESCE(NULLIF(?, ''), whatsapp_number),
                        whatsapp_status = CASE WHEN ? != 'unavailable' THEN ? ELSE whatsapp_status END,
                        primary_email = COALESCE(NULLIF(primary_email, ''), ?),
                        primary_email_status = COALESCE(NULLIF(primary_email_status, ''), ?),
                        contact_status = CASE WHEN primary_email != '' THEN contact_status ELSE ? END,
                        quality_score = ?,
                        tier = ?,
                        score_breakdown_json = ?,
                        recommended_services_json = ?,
                        outreach_priority = ?,
                        why = COALESCE(NULLIF(?, ''), why),
                        pitch = COALESCE(NULLIF(?, ''), pitch),
                        owner_name = COALESCE(NULLIF(?, ''), owner_name),
                        source = COALESCE(NULLIF(?, ''), source),
                        source_url = COALESCE(NULLIF(?, ''), source_url),
                        source_file = COALESCE(NULLIF(?, ''), source_file),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        category,
                        category_slug,
                        address,
                        website,
                        phone_raw,
                        wa_info["phone_e164"],
                        wa_info["phone_type"],
                        wa_info["phone_type"],
                        wa_info["whatsapp_number"],
                        wa_info["whatsapp_status"],
                        wa_info["whatsapp_status"],
                        email if em_status != "invalid" else "",
                        em_status if em_status != "invalid" else "",
                        contact_status,
                        scored["quality_score"],
                        scored["tier"],
                        json.dumps(scored["breakdown"]),
                        json.dumps(scored["recommended_services"]),
                        priority,
                        why,
                        pitch,
                        owner_name,
                        source,
                        source_url,
                        source_file,
                        now,
                        lead_id,
                    ),
                )
            else:
                inserted += 1
                con.execute(
                    """
                    INSERT INTO leads (
                        id, name, normalized_name, category, category_slug, city, address, website,
                        phone_raw, phone_e164, phone_type, whatsapp_number, whatsapp_status,
                        whatsapp_source_url, primary_email, primary_email_status, contact_status,
                        quality_score, tier, score_breakdown_json, recommended_services_json,
                        outreach_priority, outreach_status, why, pitch, owner_name,
                        source, source_url, source_file, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        lead_id,
                        name,
                        _norm_name(name),
                        category,
                        category_slug,
                        city,
                        address,
                        website,
                        phone_raw,
                        wa_info["phone_e164"],
                        wa_info["phone_type"],
                        wa_info["whatsapp_number"],
                        wa_info["whatsapp_status"],
                        wa_info["whatsapp_source_url"],
                        email if em_status != "invalid" else "",
                        em_status if em_status != "invalid" else "",
                        contact_status,
                        scored["quality_score"],
                        scored["tier"],
                        json.dumps(scored["breakdown"]),
                        json.dumps(scored["recommended_services"]),
                        priority,
                        why,
                        pitch,
                        owner_name,
                        source,
                        source_url,
                        source_file,
                        now,
                        now,
                    ),
                )

            if email and em_status != "invalid":
                con.execute(
                    """
                    INSERT OR IGNORE INTO lead_emails (
                        lead_id, email, is_primary, verification_status,
                        verification_reason, source_url, discovered_at
                    ) VALUES (?, ?, 1, ?, ?, ?, ?)
                    """,
                    (
                        lead_id,
                        email,
                        em_status,
                        str(row.get("email_reason") or ""),
                        str(row.get("email_source_url") or source_url or website),
                        now,
                    ),
                )
        con.commit()
    finally:
        con.close()
    return {"inserted": inserted, "updated": updated}


def apply_enrichment_result(
    lead_id: str,
    enrich_res: dict[str, Any],
    *,
    method: str = "http_crawl",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Persist multi-email, WhatsApp, and website audit results for a lead."""
    init_db(db_path)
    now = _now_iso()
    con = _connect(db_path)
    try:
        row = con.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        if not row:
            raise KeyError(f"Lead not found: {lead_id}")
        lead_d = dict(row)

        emails = enrich_res.get("emails") or []
        for em in emails:
            con.execute(
                """
                INSERT INTO lead_emails (
                    lead_id, email, is_primary, verification_status,
                    verification_reason, source_url, discovered_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(lead_id, email) DO UPDATE SET
                    is_primary = excluded.is_primary,
                    verification_status = excluded.verification_status,
                    verification_reason = excluded.verification_reason,
                    source_url = COALESCE(NULLIF(excluded.source_url, ''), lead_emails.source_url)
                """,
                (
                    lead_id,
                    em["email"],
                    1 if em.get("is_primary") else 0,
                    em.get("verification_status", "unverified"),
                    em.get("verification_reason", ""),
                    em.get("source_url", ""),
                    em.get("discovered_at", now),
                ),
            )

        audit = enrich_res.get("audit_signals") or {}
        con.execute(
            """
            INSERT INTO website_audits (
                lead_id, reachable, https, mobile_viewport, load_ms, builder,
                copyright_year, has_enquiry_form, has_ecommerce, has_booking,
                needs_js_render, cloudflare_blocked, audited_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lead_id,
                1 if audit.get("reachable") else 0,
                1 if audit.get("https") else 0,
                1 if audit.get("mobile_viewport") else 0,
                audit.get("load_ms"),
                audit.get("builder", ""),
                audit.get("copyright_year"),
                1 if audit.get("has_enquiry_form") else 0,
                1 if audit.get("has_ecommerce") else 0,
                1 if audit.get("has_booking") else 0,
                1 if audit.get("needs_js_render") else 0,
                1 if audit.get("cloudflare_blocked") else 0,
                now,
            ),
        )

        wa_info = resolve_whatsapp_contact(
            lead_d.get("phone_raw") or lead_d.get("phone_e164") or "",
            enrich_res.get("whatsapp_links") or [],
        )
        if not wa_info["phone_e164"] and enrich_res.get("tel_phones"):
            wa_info = resolve_whatsapp_contact(
                enrich_res["tel_phones"][0],
                enrich_res.get("whatsapp_links") or [],
            )

        primary_email = enrich_res.get("primary_email") or lead_d.get("primary_email") or ""
        primary_status = enrich_res.get("primary_email_status") or lead_d.get("primary_email_status") or ""
        contact_status = enrich_res.get("contact_status") or lead_d.get("contact_status") or "EMAIL_NOT_FOUND"

        scored = score_lead_v2(
            {
                "name": lead_d["name"],
                "category": lead_d["category"],
                "website": lead_d["website"],
                "why": lead_d["why"],
                "phone": wa_info["phone_e164"] or lead_d["phone_raw"],
                "address": lead_d["address"] or lead_d["city"],
                "owner_name": lead_d["owner_name"],
            },
            audit=audit,
        )
        priority = compute_outreach_priority(
            quality_score=scored["quality_score"],
            contact_status=contact_status,
            whatsapp_status=wa_info["whatsapp_status"] if wa_info["whatsapp_number"] else lead_d["whatsapp_status"],
            phone_e164=wa_info["phone_e164"] or lead_d["phone_e164"],
        )

        con.execute(
            """
            UPDATE leads SET
                phone_e164 = COALESCE(NULLIF(?, ''), phone_e164),
                phone_type = CASE WHEN ? != 'invalid' THEN ? ELSE phone_type END,
                whatsapp_number = COALESCE(NULLIF(?, ''), whatsapp_number),
                whatsapp_status = CASE WHEN ? != 'unavailable' THEN ? ELSE whatsapp_status END,
                whatsapp_source_url = COALESCE(NULLIF(?, ''), whatsapp_source_url),
                primary_email = ?,
                primary_email_status = ?,
                contact_status = ?,
                quality_score = ?,
                tier = ?,
                score_breakdown_json = ?,
                recommended_services_json = ?,
                outreach_priority = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                wa_info["phone_e164"],
                wa_info["phone_type"],
                wa_info["phone_type"],
                wa_info["whatsapp_number"],
                wa_info["whatsapp_status"],
                wa_info["whatsapp_status"],
                wa_info["whatsapp_source_url"],
                primary_email,
                primary_status,
                contact_status,
                scored["quality_score"],
                scored["tier"],
                json.dumps(scored["breakdown"]),
                json.dumps(scored["recommended_services"]),
                priority,
                now,
                lead_id,
            ),
        )

        con.execute(
            """
            INSERT INTO enrichment_history (lead_id, method, pages_checked, emails_found, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                lead_id,
                method,
                int(enrich_res.get("pages_checked", 0)),
                len(emails),
                contact_status,
                now,
            ),
        )
        con.commit()
    finally:
        con.close()
    return get_lead_detail(lead_id, db_path=db_path) or {}


def _hydrate_lead(row: sqlite3.Row, emails_by_lead: dict[str, list[dict]], sender_name: str = "GenPixel Team") -> dict[str, Any]:
    d = dict(row)
    d["score_breakdown"] = json.loads(d.pop("score_breakdown_json", "{}") or "{}")
    d["recommended_services"] = json.loads(d.pop("recommended_services_json", "[]") or "[]")
    d["emails"] = emails_by_lead.get(d["id"], [])
    wa_msg = build_whatsapp_message(d, sender_name=sender_name) if d.get("whatsapp_number") else ""
    d["whatsapp_draft"] = wa_msg
    d["whatsapp_url"] = build_whatsapp_url(d.get("whatsapp_number", ""), wa_msg) if d.get("whatsapp_number") else ""
    return d


def list_leads(
    *,
    contact_filter: str = "all",
    min_score: int = 0,
    category: str = "",
    city: str = "",
    outreach_status: str = "",
    priority: str = "",
    source_file: str = "",
    search: str = "",
    sender_name: str = "GenPixel Team",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    init_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute("SELECT * FROM leads ORDER BY created_at DESC, updated_at DESC, quality_score DESC").fetchall()
        email_rows = con.execute("SELECT * FROM lead_emails ORDER BY is_primary DESC, id ASC").fetchall()
    finally:
        con.close()

    emails_by_lead: dict[str, list[dict]] = {}
    for er in email_rows:
        emails_by_lead.setdefault(er["lead_id"], []).append(dict(er))

    all_leads = [_hydrate_lead(r, emails_by_lead, sender_name=sender_name) for r in rows]
    for l in all_leads:
        if not l.get("category_slug"):
            l["category_slug"] = normalize_category_slug(l.get("category", ""), l.get("name", ""))
    categories = sorted({l["category"] for l in all_leads if l.get("category")})
    slug_counts: dict[str, int] = {}
    for l in all_leads:
        sl = l.get("category_slug") or "other"
        slug_counts[sl] = slug_counts.get(sl, 0) + 1
    category_slugs = [
        {"slug": sl, "count": cnt}
        for sl, cnt in sorted(slug_counts.items(), key=lambda x: (-x[1], x[0]))
    ]
    cities = sorted({l["city"] for l in all_leads if l.get("city")})

    counts = {
        "total": len(all_leads),
        "has_email": sum(1 for l in all_leads if l.get("primary_email")),
        "no_email": sum(1 for l in all_leads if not l.get("primary_email")),
        "has_whatsapp": sum(1 for l in all_leads if l.get("whatsapp_number")),
        "phone_only": sum(
            1 for l in all_leads if not l.get("primary_email") and not l.get("whatsapp_number") and l.get("phone_e164")
        ),
        "no_contact": sum(1 for l in all_leads if l.get("contact_status") == "NO_CONTACT_INFO"),
        "high_quality": sum(1 for l in all_leads if int(l.get("quality_score") or 0) >= 70),
    }

    filtered: list[dict] = []
    q = search.strip().lower()
    for l in all_leads:
        if source_file and l.get("source_file") != source_file:
            continue
        if min_score and int(l.get("quality_score") or 0) < min_score:
            continue
        if category and l.get("category") != category and l.get("category_slug") != category:
            continue
        if city and l.get("city") != city:
            continue
        if outreach_status and l.get("outreach_status") != outreach_status:
            continue
        if priority and l.get("outreach_priority") != priority:
            continue

        if contact_filter == "has_email" and not l.get("primary_email"):
            continue
        elif contact_filter == "no_email" and l.get("primary_email"):
            continue
        elif contact_filter == "has_whatsapp" and not l.get("whatsapp_number"):
            continue
        elif contact_filter == "phone_only" and (
            l.get("primary_email") or l.get("whatsapp_number") or not l.get("phone_e164")
        ):
            continue
        elif contact_filter == "no_contact" and l.get("contact_status") != "NO_CONTACT_INFO":
            continue

        if q:
            hay = " ".join(
                str(l.get(k) or "")
                for k in ("name", "category", "city", "website", "primary_email", "phone_e164")
            ).lower()
            if q not in hay:
                continue
        filtered.append(l)

    return {
        "counts": counts,
        "leads": filtered,
        "facets": {"categories": categories, "category_slugs": category_slugs, "cities": cities},
    }


def get_lead_detail(lead_id: str, *, sender_name: str = "GenPixel Team", db_path: Path = DB_PATH) -> dict[str, Any] | None:
    init_db(db_path)
    con = _connect(db_path)
    try:
        row = con.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        if not row:
            return None
        emails = [dict(r) for r in con.execute("SELECT * FROM lead_emails WHERE lead_id = ? ORDER BY is_primary DESC", (lead_id,)).fetchall()]
        audit_row = con.execute("SELECT * FROM website_audits WHERE lead_id = ? ORDER BY id DESC LIMIT 1", (lead_id,)).fetchone()
        history = [dict(r) for r in con.execute("SELECT * FROM enrichment_history WHERE lead_id = ? ORDER BY id DESC", (lead_id,)).fetchall()]
        events = [dict(r) for r in con.execute("SELECT * FROM outreach_events WHERE lead_id = ? ORDER BY id DESC", (lead_id,)).fetchall()]
    finally:
        con.close()

    detail = _hydrate_lead(row, {lead_id: emails}, sender_name=sender_name)
    detail["audit"] = dict(audit_row) if audit_row else None
    detail["enrichment_history"] = history
    detail["outreach_events"] = events
    return detail


def update_outreach_status(
    lead_id: str,
    status: str,
    *,
    channel: str = "manual",
    notes: str = "",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    allowed = {"new", "contacted", "interested", "not_interested", "replied"}
    clean_status = (status or "").strip().lower()
    if clean_status not in allowed:
        raise ValueError(f"Invalid outreach_status: {status}")

    init_db(db_path)
    now = _now_iso()
    con = _connect(db_path)
    try:
        cur = con.execute(
            "UPDATE leads SET outreach_status = ?, updated_at = ? WHERE id = ?",
            (clean_status, now, lead_id),
        )
        if cur.rowcount == 0:
            raise KeyError(f"Lead not found: {lead_id}")
        con.execute(
            "INSERT INTO outreach_events (lead_id, channel, action, notes, created_at) VALUES (?, ?, ?, ?, ?)",
            (lead_id, channel, f"marked_{clean_status}", notes, now),
        )
        con.commit()
    finally:
        con.close()
    return get_lead_detail(lead_id, db_path=db_path) or {}


def get_analytics(db_path: Path = DB_PATH) -> dict[str, Any]:
    init_db(db_path)
    con = _connect(db_path)
    try:
        total = con.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
        with_website = con.execute("SELECT COUNT(*) FROM leads WHERE website != ''").fetchone()[0]
        with_email = con.execute("SELECT COUNT(*) FROM leads WHERE primary_email != ''").fetchone()[0]
        with_wa = con.execute("SELECT COUNT(*) FROM leads WHERE whatsapp_number != ''").fetchone()[0]
        verified_emails = con.execute(
            "SELECT COUNT(*) FROM leads WHERE primary_email != '' AND lower(primary_email_status) IN ('verified', 'likely_valid')"
        ).fetchone()[0]
        contacted = con.execute(
            """
            SELECT COUNT(*) FROM leads
            WHERE outreach_status IN ('contacted', 'interested', 'replied')
               OR (primary_email != '' AND lower(primary_email) IN (
                   SELECT DISTINCT lower(email) FROM sent_log WHERE lower(status) = 'sent' AND email != ''
               ))
            """
        ).fetchone()[0]
        interested = con.execute("SELECT COUNT(*) FROM leads WHERE outreach_status = 'interested'").fetchone()[0]
        replied = con.execute("SELECT COUNT(*) FROM leads WHERE outreach_status IN ('replied', 'interested')").fetchone()[0]
        emails_sent = con.execute(
            "SELECT COUNT(DISTINCT lower(email)) FROM sent_log WHERE lower(status) = 'sent' AND email != ''"
        ).fetchone()[0]
        sent_ok = con.execute("SELECT COUNT(*) FROM sent_log WHERE lower(status) = 'sent'").fetchone()[0]
        sent_failed = con.execute("SELECT COUNT(*) FROM sent_log WHERE lower(status) = 'failed'").fetchone()[0]
        suppressed_count = con.execute("SELECT COUNT(*) FROM suppression_list").fetchone()[0]

        by_priority = {
            r[0]: r[1]
            for r in con.execute("SELECT outreach_priority, COUNT(*) FROM leads GROUP BY outreach_priority").fetchall()
        }
        by_category = [
            {
                "category": r["category_slug"] or "other",
                "total": int(r["cnt"] or 0),
                "with_email": int(r["with_email"] or 0),
                "with_whatsapp": int(r["with_whatsapp"] or 0),
                "contacted": int(r["contacted"] or 0),
            }
            for r in con.execute(
                """
                SELECT COALESCE(NULLIF(category_slug, ''), 'other') AS category_slug,
                       COUNT(*) AS cnt,
                       SUM(CASE WHEN primary_email != '' THEN 1 ELSE 0 END) AS with_email,
                       SUM(CASE WHEN whatsapp_number != '' THEN 1 ELSE 0 END) AS with_whatsapp,
                       SUM(CASE WHEN outreach_status IN ('contacted', 'interested', 'replied') THEN 1 ELSE 0 END) AS contacted
                FROM leads
                GROUP BY COALESCE(NULLIF(category_slug, ''), 'other')
                ORDER BY cnt DESC
                """
            ).fetchall()
        ]
        by_source = [
            {"source": r["source"] or "unknown", "total": int(r["cnt"] or 0), "with_email": int(r["with_email"] or 0), "with_whatsapp": int(r["with_whatsapp"] or 0)}
            for r in con.execute(
                """
                SELECT source, COUNT(*) AS cnt,
                       SUM(CASE WHEN primary_email != '' THEN 1 ELSE 0 END) AS with_email,
                       SUM(CASE WHEN whatsapp_number != '' THEN 1 ELSE 0 END) AS with_whatsapp
                FROM leads GROUP BY source ORDER BY cnt DESC
                """
            ).fetchall()
        ]
    finally:
        con.close()

    return {
        "funnel": {
            "total": total,
            "with_website": with_website,
            "with_email": with_email,
            "verified_emails": verified_emails,
            "with_whatsapp": with_wa,
            "contacted": contacted,
            "emails_sent": emails_sent,
            "replied": replied,
            "interested": interested,
        },
        "delivery": {
            "sent": sent_ok,
            "failed": sent_failed,
            "suppressed": suppressed_count,
        },
        "by_priority": by_priority,
        "by_category": by_category,
        "by_source": by_source,
    }


def delete_leads_by_source_file(source_file: str, db_path: Path = DB_PATH) -> int:
    """Remove leads belonging to a deleted export file."""
    if not source_file:
        return 0
    init_db(db_path)
    con = _connect(db_path)
    try:
        ids = [r[0] for r in con.execute("SELECT id FROM leads WHERE source_file = ?", (source_file,)).fetchall()]
        if ids:
            placeholders = ",".join("?" for _ in ids)
            for tbl in ("lead_emails", "website_audits", "enrichment_history", "outreach_events"):
                con.execute(f"DELETE FROM {tbl} WHERE lead_id IN ({placeholders})", ids)
            con.execute(f"DELETE FROM leads WHERE id IN ({placeholders})", ids)
        con.commit()
        return len(ids)
    finally:
        con.close()


def clear_all_leads(db_path: Path = DB_PATH) -> int:
    """Remove all leads and related child records from the database."""
    init_db(db_path)
    con = _connect(db_path)
    try:
        cnt = con.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
        for tbl in ("lead_emails", "website_audits", "enrichment_history", "outreach_events", "leads"):
            con.execute(f"DELETE FROM {tbl}")
        con.commit()
        return int(cnt)
    finally:
        con.close()


# ── Sent Log (SQLite) ─────────────────────────────────────────────────────────


def add_sent_log(entry: dict[str, Any], db_path: Path = DB_PATH) -> None:
    init_db(db_path)
    em = str(entry.get("email") or "").strip()
    st = str(entry.get("status") or "sent")
    now = _now_iso()
    con = _connect(db_path)
    try:
        con.execute(
            """
            INSERT INTO sent_log (timestamp, email, business, category, city, tier, subject, status, source_file, error)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(entry.get("timestamp") or now),
                em,
                str(entry.get("business") or ""),
                str(entry.get("category") or ""),
                str(entry.get("city") or ""),
                str(entry.get("tier") or ""),
                str(entry.get("subject") or ""),
                st,
                str(entry.get("source_file") or ""),
                str(entry.get("error") or ""),
            ),
        )
        if em and st.strip().lower() == "sent":
            con.execute(
                """
                UPDATE leads SET outreach_status = 'contacted', updated_at = ?
                WHERE lower(primary_email) = lower(?) AND outreach_status = 'new'
                """,
                (now, em),
            )
        con.commit()
    finally:
        con.close()


def get_sent_emails_set(db_path: Path = DB_PATH) -> set[str]:
    init_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute(
            "SELECT DISTINCT lower(email) FROM sent_log WHERE lower(status) = 'sent' AND email != ''"
        ).fetchall()
        return {r[0] for r in rows if r[0]}
    finally:
        con.close()


def list_sent_log(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    init_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute("SELECT * FROM sent_log ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def list_sent_log_paged(
    *,
    page: int = 1,
    page_size: int = 25,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    init_db(db_path)
    pg = max(1, int(page or 1))
    sz = max(1, min(200, int(page_size or 25)))
    offset = (pg - 1) * sz
    con = _connect(db_path)
    try:
        total = int(con.execute("SELECT COUNT(*) FROM sent_log").fetchone()[0])
        rows = con.execute(
            "SELECT * FROM sent_log ORDER BY id DESC LIMIT ? OFFSET ?",
            (sz, offset),
        ).fetchall()
        return {
            "rows": [dict(r) for r in rows],
            "total": total,
            "page": pg,
            "page_size": sz,
        }
    finally:
        con.close()


def delete_sent_log(
    *,
    delete_all: bool = False,
    timestamp: str = "",
    email: str = "",
    db_path: Path = DB_PATH,
) -> int:
    init_db(db_path)
    con = _connect(db_path)
    try:
        if delete_all:
            cur = con.execute("DELETE FROM sent_log")
        else:
            clauses = []
            params: list[str] = []
            if timestamp:
                clauses.append("timestamp = ?")
                params.append(timestamp)
            if email:
                clauses.append("lower(email) = ?")
                params.append(email.strip().lower())
            if not clauses:
                return 0
            cur = con.execute(f"DELETE FROM sent_log WHERE {' AND '.join(clauses)}", params)
        con.commit()
        return int(cur.rowcount or 0)
    finally:
        con.close()


# ── Outreach Queue (SQLite) ───────────────────────────────────────────────────


def load_queue_db(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    init_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute("SELECT payload_json FROM outreach_queue ORDER BY updated_at ASC, scheduled_for_utc ASC").fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                item = json.loads(r[0])
                if isinstance(item, dict):
                    out.append(item)
            except Exception:
                continue
        return out
    finally:
        con.close()


# ── Users (Auth) ──────────────────────────────────────────────────────────────


def upsert_user(
    *,
    email: str,
    password_hash: str,
    name: str = "",
    role: str = "admin",
    is_active: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    clean_email = (email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        raise ValueError("Valid email is required")
    init_db(db_path)
    now = _now_iso()
    con = _connect(db_path)
    try:
        con.execute(
            """
            INSERT INTO users (email, name, password_hash, role, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(email) DO UPDATE SET
                name = COALESCE(NULLIF(excluded.name, ''), users.name),
                password_hash = excluded.password_hash,
                role = excluded.role,
                is_active = excluded.is_active
            """,
            (clean_email, (name or "").strip(), password_hash, role, 1 if is_active else 0, now),
        )
        con.commit()
        row = con.execute(
            "SELECT id, email, name, role, is_active, created_at FROM users WHERE email = ?",
            (clean_email,),
        ).fetchone()
        return dict(row) if row else {}
    finally:
        con.close()


def get_user_by_email(email: str, *, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return None
    init_db(db_path)
    con = _connect(db_path)
    try:
        row = con.execute("SELECT * FROM users WHERE email = ?", (clean_email,)).fetchone()
        return dict(row) if row else None
    finally:
        con.close()


def count_users(*, db_path: Path = DB_PATH) -> int:
    init_db(db_path)
    con = _connect(db_path)
    try:
        return int(con.execute("SELECT COUNT(*) FROM users").fetchone()[0])
    finally:
        con.close()


def save_queue_db(items: list[dict[str, Any]], db_path: Path = DB_PATH) -> None:
    init_db(db_path)
    now = _now_iso()
    con = _connect(db_path)
    try:
        con.execute("DELETE FROM outreach_queue")
        for it in items:
            if not isinstance(it, dict):
                continue
            item_id = str(it.get("id") or "")
            if not item_id:
                continue
            con.execute(
                """
                INSERT INTO outreach_queue (id, idempotency_key, status, scheduled_for_utc, approved, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    str(it.get("idempotency_key") or ""),
                    str(it.get("status") or "queued"),
                    str(it.get("scheduled_for_utc") or ""),
                    1 if it.get("approved") else 0,
                    json.dumps(it, ensure_ascii=False),
                    now,
                ),
            )
        con.commit()
    finally:
        con.close()


# ── Suppression List (SQLite) ─────────────────────────────────────────────────


def load_suppressed_db(db_path: Path = DB_PATH) -> dict[str, dict[str, str]]:
    init_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute("SELECT email, reason, source, created_at FROM suppression_list").fetchall()
        return {
            r["email"]: {
                "email": r["email"],
                "reason": r["reason"] or "",
                "source": r["source"] or "",
                "timestamp": r["created_at"] or "",
            }
            for r in rows
        }
    finally:
        con.close()


def add_suppression_db(email: str, *, reason: str = "opt_out", source: str = "manual", db_path: Path = DB_PATH) -> bool:
    em = (email or "").strip().lower()
    if not em or "@" not in em:
        return False
    init_db(db_path)
    now = _now_iso()
    con = _connect(db_path)
    try:
        cur = con.execute("SELECT email FROM suppression_list WHERE email = ?", (em,)).fetchone()
        if cur:
            return False
        con.execute(
            "INSERT INTO suppression_list (email, reason, source, created_at) VALUES (?, ?, ?, ?)",
            (em, reason.strip(), source.strip(), now),
        )
        con.commit()
        return True
    finally:
        con.close()


def remove_suppression_db(email: str, db_path: Path = DB_PATH) -> bool:
    em = (email or "").strip().lower()
    if not em:
        return False
    init_db(db_path)
    con = _connect(db_path)
    try:
        cur = con.execute("DELETE FROM suppression_list WHERE email = ?", (em,))
        con.commit()
        return (cur.rowcount or 0) > 0
    finally:
        con.close()


def list_suppressed_db(db_path: Path = DB_PATH) -> list[dict[str, str]]:
    init_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute(
            "SELECT email, reason, source, created_at AS timestamp FROM suppression_list ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


# ── Rotation State (SQLite) ───────────────────────────────────────────────────


def load_rotation_state_db(db_path: Path = DB_PATH) -> dict[str, Any]:
    init_db(db_path)
    con = _connect(db_path)
    try:
        row = con.execute("SELECT state_json FROM rotation_state WHERE key = 'default'").fetchone()
        if row:
            data = json.loads(row[0])
            if isinstance(data, dict):
                data.setdefault("slots", {})
                data.setdefault("history", [])
                return data
    except Exception:
        pass
    finally:
        con.close()
    return {"slots": {}, "history": []}


def save_rotation_state_db(state: dict[str, Any], db_path: Path = DB_PATH) -> None:
    init_db(db_path)
    now = _now_iso()
    con = _connect(db_path)
    try:
        con.execute(
            """
            INSERT INTO rotation_state (key, state_json, updated_at) VALUES ('default', ?, ?)
            ON CONFLICT(key) DO UPDATE SET state_json = excluded.state_json, updated_at = excluded.updated_at
            """,
            (json.dumps(state, indent=2), now),
        )
        con.commit()
    finally:
        con.close()


# ── One-time Legacy Migration ─────────────────────────────────────────────────


def migrate_legacy_files(data_dir: Path | None = None, db_path: Path = DB_PATH) -> dict[str, int]:
    """Idempotently import existing sent_log.csv, outreach_queue.json, do_not_email.csv,
    and rotation_state.json into SQLite when the corresponding DB tables are empty."""
    import csv

    d_dir = data_dir or (ROOT_DIR / "data")
    init_db(db_path)
    migrated = {"sent_log": 0, "outreach_queue": 0, "suppression_list": 0, "rotation_state": 0}
    con = _connect(db_path)
    try:
        # 1. sent_log.csv
        sent_csv = d_dir / "sent_log.csv"
        if sent_csv.exists() and con.execute("SELECT COUNT(*) FROM sent_log").fetchone()[0] == 0:
            with sent_csv.open("r", encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    add_sent_log(row, db_path=db_path)
                    migrated["sent_log"] += 1

        # 2. outreach_queue.json
        q_json = d_dir / "outreach_queue.json"
        if q_json.exists() and con.execute("SELECT COUNT(*) FROM outreach_queue").fetchone()[0] == 0:
            try:
                items = json.loads(q_json.read_text(encoding="utf-8"))
                if isinstance(items, list) and items:
                    save_queue_db(items, db_path=db_path)
                    migrated["outreach_queue"] = len(items)
            except Exception:
                pass

        # 3. do_not_email.csv
        dnc_csv = d_dir / "do_not_email.csv"
        if dnc_csv.exists() and con.execute("SELECT COUNT(*) FROM suppression_list").fetchone()[0] == 0:
            with dnc_csv.open("r", encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    em = (row.get("email") or "").strip().lower()
                    if add_suppression_db(
                        em,
                        reason=row.get("reason") or "opt_out",
                        source=row.get("source") or "legacy_csv",
                        db_path=db_path,
                    ):
                        migrated["suppression_list"] += 1

        # 4. rotation_state.json
        rot_json = d_dir / "rotation_state.json"
        if rot_json.exists() and con.execute("SELECT COUNT(*) FROM rotation_state").fetchone()[0] == 0:
            try:
                st = json.loads(rot_json.read_text(encoding="utf-8"))
                if isinstance(st, dict):
                    save_rotation_state_db(st, db_path=db_path)
                    migrated["rotation_state"] = 1
            except Exception:
                pass
    finally:
        con.close()
    return migrated


def upsert_sending_account(
    email: str,
    *,
    account_type: str = "gmail_free",
    smtp_host: str = "smtp.gmail.com",
    daily_message_limit: int = 500,
    daily_recipient_limit: int = 500,
    is_active: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    clean_email = (email or "").strip().lower()
    if not clean_email:
        raise ValueError("Sending account email cannot be empty")
    init_db(db_path)
    now = _now_iso()
    con = _connect(db_path)
    try:
        con.execute(
            """
            INSERT INTO sending_accounts (
                email, account_type, smtp_host, daily_message_limit,
                daily_recipient_limit, restricted_until, restriction_reason,
                is_active, updated_at
            ) VALUES (?, ?, ?, ?, ?, '', '', ?, ?)
            ON CONFLICT(email) DO UPDATE SET
                account_type = excluded.account_type,
                smtp_host = excluded.smtp_host,
                daily_message_limit = excluded.daily_message_limit,
                daily_recipient_limit = excluded.daily_recipient_limit,
                is_active = excluded.is_active,
                updated_at = excluded.updated_at
            """,
            (
                clean_email,
                account_type,
                smtp_host,
                int(daily_message_limit),
                int(daily_recipient_limit),
                1 if is_active else 0,
                now,
            ),
        )
        con.commit()
        row = con.execute("SELECT * FROM sending_accounts WHERE email = ?", (clean_email,)).fetchone()
        return dict(row) if row else {}
    finally:
        con.close()


def get_sending_account(email: str, *, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return None
    init_db(db_path)
    con = _connect(db_path)
    try:
        row = con.execute("SELECT * FROM sending_accounts WHERE email = ?", (clean_email,)).fetchone()
        return dict(row) if row else None
    finally:
        con.close()


def list_sending_accounts(*, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    init_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute("SELECT * FROM sending_accounts ORDER BY email ASC").fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def set_account_restriction(
    email: str,
    *,
    restricted_until: str,
    reason: str = "",
    db_path: Path = DB_PATH,
) -> None:
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return
    init_db(db_path)
    now = _now_iso()
    con = _connect(db_path)
    try:
        con.execute(
            """
            UPDATE sending_accounts
            SET restricted_until = ?, restriction_reason = ?, updated_at = ?
            WHERE email = ?
            """,
            (restricted_until, reason, now, clean_email),
        )
        con.commit()
    finally:
        con.close()


def record_smtp_send_event(
    *,
    sender_email: str,
    message_id: str,
    recipient_count: int = 1,
    status: str = "accepted",
    smtp_code: int | None = None,
    error_text: str = "",
    sent_at: str | None = None,
    db_path: Path = DB_PATH,
) -> bool:
    """Insert an SMTP send event idempotently by message_id. Returns True if inserted."""
    clean_sender = (sender_email or "").strip().lower()
    if not clean_sender:
        return False
    init_db(db_path)
    ts = sent_at or _now_iso()
    con = _connect(db_path)
    try:
        cur = con.execute(
            """
            INSERT OR IGNORE INTO smtp_send_events (
                sender_email, message_id, recipient_count, status,
                smtp_code, error_text, sent_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_sender,
                message_id or None,
                max(1, int(recipient_count)),
                status,
                smtp_code,
                (error_text or "")[:500],
                ts,
            ),
        )
        con.commit()
        return cur.rowcount > 0
    finally:
        con.close()


def list_smtp_events_since(
    sender_email: str,
    since_iso: str,
    *,
    status: str = "accepted",
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clean_sender = (sender_email or "").strip().lower()
    if not clean_sender:
        return []
    init_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute(
            """
            SELECT * FROM smtp_send_events
            WHERE sender_email = ? AND status = ? AND sent_at >= ?
            ORDER BY sent_at ASC
            """,
            (clean_sender, status, since_iso),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


# ── App Settings & Structured Logs ────────────────────────────────────────────


def load_settings_db(key: str = "studio_settings", *, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    init_db(db_path)
    con = _connect(db_path)
    try:
        rows = con.execute("SELECT key, value_json FROM app_settings ORDER BY key ASC").fetchall()
        if not rows:
            return None
        if len(rows) == 1 and rows[0]["key"] == key:
            legacy = json.loads(rows[0]["value_json"])
            if isinstance(legacy, dict):
                con.close()
                save_settings_db(legacy, key=key, db_path=db_path)
                return legacy
            return None
        out: dict[str, Any] = {}
        for r in rows:
            k = r["key"]
            if k == key:
                continue
            try:
                out[k] = json.loads(r["value_json"])
            except Exception:
                out[k] = r["value_json"]
        return out or None
    except Exception:
        return None
    finally:
        con.close()


def save_settings_db(data: dict[str, Any], key: str = "studio_settings", *, db_path: Path = DB_PATH) -> None:
    init_db(db_path)
    now = _now_iso()
    con = _connect(db_path)
    try:
        con.execute("DELETE FROM app_settings WHERE key = ?", (key,))
        for k, v in data.items():
            payload = json.dumps(v, ensure_ascii=False)
            con.execute(
                """
                INSERT INTO app_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (str(k), payload, now),
            )
        con.commit()
    finally:
        con.close()


def add_app_log(
    *,
    level: str = "INFO",
    module: str = "app",
    action: str = "",
    message: str,
    recipient: str = "",
    business: str = "",
    status: str = "",
    details: dict[str, Any] | None = None,
    db_path: Path = DB_PATH,
) -> None:
    init_db(db_path)
    now = _now_iso()
    con = _connect(db_path)
    try:
        con.execute(
            """
            INSERT INTO app_logs (
                timestamp, level, module, action, recipient, business, status, message, details_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now,
                str(level or "INFO").upper()[:16],
                str(module or "app")[:48],
                str(action or "")[:64],
                str(recipient or "")[:160],
                str(business or "")[:160],
                str(status or "")[:32],
                str(message or "")[:1000],
                json.dumps(details or {}, ensure_ascii=False)[:4000],
            ),
        )
        con.commit()
    finally:
        con.close()


def list_app_logs_paged(
    *,
    module: str = "",
    level: str = "",
    page: int = 1,
    page_size: int = 25,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    init_db(db_path)
    pg = max(1, int(page or 1))
    sz = max(1, min(200, int(page_size or 25)))
    offset = (pg - 1) * sz
    clauses: list[str] = []
    params: list[Any] = []
    if module:
        clauses.append("module = ?")
        params.append(module)
    if level:
        clauses.append("UPPER(level) = ?")
        params.append(level.upper())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    con = _connect(db_path)
    try:
        total = int(con.execute(f"SELECT COUNT(*) FROM app_logs {where}", tuple(params)).fetchone()[0])
        rows = con.execute(
            f"SELECT * FROM app_logs {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            (*params, sz, offset),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["details"] = json.loads(d.pop("details_json", "{}") or "{}")
            except Exception:
                d["details"] = {}
            out.append(d)
        return {"logs": out, "total": total, "page": pg, "page_size": sz}
    finally:
        con.close()


def list_app_logs(
    *,
    module: str = "",
    level: str = "",
    limit: int = 200,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    lim = max(1, min(500, int(limit or 200)))
    clauses: list[str] = []
    params: list[Any] = []
    if module:
        clauses.append("module = ?")
        params.append(module)
    if level:
        clauses.append("UPPER(level) = ?")
        params.append(level.upper())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(lim)
    con = _connect(db_path)
    try:
        rows = con.execute(
            f"SELECT * FROM app_logs {where} ORDER BY id DESC LIMIT ?",
            tuple(params),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["details"] = json.loads(d.pop("details_json", "{}") or "{}")
            except Exception:
                d["details"] = {}
            out.append(d)
        return out
    finally:
        con.close()


# ── Users (Auth) ──────────────────────────────────────────────────────────────


def upsert_user(
    *,
    email: str,
    password_hash: str,
    name: str = "",
    role: str = "admin",
    is_active: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    clean_email = (email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        raise ValueError("Valid email is required")
    init_db(db_path)
    now = _now_iso()
    con = _connect(db_path)
    try:
        con.execute(
            """
            INSERT INTO users (email, name, password_hash, role, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(email) DO UPDATE SET
                name = COALESCE(NULLIF(excluded.name, ''), users.name),
                password_hash = excluded.password_hash,
                role = excluded.role,
                is_active = excluded.is_active
            """,
            (clean_email, (name or "").strip(), password_hash, role, 1 if is_active else 0, now),
        )
        con.commit()
        row = con.execute(
            "SELECT id, email, name, role, is_active, created_at FROM users WHERE email = ?",
            (clean_email,),
        ).fetchone()
        return dict(row) if row else {}
    finally:
        con.close()


def get_user_by_email(email: str, *, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return None
    init_db(db_path)
    con = _connect(db_path)
    try:
        row = con.execute("SELECT * FROM users WHERE email = ?", (clean_email,)).fetchone()
        return dict(row) if row else None
    finally:
        con.close()


def count_users(*, db_path: Path = DB_PATH) -> int:
    init_db(db_path)
    con = _connect(db_path)
    try:
        return int(con.execute("SELECT COUNT(*) FROM users").fetchone()[0])
    finally:
        con.close()
