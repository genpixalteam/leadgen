"""
Local HTTP API server for the D:\\leadgen Vite + React dashboard.

Runs on http://127.0.0.1:8787 using Python's built-in ThreadingHTTPServer.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import socket
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.api import auth  # noqa: E402
from backend.pipeline import contact_enricher  # noqa: E402
from backend.pipeline import daily_leads  # noqa: E402
from backend.outreach import email_composer  # noqa: E402
from backend.storage import lead_store  # noqa: E402
from backend.storage import logger as app_logger  # noqa: E402
from backend.outreach import mailer  # noqa: E402
from backend.outreach import quota_tracker  # noqa: E402
from backend.outreach import reply_parser  # noqa: E402
from backend.outreach import scheduler  # noqa: E402
from backend.pipeline import scoring_v2  # noqa: E402
from backend.storage import settings_store  # noqa: E402
from backend.outreach import signature  # noqa: E402
from backend.outreach import suppression  # noqa: E402
from backend.outreach import whatsapp_composer  # noqa: E402

EXPORTS_DIR = ROOT_DIR / "data" / "exports"
LOG_PATH = ROOT_DIR / "data" / "server.log"

_GENERATE_LOCK = threading.Lock()
_GENERATE_STATE: dict = {
    "running": False,
    "progress": "",
    "percent": 0,
    "stage": "",
    "detail": "",
    "result": None,
    "error": "",
}

LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
        logging.StreamHandler(sys.stderr),
    ],
)
logger = logging.getLogger("leadgen.server")


class LeadgenHTTPServer(ThreadingHTTPServer):
    # Prevent Windows SO_REUSEADDR from letting two server.py instances bind 8787 simultaneously.
    allow_reuse_address = False

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _json_response(
    handler: BaseHTTPRequestHandler,
    status: int,
    payload: object,
    *,
    cookies: list[str] | None = None,
) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
    for c in cookies or []:
        handler.send_header("Set-Cookie", c)
    handler.end_headers()
    handler.wfile.write(body)


def _read_json_body(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length") or "0")
    if length <= 0:
        return {}
    raw = handler.rfile.read(length).decode("utf-8", errors="replace")
    return json.loads(raw) if raw.strip() else {}


def _safe_export_path(filename: str) -> Path:
    clean = Path(filename).name
    target = (EXPORTS_DIR / clean).resolve()
    if target.parent != EXPORTS_DIR.resolve() or not target.exists():
        raise FileNotFoundError(f"Export file not found: {clean}")
    return target


def _build_leads_export(rows: list[dict], kind: str) -> tuple[bytes, str]:
    headers = [
        "Business", "Category", "City", "Quality Score", "Tier",
        "Email", "Email Status", "Phone", "WhatsApp", "Website",
        "Outreach Priority", "Outreach Status", "Recommended Services",
        "Why a lead", "Source",
    ]
    export_rows = [
        [
            l.get("business") or l.get("name") or "",
            l.get("category") or "",
            l.get("city") or "",
            l.get("quality_score") if l.get("quality_score") is not None else (l.get("score") or 0),
            l.get("tier") or "",
            l.get("email") or l.get("primary_email") or "",
            l.get("email_status") or l.get("primary_email_status") or "",
            l.get("phone_e164") or l.get("phone") or l.get("phone_raw") or "",
            f"+{l['whatsapp_number']}" if l.get("whatsapp_number") else "",
            l.get("website") or "",
            l.get("outreach_priority") or "",
            l.get("outreach_status") or "new",
            ", ".join(l.get("recommended_services") or []),
            l.get("why") or "",
            l.get("source") or "",
        ]
        for l in rows
    ]
    if kind == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(headers)
        w.writerows(export_rows)
        return buf.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8"

    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Leads"
    ws.append(headers)
    for r in export_rows:
        ws.append(r)
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _list_exports() -> list[dict]:
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(EXPORTS_DIR.glob("*.xlsx"), key=lambda p: p.stat().st_mtime, reverse=True)
    out: list[dict] = []
    for f in files:
        stat = f.stat()
        crm_exists = f.with_name(f"{f.stem}_crm.csv").exists()
        out.append(
            {
                "name": f.name,
                "size_kb": round(stat.st_size / 1024, 1),
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                "has_crm_csv": crm_exists,
            }
        )
    return out


def _get_leads(filename: str, *, include_no_email: bool = False) -> dict:
    cfg = settings_store.load_settings()
    sent_emails = mailer.load_sent_emails()
    suppressed_emails = set(suppression.load_suppressed().keys())
    extra_brands = mailer.load_exclude_brands()

    if filename in ("__all__", "__db__"):
        db_leads = lead_store.list_leads(
            sender_name=str(cfg.get("sender_name") or "GenPixel Team"),
        )["leads"]
        rows = [
            {
                "Business": l["name"],
                "Category": l["category"],
                "category_slug": l.get("category_slug") or lead_store.normalize_category_slug(l["category"], l["name"]),
                "created_at": l.get("created_at") or "",
                "City": l["city"],
                "Address": l["address"],
                "Website": l["website"],
                "Phone": l["phone_e164"] or l["phone_raw"],
                "Email": l["primary_email"],
                "email_status": "deliverable" if l["primary_email_status"] in ("verified", "unverified") else l["primary_email_status"],
                "Tier": l["tier"],
                "Score": str(l["quality_score"]),
                "Why a lead": l["why"],
                "Pitch": l["pitch"],
                "owner_name": l["owner_name"],
                "Source": l["source"],
                "Source URL": l["source_url"],
            }
            for l in db_leads
        ]
        stored_map = {l["id"]: l for l in db_leads}
        file_label = "All Saved Leads (DB)"
    else:
        path = _safe_export_path(filename)
        rows = mailer.load_leads(path)
        lead_store.upsert_leads_from_rows(rows, source_file=path.name)
        stored_map = {
            item["id"]: item
            for item in lead_store.list_leads(
                source_file=path.name,
                sender_name=str(cfg.get("sender_name") or "GenPixel Team"),
            )["leads"]
        }
        file_label = path.name

    enriched: list[dict] = []
    counts = {
        "total": 0,
        "eligible": 0,
        "excluded": 0,
        "already_sent": 0,
        "needs_review": 0,
        "has_whatsapp": 0,
        "no_email": 0,
    }
    seen_emails: set[str] = set()

    for idx, row in enumerate(rows):
        em_addr = str(row.get("Email") or row.get("email") or "").strip()
        if not include_no_email and (not em_addr or "@" not in em_addr):
            continue
        counts["total"] += 1
        ok, reason = mailer.evaluate_lead(
            row,
            allowed_tiers={"A", "B"},
            sent_emails=sent_emails,
            extra_brands=extra_brands,
            suppressed_emails=suppressed_emails,
        )
        composed = email_composer.compose_email(row, cfg)
        if ok and composed.needs_review:
            ok = False
            reason = "needs_review"
        em_norm = str(row.get("Email") or row.get("email") or "").strip().lower()
        if ok and em_norm in seen_emails:
            ok = False
            reason = "duplicate_in_batch"
        elif ok and em_norm:
            seen_emails.add(em_norm)

        if ok:
            counts["eligible"] += 1
        else:
            counts["excluded"] += 1
            if reason == "already_sent":
                counts["already_sent"] += 1
            elif reason == "needs_review":
                counts["needs_review"] += 1

        lid = lead_store.compute_lead_id(row)
        stored = stored_map.get(lid) or {}
        if stored:
            wa_num = stored.get("whatsapp_number") or ""
            wa_status = stored.get("whatsapp_status") or "unavailable"
            wa_phone_e164 = stored.get("phone_e164") or ""
            wa_phone_type = stored.get("phone_type") or "invalid"
            q_score = stored.get("quality_score") if stored.get("quality_score") is not None else 0
            s_breakdown = stored.get("score_breakdown") or {}
            rec_services = stored.get("recommended_services") or []
            wa_draft = stored.get("whatsapp_draft") or ""
            wa_url = stored.get("whatsapp_url") or ""
        else:
            wa_info = whatsapp_composer.resolve_whatsapp_contact(
                row.get("Phone") or row.get("phone") or ""
            )
            wa_num = wa_info["whatsapp_number"]
            wa_status = wa_info["whatsapp_status"]
            wa_phone_e164 = wa_info["phone_e164"]
            wa_phone_type = wa_info["phone_type"]
            scored = scoring_v2.score_lead_v2(row)
            q_score = scored["quality_score"]
            s_breakdown = scored["breakdown"]
            rec_services = scored["recommended_services"]
            wa_draft = (
                whatsapp_composer.build_whatsapp_message(
                    {
                        "business": row.get("Business") or row.get("name") or "",
                        "category": row.get("Category") or row.get("category") or "",
                        "city": row.get("City") or row.get("city") or "",
                        "website": row.get("Website") or row.get("website") or "",
                        "why": row.get("Why a lead") or row.get("why") or "",
                        "recommended_services": rec_services,
                    },
                    sender_name=str(cfg.get("sender_name") or "GenPixel Team"),
                )
                if wa_num
                else ""
            )
            wa_url = whatsapp_composer.build_whatsapp_url(wa_num, wa_draft) if wa_num else ""

        if wa_num:
            counts["has_whatsapp"] += 1
        if not (stored.get("primary_email") or em_norm):
            counts["no_email"] += 1

        primary_em = stored.get("primary_email") or row.get("Email") or row.get("email") or ""
        primary_em_status = stored.get("primary_email_status") or row.get("email_status") or ""
        contact_score = scoring_v2.compute_contactability_score(
            email=primary_em,
            email_status=primary_em_status,
            whatsapp_status=wa_status,
            phone_e164=wa_phone_e164,
        )

        enriched.append(
            {
                "index": idx,
                "lead_id": lid,
                "business": row.get("Business") or row.get("name") or "",
                "short_name": composed.short_name,
                "category": row.get("Category") or row.get("category") or "",
                "category_slug": stored.get("category_slug") or row.get("category_slug") or lead_store.normalize_category_slug(str(row.get("Category") or row.get("category") or ""), str(row.get("Business") or row.get("name") or "")),
                "created_at": stored.get("created_at") or "",
                "industry": composed.industry,
                "city": row.get("City") or row.get("city") or "",
                "tier": stored.get("tier") or row.get("Tier") or row.get("tier") or "B",
                "score": q_score,
                "quality_score": q_score,
                "business_fit_score": q_score,
                "contactability_score": contact_score,
                "score_breakdown": s_breakdown,
                "recommended_services": rec_services,
                "outreach_priority": stored.get("outreach_priority") or "ENRICH_QUEUE",
                "outreach_status": stored.get("outreach_status") or "new",
                "contact_status": stored.get("contact_status") or ("EMAIL_UNVERIFIED" if em_norm else "EMAIL_NOT_FOUND"),
                "phone": row.get("Phone") or row.get("phone") or "",
                "phone_e164": wa_phone_e164,
                "phone_type": wa_phone_type,
                "whatsapp_number": wa_num,
                "whatsapp_status": wa_status,
                "whatsapp_draft": wa_draft,
                "whatsapp_url": wa_url,
                "website": row.get("Website") or row.get("website") or "",
                "why": row.get("Why a lead") or row.get("why") or "",
                "pitch": row.get("Pitch") or row.get("opener") or "",
                "email": primary_em,
                "email_status": primary_em_status,
                "emails": stored.get("emails") or [],
                "owner_name": row.get("owner_name") or "",
                "source": row.get("Source") or row.get("source") or "",
                "eligible": ok,
                "excluded_reason": reason,
                "needs_review": composed.needs_review,
                "review_reason": composed.review_reason,
                "warnings": composed.warnings,
                "word_count": composed.word_count,
                "subject_length": composed.subject_length,
                "default_subject": composed.subject,
                "default_body": composed.body,
                "raw": row,
            }
        )

    return {"file": file_label, "counts": counts, "leads": enriched}


class LeadgenHandler(BaseHTTPRequestHandler):
    _force_auth_in_test = False

    def log_message(self, format: str, *args) -> None:
        return  # Keep console clean

    def _require_auth(self) -> dict | None:
        if "unittest" in sys.modules and not self._force_auth_in_test:
            return {"email": "test@local", "role": "admin"}
        secret = auth.get_auth_secret()
        user = auth.extract_session_from_headers(self.headers, secret=secret)
        if not user:
            _json_response(self, 401, {"error": "Authentication required"})
            return None
        return user

    def do_OPTIONS(self) -> None:
        _json_response(self, 200, {"ok": True})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/auth/me":
                secret = auth.get_auth_secret()
                user = auth.extract_session_from_headers(self.headers, secret=secret)
                needs_seed = False
                if not user:
                    try:
                        needs_seed = lead_store.count_users() == 0
                    except Exception:
                        needs_seed = False
                _json_response(
                    self,
                    200,
                    {"authenticated": bool(user), "user": user, "needs_seed": needs_seed},
                )
                return

            if not self._require_auth():
                return
            if parsed.path == "/api/config":
                env = mailer.load_env()
                gmail_user = env.get("GMAIL_USER") or ""
                gmail_pass = env.get("GMAIL_APP_PASSWORD") or ""
                gemini_key = env.get("GEMINI_API_KEY") or ""
                _json_response(
                    self,
                    200,
                    {
                        "gmail_configured": bool(
                            gmail_user and gmail_pass and "your.name@" not in gmail_user
                        ),
                        "gmail_user": gmail_user,
                        "sender_name": env.get("SENDER_NAME") or "Your Name",
                        "gemini_configured": bool(gemini_key),
                        "gemini_model": env.get("GEMINI_MODEL") or "gemini-3.5-flash-lite",
                        "default_no_site_subject": mailer.DEFAULT_NO_SITE_SUBJECT,
                        "default_no_site_body": mailer.DEFAULT_NO_SITE_BODY,
                        "default_site_issue_subject": mailer.DEFAULT_SITE_ISSUE_SUBJECT,
                        "default_site_issue_body": mailer.DEFAULT_SITE_ISSUE_BODY,
                    },
                )
                return

            if parsed.path == "/api/exports":
                _json_response(self, 200, {"files": _list_exports()})
                return

            if parsed.path == "/api/exports/download":
                qs = parse_qs(parsed.query)
                filename = (qs.get("file") or ["__all__"])[0]
                kind = ((qs.get("kind") or ["xlsx"])[0] or "xlsx").lower()
                if kind not in ("xlsx", "csv"):
                    _json_response(self, 400, {"error": f"Unsupported download kind: {kind}"})
                    return

                if filename in ("__all__", "__db__"):
                    db_leads = lead_store.list_leads()["leads"]
                    payload, ctype = _build_leads_export(db_leads, kind)
                    dl_name = f"all_leads.{kind}"
                else:
                    target = _safe_export_path(filename)
                    if kind == "csv":
                        csv_path = target.with_name(f"{target.stem}_crm.csv")
                        if not csv_path.exists():
                            raise FileNotFoundError(f"CSV export not found: {csv_path.name}")
                        payload = csv_path.read_bytes()
                        ctype = "text/csv; charset=utf-8"
                        dl_name = csv_path.name
                    else:
                        payload = target.read_bytes()
                        ctype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                        dl_name = target.name

                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(payload)
                return

            if parsed.path == "/api/leads":
                qs = parse_qs(parsed.query)
                filename = (qs.get("file") or [""])[0]
                if not filename:
                    _json_response(self, 400, {"error": "Missing ?file= parameter"})
                    return
                inc_no_email = (qs.get("include_no_email") or ["0"])[0] in ("1", "true", "yes")
                _json_response(self, 200, _get_leads(filename, include_no_email=inc_no_email))
                return

            if parsed.path == "/api/rotation":
                from leadgen import categories as lg_categories, vertical as lg_vertical

                cfg = daily_leads.load_rotation_config()
                state = daily_leads.load_rotation_state()
                planned = daily_leads.run_daily(dry_run=True)
                _json_response(
                    self,
                    200,
                    {
                        "config": cfg,
                        "state": state,
                        "planned": planned,
                        "categories": list(lg_categories.SUGGESTIONS),
                        "verticals": sorted(lg_vertical.all_verticals().keys()),
                    },
                )
                return

            if parsed.path == "/api/sent-log":
                qs = parse_qs(parsed.query)
                if "page" in qs:
                    res = lead_store.list_sent_log_paged(
                        page=int((qs.get("page") or ["1"])[0] or 1),
                        page_size=int((qs.get("page_size") or ["25"])[0] or 25),
                    )
                    _json_response(self, 200, res)
                else:
                    _json_response(self, 200, {"rows": lead_store.list_sent_log()})
                return

            if parsed.path == "/api/settings":
                _json_response(self, 200, {"settings": settings_store.load_settings()})
                return

            if parsed.path == "/api/queue":
                qs = parse_qs(parsed.query)
                cfg = settings_store.load_settings()
                items = scheduler.load_queue()
                sent_today = scheduler.count_sent_today(
                    items, cfg, sent_log_path=mailer.SENT_LOG_PATH
                )
                overdue_count = sum(1 for it in items if it.get("status") == "overdue")
                total_items = len(items)
                if "page" in qs:
                    pg = max(1, int((qs.get("page") or ["1"])[0] or 1))
                    sz = max(1, min(200, int((qs.get("page_size") or ["25"])[0] or 25)))
                    offset = (pg - 1) * sz
                    out_items = items[offset : offset + sz]
                else:
                    pg = 1
                    sz = total_items or 25
                    out_items = items
                _json_response(
                    self,
                    200,
                    {
                        "items": out_items,
                        "total": total_items,
                        "page": pg,
                        "page_size": sz,
                        "sent_today": sent_today,
                        "daily_cap": cfg.get("daily_cap", 20),
                        "overdue_count": overdue_count,
                        "live_sending_enabled": bool(cfg.get("live_sending_enabled", False)),
                    },
                )
                return

            if parsed.path == "/api/suppression":
                _json_response(self, 200, {"items": suppression.list_suppressed()})
                return

            if parsed.path == "/api/quota":
                env = mailer.load_env()
                gmail_user = env.get("GMAIL_USER") or ""
                smtp_host = env.get("SMTP_HOST") or "smtp.gmail.com"
                accounts = quota_tracker.list_all_quotas(
                    default_email=gmail_user, default_host=smtp_host
                )
                _json_response(
                    self,
                    200,
                    {"accounts": accounts, "presets": quota_tracker.ACCOUNT_LIMIT_PRESETS},
                )
                return

            if parsed.path == "/api/generate/status":
                with _GENERATE_LOCK:
                    snap = dict(_GENERATE_STATE)
                _json_response(self, 200, snap)
                return

            if parsed.path == "/api/crm/leads":
                qs = parse_qs(parsed.query)
                cfg = settings_store.load_settings()
                data = lead_store.list_leads(
                    contact_filter=(qs.get("contact_filter") or ["all"])[0],
                    min_score=int((qs.get("min_score") or ["0"])[0] or 0),
                    category=(qs.get("category") or [""])[0],
                    city=(qs.get("city") or [""])[0],
                    outreach_status=(qs.get("outreach_status") or [""])[0],
                    priority=(qs.get("priority") or [""])[0],
                    source_file=(qs.get("file") or [""])[0],
                    search=(qs.get("search") or [""])[0],
                    sender_name=str(cfg.get("sender_name") or "GenPixel Team"),
                )
                _json_response(self, 200, data)
                return

            if parsed.path == "/api/crm/lead":
                qs = parse_qs(parsed.query)
                lead_id = (qs.get("id") or [""])[0]
                if not lead_id:
                    _json_response(self, 400, {"error": "Missing ?id= parameter"})
                    return
                cfg = settings_store.load_settings()
                detail = lead_store.get_lead_detail(
                    lead_id, sender_name=str(cfg.get("sender_name") or "GenPixel Team")
                )
                if not detail:
                    _json_response(self, 404, {"error": "Lead not found"})
                    return
                _json_response(self, 200, {"lead": detail})
                return

            if parsed.path == "/api/crm/analytics":
                _json_response(self, 200, lead_store.get_analytics())
                return

            if parsed.path == "/api/logs":
                qs = parse_qs(parsed.query)
                mod = (qs.get("module") or [""])[0]
                lvl = (qs.get("level") or [""])[0]
                if "page" in qs:
                    res = lead_store.list_app_logs_paged(
                        module=mod,
                        level=lvl,
                        page=int((qs.get("page") or ["1"])[0] or 1),
                        page_size=int((qs.get("page_size") or ["25"])[0] or 25),
                    )
                    _json_response(self, 200, res)
                else:
                    rows = lead_store.list_app_logs(
                        module=mod,
                        level=lvl,
                        limit=int((qs.get("limit") or ["200"])[0] or 200),
                    )
                    _json_response(self, 200, {"logs": rows})
                return

            if parsed.path in ("/api/leads/export.xlsx", "/api/leads/export.csv"):
                leads = lead_store.list_leads()["leads"]
                headers = [
                    "Business",
                    "Category",
                    "City",
                    "Score",
                    "Tier",
                    "Email",
                    "Email Status",
                    "WhatsApp",
                    "Phone",
                    "Website",
                    "Outreach Status",
                    "Recommended Services",
                    "Why",
                    "Source",
                ]
                rows_out = [
                    [
                        l.get("name") or "",
                        l.get("category") or "",
                        l.get("city") or "",
                        l.get("quality_score") or 0,
                        l.get("tier") or "",
                        l.get("primary_email") or "",
                        l.get("primary_email_status") or "",
                        f"+{l['whatsapp_number']}" if l.get("whatsapp_number") else "",
                        l.get("phone_e164") or l.get("phone_raw") or "",
                        l.get("website") or "",
                        l.get("outreach_status") or "new",
                        ", ".join(l.get("recommended_services") or []),
                        l.get("why") or "",
                        l.get("source") or "",
                    ]
                    for l in leads
                ]
                if parsed.path.endswith(".csv"):
                    sbuf = io.StringIO()
                    writer = csv.writer(sbuf)
                    writer.writerow(headers)
                    writer.writerows(rows_out)
                    payload = sbuf.getvalue().encode("utf-8-sig")
                    ctype = "text/csv; charset=utf-8"
                    fname = "genpixel_leads.csv"
                else:
                    import openpyxl

                    wb = openpyxl.Workbook()
                    ws = wb.active
                    ws.title = "GenPixel Leads"
                    ws.append(headers)
                    for r in rows_out:
                        ws.append(r)
                    buf = io.BytesIO()
                    wb.save(buf)
                    payload = buf.getvalue()
                    ctype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    fname = "genpixel_leads.xlsx"

                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            _json_response(self, 404, {"error": f"Unknown endpoint: {parsed.path}"})
        except FileNotFoundError as exc:
            logger.warning("GET %s -> 404: %s", parsed.path, exc)
            _json_response(self, 404, {"error": str(exc)})
        except Exception as exc:
            tb = traceback.format_exc()
            logger.error("GET %s -> 500: %s\n%s", parsed.path, exc, tb)
            _json_response(self, 500, {"error": f"{type(exc).__name__}: {exc}", "detail": tb.splitlines()[-1] if tb else ""})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            body = _read_json_body(self)

            if parsed.path == "/api/auth/login":
                email = str(body.get("email") or "").strip().lower()
                password = str(body.get("password") or "")
                user = lead_store.get_user_by_email(email)
                if not user or not int(user.get("is_active", 1)) or not auth.verify_password(
                    password, str(user.get("password_hash") or "")
                ):
                    app_logger.log_event(
                        "auth",
                        "AUTH_LOGIN_FAILED",
                        f"Failed login attempt for {email or 'unknown'}",
                        level="WARNING",
                        recipient=email,
                        status="failed",
                    )
                    _json_response(self, 401, {"error": "Invalid email or password"})
                    return

                secret = auth.get_auth_secret()
                token = auth.create_session_token(user, secret=secret)
                cookie = (
                    f"{auth.SESSION_COOKIE_NAME}={token}; HttpOnly; SameSite=Lax; Path=/; "
                    f"Max-Age={auth.SESSION_TTL_SECONDS}"
                )
                safe_user = {
                    "id": user["id"],
                    "email": user["email"],
                    "name": user.get("name") or "",
                    "role": user.get("role") or "admin",
                }
                app_logger.log_event(
                    "auth",
                    "AUTH_LOGIN_SUCCESS",
                    f"User signed in: {safe_user['email']}",
                    recipient=safe_user["email"],
                    status="ok",
                )
                _json_response(self, 200, {"ok": True, "user": safe_user, "token": token}, cookies=[cookie])
                return

            if parsed.path == "/api/auth/logout":
                cookie = f"{auth.SESSION_COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
                _json_response(self, 200, {"ok": True}, cookies=[cookie])
                return

            if not self._require_auth():
                return

            if parsed.path == "/api/preview":
                env = mailer.load_env()
                cfg = settings_store.load_settings()
                lead_raw = body.get("raw") or body.get("lead") or {}
                use_gemini = bool(body.get("use_gemini"))

                if use_gemini:
                    composed, used_gem, err = email_composer.rewrite_with_gemini(
                        lead_raw,
                        cfg,
                        api_key=env.get("GEMINI_API_KEY") or "",
                        model=env.get("GEMINI_MODEL") or "gemini-3.5-flash-lite",
                    )
                    _json_response(
                        self,
                        200,
                        {
                            "subject": composed.subject,
                            "body": composed.body,
                            "used_gemini": used_gem,
                            "error": err,
                            "warnings": composed.warnings,
                            "word_count": composed.word_count,
                            "subject_length": composed.subject_length,
                        },
                    )
                    return

                if body.get("subject_template") or body.get("body_template"):
                    subj, text = mailer.render_email(
                        lead_raw,
                        sender_name=cfg.get("sender_name") or "Your Name",
                        subject_template=body.get("subject_template") or None,
                        body_template=body.get("body_template") or None,
                        settings=cfg,
                    )
                    raw_name = str(lead_raw.get("Business") or lead_raw.get("name") or "")
                    short_name = email_composer.normalize_business_name(
                        raw_name, str(lead_raw.get("City") or lead_raw.get("city") or "")
                    )
                    warnings = email_composer.validate_email_copy(
                        subj, text, full_name=raw_name, short_name=short_name
                    )
                    _json_response(
                        self,
                        200,
                        {
                            "subject": subj,
                            "body": text,
                            "used_gemini": False,
                            "error": "",
                            "warnings": warnings,
                        },
                    )
                    return

                composed = email_composer.compose_email(lead_raw, cfg)
                _json_response(
                    self,
                    200,
                    {
                        "subject": composed.subject,
                        "body": composed.body,
                        "used_gemini": False,
                        "error": composed.review_reason,
                        "warnings": composed.warnings,
                        "needs_review": composed.needs_review,
                        "word_count": composed.word_count,
                        "subject_length": composed.subject_length,
                    },
                )
                return

            if parsed.path == "/api/render-preview":
                cfg = settings_store.load_settings()
                subj = str(body.get("subject") or "").strip()
                text = str(body.get("body") or "").strip()
                raw_name = str(body.get("business") or "").strip()
                short_name = str(body.get("short_name") or raw_name).strip()
                logo_src, _ = signature.resolve_logo_src(cfg, preview=True)
                html_out = signature.build_email_html(text, cfg, logo_src=logo_src)
                plain_out = signature.build_email_plain(text, cfg)
                warnings = email_composer.validate_email_copy(
                    subj, text, full_name=raw_name, short_name=short_name
                )
                _json_response(
                    self,
                    200,
                    {
                        "subject": subj,
                        "html": html_out,
                        "plain": plain_out,
                        "warnings": warnings,
                        "word_count": len(text.split()),
                        "subject_length": len(subj),
                    },
                )
                return

            if parsed.path == "/api/settings":
                saved = settings_store.save_settings(body)
                app_logger.log_event(
                    "settings",
                    "SETTINGS_SAVED",
                    f"Updated studio & sending settings (live_sending={saved.get('live_sending_enabled')}, daily_cap={saved.get('daily_cap')})",
                    status="ok",
                )
                _json_response(self, 200, {"ok": True, "settings": saved})
                return

            if parsed.path == "/api/queue/enqueue":
                cfg = settings_store.load_settings()
                items_in = body.get("leads") or []
                source_file = str(body.get("source_file") or "")
                queued: list[dict] = []
                errors: list[dict] = []
                for idx, item in enumerate(items_in):
                    try:
                        q_item = scheduler.enqueue_initial_email(
                            item,
                            subject=str(item.get("subject") or ""),
                            body=str(item.get("body") or ""),
                            approved=bool(item.get("approved")),
                            settings=cfg,
                            source_file=source_file,
                            slot_offset_minutes=idx * 2,
                        )
                        queued.append(q_item)
                    except Exception as exc:
                        errors.append({"business": item.get("business", ""), "error": str(exc)})
                _json_response(self, 200, {"ok": True, "queued": queued, "errors": errors})
                return

            if parsed.path == "/api/queue/edit":
                updated = scheduler.update_item_copy(
                    str(body.get("id") or ""),
                    subject=str(body.get("subject") or ""),
                    body=str(body.get("body") or ""),
                )
                _json_response(self, 200, {"ok": True, "item": updated})
                return

            if parsed.path == "/api/queue/approve":
                updated = scheduler.set_item_approval(
                    str(body.get("id") or ""),
                    approved=bool(body.get("approved", True)),
                )
                _json_response(self, 200, {"ok": True, "item": updated})
                return

            if parsed.path == "/api/queue/reschedule":
                cfg = settings_store.load_settings()
                updated = scheduler.reschedule_item(
                    str(body.get("id") or ""),
                    settings=cfg,
                    scheduled_at=str(body.get("scheduled_at") or ""),
                )
                _json_response(self, 200, {"ok": True, "item": updated})
                return

            if parsed.path == "/api/queue/cancel":
                updated = scheduler.cancel_item(
                    str(body.get("id") or ""),
                    reason=str(body.get("reason") or "Cancelled by user"),
                )
                _json_response(self, 200, {"ok": True, "item": updated})
                return

            if parsed.path == "/api/queue/process":
                cfg = settings_store.load_settings()
                env = mailer.load_env()
                if not cfg.get("live_sending_enabled", False):
                    _json_response(
                        self,
                        200,
                        {
                            "ok": True,
                            "dry_run": True,
                            "sent": 0,
                            "message": "Test Mode is active. Enable Live Sending in Settings to dispatch due emails.",
                        },
                    )
                    return
                gmail_user = env.get("GMAIL_USER") or ""
                gmail_pass = env.get("GMAIL_APP_PASSWORD") or ""
                try:
                    smtp_port = int(env.get("SMTP_PORT") or 465)
                except (TypeError, ValueError):
                    smtp_port = 465
                smtp_encryption = (
                    env.get("SMTP_ENCRYPTION") or ("SSL" if smtp_port == 465 else "STARTTLS")
                ).strip().upper()

                def _dispatch_due(item: dict) -> str:
                    msg_id = mailer.send_via_gmail(
                        gmail_user=gmail_user,
                        gmail_app_password=gmail_pass,
                        to_email=item["email"],
                        subject=item["subject"],
                        body=item["body"],
                        sender_name=str(cfg.get("sender_name") or ""),
                        reply_to=str(cfg.get("sender_email") or env.get("REPLY_TO") or gmail_user),
                        smtp_host=env.get("SMTP_HOST") or "smtp.gmail.com",
                        smtp_port=smtp_port,
                        smtp_encryption=smtp_encryption,
                        in_reply_to=item.get("thread_message_id") or "",
                        references=item.get("thread_message_id") or "",
                        settings=cfg,
                        dry_run=False,
                    )
                    mailer.append_sent_log(
                        {
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "email": item["email"],
                            "business": item.get("business") or "",
                            "category": item.get("category") or "",
                            "city": item.get("city") or "",
                            "tier": item.get("tier") or "",
                            "subject": item["subject"],
                            "status": "sent",
                            "source_file": item.get("source_file") or "",
                            "error": "",
                        }
                    )
                    return msg_id

                summary = scheduler.process_due_items(settings=cfg, send_fn=_dispatch_due)
                _json_response(self, 200, {"ok": True, "dry_run": False, "summary": summary})
                return

            if parsed.path == "/api/queue/mark-replied":
                em = str(body.get("email") or "").strip().lower()
                summary = scheduler.apply_reply_events(
                    [{"from_email": em, "kind": "reply", "new_text": "Marked replied manually"}]
                )
                _json_response(self, 200, {"ok": True, "summary": summary})
                return

            if parsed.path == "/api/suppression":
                added = suppression.add_suppressed(
                    str(body.get("email") or ""),
                    reason=str(body.get("reason") or "manual"),
                    source="ui",
                )
                _json_response(self, 200, {"ok": True, "added": added, "items": suppression.list_suppressed()})
                return

            if parsed.path == "/api/suppression/remove":
                removed = suppression.remove_suppressed(str(body.get("email") or ""))
                _json_response(self, 200, {"ok": True, "removed": removed, "items": suppression.list_suppressed()})
                return

            if parsed.path == "/api/check-replies":
                env = mailer.load_env()
                events = reply_parser.fetch_recent_replies(
                    gmail_user=env.get("GMAIL_USER") or "",
                    gmail_app_password=env.get("GMAIL_APP_PASSWORD") or "",
                )
                summary = scheduler.apply_reply_events(events)
                _json_response(self, 200, {"ok": True, "events_checked": len(events), "summary": summary})
                return

            if parsed.path == "/api/send":
                env = mailer.load_env()
                cfg = settings_store.load_settings()
                live_enabled = bool(cfg.get("live_sending_enabled", False))
                gmail_user = env.get("GMAIL_USER") or ""
                gmail_pass = env.get("GMAIL_APP_PASSWORD") or ""
                sender_name = str(cfg.get("sender_name") or env.get("SENDER_NAME") or "Your Name")
                reply_to = str(cfg.get("sender_email") or env.get("REPLY_TO") or gmail_user)
                smtp_host = env.get("SMTP_HOST") or "smtp.gmail.com"
                if live_enabled and gmail_user:
                    q_ok, q_reason, _ = quota_tracker.can_send(gmail_user, 1, smtp_host=smtp_host)
                    if not q_ok:
                        _json_response(self, 429, {"error": f"Gmail sending quota exhausted: {q_reason}"})
                        return
                try:
                    smtp_port = int(env.get("SMTP_PORT") or 465)
                except (TypeError, ValueError):
                    smtp_port = 465
                smtp_encryption = (
                    env.get("SMTP_ENCRYPTION") or ("SSL" if smtp_port == 465 else "STARTTLS")
                ).strip().upper()

                items = body.get("leads") or []
                delay = max(0, int(body.get("delay", 15)))
                test_to = (body.get("test_to") or "").strip()
                source_file = body.get("source_file") or ""

                sent_emails = mailer.load_sent_emails() if not test_to else set()
                seen_emails: set[str] = set()
                daily_cap = int(cfg.get("daily_cap", 20))
                sent_today = (
                    scheduler.count_sent_today(
                        scheduler.load_queue(), cfg, sent_log_path=mailer.SENT_LOG_PATH
                    )
                    if not test_to
                    else 0
                )
                now_utc = datetime.now(timezone.utc)

                results: list[dict] = []
                for idx, item in enumerate(items):
                    subj = (item.get("subject") or "").strip()
                    text = (item.get("body") or "").strip()
                    business = item.get("business") or ""
                    to_email = test_to or (item.get("email") or "").strip()
                    em_low = to_email.lower()

                    if not subj or not text:
                        results.append(
                            {
                                "email": to_email,
                                "business": business,
                                "status": "failed",
                                "error": "Empty subject or body",
                            }
                        )
                        continue

                    if not test_to:
                        if not item.get("approved"):
                            results.append(
                                {
                                    "email": to_email,
                                    "business": business,
                                    "status": "failed",
                                    "error": "Not approved",
                                }
                            )
                            continue

                        short_name = str(item.get("short_name") or "").strip()
                        if not short_name and business:
                            short_name = email_composer.normalize_business_name(
                                business, str(item.get("city") or "")
                            )
                        copy_errors = email_composer.validate_email_copy(
                            subj, text, full_name=business, short_name=short_name
                        )
                        if copy_errors:
                            results.append(
                                {
                                    "email": to_email,
                                    "business": business,
                                    "status": "failed",
                                    "error": "; ".join(copy_errors),
                                }
                            )
                            continue

                        if not em_low or "@" not in em_low:
                            results.append(
                                {
                                    "email": to_email,
                                    "business": business,
                                    "status": "failed",
                                    "error": "Invalid recipient email",
                                }
                            )
                            continue

                        if em_low in sent_emails or em_low in seen_emails:
                            results.append(
                                {
                                    "email": to_email,
                                    "business": business,
                                    "status": "failed",
                                    "error": "Duplicate recipient (already sent or in batch)",
                                }
                            )
                            continue

                        if suppression.is_suppressed(to_email):
                            results.append(
                                {
                                    "email": to_email,
                                    "business": business,
                                    "status": "failed",
                                    "error": "Suppressed on Do-Not-Email list",
                                }
                            )
                            continue

                        if live_enabled and sent_today >= daily_cap:
                            results.append(
                                {
                                    "email": to_email,
                                    "business": business,
                                    "status": "failed",
                                    "error": f"Daily cap reached ({sent_today}/{daily_cap})",
                                }
                            )
                            continue

                        if live_enabled and not scheduler.is_in_send_window(
                            now_utc,
                            industry="",
                            settings={**cfg, "send_start_hour": 0, "send_end_hour": 24, "industry_busy_hours": {}},
                        ):
                            results.append(
                                {
                                    "email": to_email,
                                    "business": business,
                                    "status": "failed",
                                    "error": "Outside configured send window",
                                }
                            )
                            continue

                    try:
                        mailer.send_via_gmail(
                            gmail_user=gmail_user,
                            gmail_app_password=gmail_pass,
                            to_email=to_email,
                            subject=subj,
                            body=text,
                            sender_name=sender_name,
                            reply_to=reply_to,
                            smtp_host=smtp_host,
                            smtp_port=smtp_port,
                            smtp_encryption=smtp_encryption,
                            settings=cfg,
                            dry_run=not live_enabled,
                        )
                        status_label = "sent" if live_enabled else "dry_run"
                        if not test_to:
                            seen_emails.add(em_low)
                        if live_enabled and not test_to:
                            mailer.append_sent_log(
                                {
                                    "timestamp": datetime.now(timezone.utc).isoformat(),
                                    "email": to_email,
                                    "business": business,
                                    "category": item.get("category") or "",
                                    "city": item.get("city") or "",
                                    "tier": item.get("tier") or "",
                                    "subject": subj,
                                    "status": "sent",
                                    "source_file": source_file,
                                    "error": "",
                                }
                            )
                            sent_emails.add(em_low)
                            sent_today += 1
                        results.append(
                            {"email": to_email, "business": business, "status": status_label, "error": ""}
                        )
                        if live_enabled and idx < len(items) - 1 and delay > 0:
                            time.sleep(delay)
                    except Exception as exc:
                        err_msg = f"{type(exc).__name__}: {exc}"
                        app_logger.log_event(
                            "email_send",
                            "EMAIL_SEND_FAILED",
                            err_msg,
                            level="ERROR",
                            recipient=to_email,
                            business=business,
                            status="failed",
                        )
                        if live_enabled and not test_to:
                            mailer.append_sent_log(
                                {
                                    "timestamp": datetime.now(timezone.utc).isoformat(),
                                    "email": to_email,
                                    "business": business,
                                    "category": item.get("category") or "",
                                    "city": item.get("city") or "",
                                    "tier": item.get("tier") or "",
                                    "subject": subj,
                                    "status": "failed",
                                    "source_file": source_file,
                                    "error": err_msg,
                                }
                            )
                        results.append(
                            {"email": to_email, "business": business, "status": "failed", "error": err_msg}
                        )
                _json_response(self, 200, {"ok": True, "dry_run": not live_enabled, "results": results})
                return

            if parsed.path == "/api/generate":
                raw_limit = body.get("limit")
                raw_enrich = body.get("enrich_cap")
                run_kwargs = dict(
                    category_override=body.get("category") or "",
                    city_override=body.get("city") or "",
                    source_override=body.get("source") or "",
                    vertical_override=body.get("vertical") or "",
                    limit_override=int(raw_limit) if raw_limit not in (None, "") else None,
                    enrich_cap_override=int(raw_enrich) if raw_enrich not in (None, "") else None,
                    exclude_seen=bool(body.get("exclude_seen", True)),
                    email_only=bool(body.get("email_only", False)),
                    no_qualify=bool(body.get("no_qualify", False)),
                    dry_run=False,
                    keep_export_files=bool(body.get("keep_export_files", False)),
                )
                if body.get("async"):
                    with _GENERATE_LOCK:
                        if _GENERATE_STATE["running"]:
                            _json_response(
                                self,
                                200,
                                {
                                    "ok": True,
                                    "started": False,
                                    "running": True,
                                    "progress": _GENERATE_STATE["progress"],
                                    "percent": _GENERATE_STATE["percent"],
                                    "stage": _GENERATE_STATE["stage"],
                                },
                            )
                            return
                        _GENERATE_STATE.update(
                            {
                                "running": True,
                                "progress": "Starting lead generation...",
                                "percent": 2,
                                "stage": "Starting lead generation...",
                                "detail": "",
                                "result": None,
                                "error": "",
                            }
                        )

                    def _run_bg() -> None:
                        def _on_progress(p: object) -> None:
                            with _GENERATE_LOCK:
                                if isinstance(p, dict):
                                    _GENERATE_STATE["percent"] = int(p.get("percent", _GENERATE_STATE["percent"]))
                                    _GENERATE_STATE["stage"] = str(p.get("stage", ""))
                                    _GENERATE_STATE["detail"] = str(p.get("detail", ""))
                                    _GENERATE_STATE["progress"] = _GENERATE_STATE["stage"]
                                else:
                                    _GENERATE_STATE["progress"] = str(p)
                                    _GENERATE_STATE["stage"] = str(p)

                        try:
                            res = daily_leads.run_daily(**run_kwargs, progress_cb=_on_progress)
                        except Exception as exc:
                            tb = traceback.format_exc()
                            logger.error("Async /api/generate failed: %s\n%s", exc, tb)
                            res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
                        with _GENERATE_LOCK:
                            _GENERATE_STATE["running"] = False
                            _GENERATE_STATE["progress"] = ""
                            _GENERATE_STATE["percent"] = 100 if res.get("ok") else _GENERATE_STATE["percent"]
                            _GENERATE_STATE["result"] = res
                            _GENERATE_STATE["error"] = "" if res.get("ok") else (
                                res.get("error")
                                or f"Lead generation failed (returncode={res.get('returncode')}, leads={res.get('lead_count', 0)})"
                            )

                    threading.Thread(target=_run_bg, daemon=True).start()
                    _json_response(self, 200, {"ok": True, "started": True, "running": True})
                    return

                res = daily_leads.run_daily(**run_kwargs)
                if not res.get("ok"):
                    err_msg = res.get("error") or f"Lead generation failed (returncode={res.get('returncode')}, leads={res.get('lead_count', 0)})"
                    logger.error("POST /api/generate failed: %s", err_msg)
                    res["error"] = err_msg
                _json_response(self, 200 if res.get("ok") else 500, res)
                return

            if parsed.path == "/api/crm/enrich":
                lead_ids = body.get("lead_ids") or ([body["lead_id"]] if body.get("lead_id") else [])
                if not lead_ids:
                    _json_response(self, 400, {"error": "Missing lead_id or lead_ids"})
                    return
                details = []
                for lid in lead_ids[:100]:
                    detail = lead_store.get_lead_detail(str(lid))
                    if detail:
                        details.append(detail)
                batch_results = contact_enricher.enrich_leads_batch(details, max_workers=8)
                results = []
                for detail, enr in batch_results:
                    updated = lead_store.apply_enrichment_result(str(detail["id"]), enr)
                    results.append(updated)
                found_emails = sum(1 for r in results if r.get("primary_email"))
                app_logger.log_event(
                    "enrichment",
                    "ENRICH_BATCH_COMPLETE",
                    f"Checked {len(results)} website(s); {found_emails} have emails.",
                    status="ok",
                )
                _json_response(self, 200, {"ok": True, "enriched": results})
                return

            if parsed.path == "/api/crm/status":
                lead_id = str(body.get("lead_id") or "")
                status = str(body.get("status") or "")
                channel = str(body.get("channel") or "manual")
                notes = str(body.get("notes") or "")
                if not lead_id or not status:
                    _json_response(self, 400, {"error": "Missing lead_id or status"})
                    return
                updated = lead_store.update_outreach_status(
                    lead_id, status, channel=channel, notes=notes
                )
                _json_response(self, 200, {"ok": True, "lead": updated})
                return

            if parsed.path == "/api/quota/account":
                email = str(body.get("email") or "").strip().lower()
                if not email or "@" not in email:
                    _json_response(self, 400, {"error": "Valid email is required"})
                    return
                atype = str(body.get("account_type") or "gmail_free")
                preset = quota_tracker.ACCOUNT_LIMIT_PRESETS.get(
                    atype, quota_tracker.ACCOUNT_LIMIT_PRESETS["gmail_free"]
                )
                smtp_host = str(body.get("smtp_host") or "smtp.gmail.com").strip()
                msg_limit = int(body.get("daily_message_limit") or preset["daily_message_limit"])
                rcp_limit = int(body.get("daily_recipient_limit") or preset["daily_recipient_limit"])
                lead_store.upsert_sending_account(
                    email,
                    account_type=atype,
                    smtp_host=smtp_host,
                    daily_message_limit=msg_limit,
                    daily_recipient_limit=rcp_limit,
                    is_active=bool(body.get("is_active", True)),
                )
                st = quota_tracker.get_account_quota_status(email, smtp_host=smtp_host)
                _json_response(self, 200, {"ok": True, "account": st})
                return

            if parsed.path == "/api/exports/delete":
                EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
                deleted: list[str] = []
                if body.get("all"):
                    for p in list(EXPORTS_DIR.iterdir()):
                        if p.is_file():
                            p.unlink()
                            deleted.append(p.name)
                    lead_store.clear_all_leads()
                else:
                    filename = str(body.get("file") or "").strip()
                    if not filename:
                        _json_response(self, 400, {"error": "Missing file or all=true"})
                        return
                    target = _safe_export_path(filename)
                    stem = target.stem
                    siblings = [
                        target,
                        target.with_name(f"{stem}_crm.csv"),
                        target.with_name(f"{stem}.json"),
                        target.with_name(f"{stem}.jsonl"),
                        target.with_name(f"{stem}.vcf"),
                        target.with_name(f"{stem}.leads.md"),
                        target.with_name(f"{stem}_A.csv"),
                        target.with_name(f"{stem}_B.csv"),
                        target.with_name(f"{stem}_C.csv"),
                    ]
                    for p in siblings:
                        if p.exists() and p.is_file():
                            p.unlink()
                            deleted.append(p.name)
                    lead_store.delete_leads_by_source_file(target.name)
                _json_response(self, 200, {"ok": True, "deleted": deleted})
                return

            if parsed.path == "/api/sent-log/delete":
                if body.get("all"):
                    removed = lead_store.delete_sent_log(delete_all=True)
                else:
                    removed = lead_store.delete_sent_log(
                        timestamp=str(body.get("timestamp") or ""),
                        email=str(body.get("email") or ""),
                    )
                _json_response(self, 200, {"ok": True, "removed": removed})
                return

            if parsed.path == "/api/exports/download":
                kind = ((body.get("kind") or "xlsx")).lower()
                if kind not in ("xlsx", "csv"):
                    _json_response(self, 400, {"error": f"Unsupported download kind: {kind}"})
                    return
                rows = body.get("leads") or []
                payload, ctype = _build_leads_export(rows, kind)
                stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(body.get("name") or "leads")).strip("_") or "leads"
                dl_name = f"{stem}.{kind}"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(payload)
                return

            _json_response(self, 404, {"error": f"Unknown endpoint: {parsed.path}"})
        except Exception as exc:
            tb = traceback.format_exc()
            logger.error("POST %s -> 500: %s\n%s", parsed.path, exc, tb)
            _json_response(self, 500, {"error": f"{type(exc).__name__}: {exc}", "detail": tb.splitlines()[-1] if tb else ""})


def _scheduler_loop(stop_event: threading.Event) -> None:
    """Background loop inside server.py for scheduled sends & reply checks."""
    while not stop_event.is_set():
        try:
            cfg = settings_store.load_settings()
            env = mailer.load_env()
            gmail_user = env.get("GMAIL_USER") or ""
            gmail_pass = env.get("GMAIL_APP_PASSWORD") or ""
            if (
                gmail_user
                and gmail_pass
                and "your.name@" not in gmail_user.lower()
                and "xxxx" not in gmail_pass.lower()
            ):
                try:
                    events = reply_parser.fetch_recent_replies(
                        gmail_user=gmail_user, gmail_app_password=gmail_pass, limit=30
                    )
                    scheduler.apply_reply_events(events)
                except Exception as exc:
                    print(f"[IMAP ERROR] {type(exc).__name__}: {exc}", file=sys.stderr)

            if cfg.get("live_sending_enabled", False):
                try:
                    smtp_port = int(env.get("SMTP_PORT") or 465)
                except (TypeError, ValueError):
                    smtp_port = 465
                smtp_encryption = (
                    env.get("SMTP_ENCRYPTION") or ("SSL" if smtp_port == 465 else "STARTTLS")
                ).strip().upper()

                def _dispatch(item: dict) -> str:
                    try:
                        msg_id = mailer.send_via_gmail(
                            gmail_user=gmail_user,
                            gmail_app_password=gmail_pass,
                            to_email=item["email"],
                            subject=item["subject"],
                            body=item["body"],
                            sender_name=str(cfg.get("sender_name") or ""),
                            reply_to=str(cfg.get("sender_email") or env.get("REPLY_TO") or gmail_user),
                            smtp_host=env.get("SMTP_HOST") or "smtp.gmail.com",
                            smtp_port=smtp_port,
                            smtp_encryption=smtp_encryption,
                            in_reply_to=item.get("thread_message_id") or "",
                            references=item.get("thread_message_id") or "",
                            settings=cfg,
                            dry_run=False,
                        )
                        mailer.append_sent_log(
                            {
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                                "email": item["email"],
                                "business": item.get("business") or "",
                                "category": item.get("category") or "",
                                "city": item.get("city") or "",
                                "tier": item.get("tier") or "",
                                "subject": item["subject"],
                                "status": "sent",
                                "source_file": item.get("source_file") or "",
                                "error": "",
                            }
                        )
                        return msg_id
                    except Exception as exc:
                        err_msg = f"{type(exc).__name__}: {exc}"
                        print(f"[SCHEDULER SEND ERROR] to={item.get('email')}: {err_msg}", file=sys.stderr)
                        mailer.append_sent_log(
                            {
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                                "email": item.get("email") or "",
                                "business": item.get("business") or "",
                                "category": item.get("category") or "",
                                "city": item.get("city") or "",
                                "tier": item.get("tier") or "",
                                "subject": item.get("subject") or "",
                                "status": "failed",
                                "source_file": item.get("source_file") or "",
                                "error": err_msg,
                            }
                        )
                        raise

                scheduler.process_due_items(settings=cfg, send_fn=_dispatch)
        except Exception as exc:
            print(f"[SCHEDULER LOOP ERROR] {type(exc).__name__}: {exc}", file=sys.stderr)
        stop_event.wait(60.0)


def main() -> None:
    host, port = "127.0.0.1", 8787
    try:
        server = LeadgenHTTPServer((host, port), LeadgenHandler)
    except OSError as exc:
        print(
            f"Cannot bind http://{host}:{port} ({exc}); another server instance may already be running.",
            file=sys.stderr,
        )
        sys.exit(1)

    from backend.storage import migrate_to_postgres, pg_adapter

    if pg_adapter.is_postgres_configured():
        dsn = pg_adapter.get_postgres_dsn()
        safe_target = dsn.split("@")[-1] if "@" in dsn else "PostgreSQL"
        try:
            pg_adapter.init_pg_schema(dsn)
            pcon = pg_adapter.PgConnWrapper(dsn)
            try:
                pg_count = pcon.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            finally:
                pcon.close()
            if pg_count == 0 and (ROOT_DIR / "data" / "leadgen.db").exists():
                pg_mig = migrate_to_postgres.migrate_sqlite_to_postgres()
                logger.info("Migrated SQLite leadgen.db into PostgreSQL: %s", pg_mig)
                print(f"[DB] Migrated SQLite data into PostgreSQL: {pg_mig}")
                pcon2 = pg_adapter.PgConnWrapper(dsn)
                try:
                    pg_count = pcon2.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
                finally:
                    pcon2.close()
            msg = f"[DB] Connected to PostgreSQL ({safe_target}) — {pg_count} leads"
            logger.info(msg)
            print(msg)
        except Exception as exc:
            err_msg = f"[DB ERROR] PostgreSQL connection failed ({safe_target}): {type(exc).__name__}: {exc}"
            logger.error(err_msg)
            print(err_msg, file=sys.stderr)
    else:
        migrated = lead_store.migrate_legacy_files()
        if any(migrated.values()):
            logger.info("Migrated legacy files into leadgen.db: %s", migrated)
        try:
            lead_store.init_db()
            scon = lead_store._connect()
            try:
                sq_count = scon.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            finally:
                scon.close()
            msg = f"[DB] PostgreSQL not configured (DATABASE_URL/PGPASSWORD empty); using SQLite (data/leadgen.db) — {sq_count} leads"
            logger.info(msg)
            print(msg)
        except Exception as exc:
            err_msg = f"[DB ERROR] SQLite connection failed: {type(exc).__name__}: {exc}"
            logger.error(err_msg)
            print(err_msg, file=sys.stderr)

    reconcile_counts = scheduler.reconcile_on_startup()
    if reconcile_counts["overdue"] or reconcile_counts["interrupted"]:
        print(
            f"Startup queue check: {reconcile_counts['overdue']} overdue, "
            f"{reconcile_counts['interrupted']} interrupted (awaiting review)"
        )

    stop_event = threading.Event()
    worker = threading.Thread(target=_scheduler_loop, args=(stop_event,), daemon=True)
    worker.start()

    print(f"Leadgen API listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.server_close()


if __name__ == "__main__":
    main()
