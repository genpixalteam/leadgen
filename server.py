"""
Local HTTP API server for the D:\\leadgen Vite + React dashboard.

Runs on http://127.0.0.1:8787 using Python's built-in ThreadingHTTPServer.
"""

from __future__ import annotations

import csv
import json
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import daily_leads  # noqa: E402
import email_composer  # noqa: E402
import mailer  # noqa: E402
import reply_parser  # noqa: E402
import scheduler  # noqa: E402
import settings_store  # noqa: E402
import signature  # noqa: E402
import suppression  # noqa: E402

EXPORTS_DIR = ROOT_DIR / "data" / "exports"

_GENERATE_LOCK = threading.Lock()
_GENERATE_STATE: dict = {"running": False, "progress": "", "result": None}


class LeadgenHTTPServer(ThreadingHTTPServer):
    # Prevent Windows SO_REUSEADDR from letting two server.py instances bind 8787 simultaneously.
    allow_reuse_address = False

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _json_response(handler: BaseHTTPRequestHandler, status: int, payload: object) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type")
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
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


def _get_leads(filename: str) -> dict:
    path = _safe_export_path(filename)
    rows = mailer.load_leads(path)
    cfg = settings_store.load_settings()
    sent_emails = mailer.load_sent_emails()
    extra_brands = mailer.load_exclude_brands()

    enriched: list[dict] = []
    counts = {"total": 0, "eligible": 0, "excluded": 0, "already_sent": 0, "needs_review": 0}
    seen_emails: set[str] = set()

    for idx, row in enumerate(rows):
        em_addr = str(row.get("Email") or row.get("email") or "").strip()
        if not em_addr or "@" not in em_addr:
            continue
        counts["total"] += 1
        ok, reason = mailer.evaluate_lead(
            row,
            allowed_tiers={"A", "B"},
            sent_emails=sent_emails,
            extra_brands=extra_brands,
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

        enriched.append(
            {
                "index": idx,
                "business": row.get("Business") or row.get("name") or "",
                "short_name": composed.short_name,
                "category": row.get("Category") or row.get("category") or "",
                "industry": composed.industry,
                "city": row.get("City") or row.get("city") or "",
                "tier": row.get("Tier") or row.get("tier") or "",
                "score": row.get("Score") or row.get("score") or "",
                "phone": row.get("Phone") or row.get("phone") or "",
                "website": row.get("Website") or row.get("website") or "",
                "why": row.get("Why a lead") or row.get("why") or "",
                "pitch": row.get("Pitch") or row.get("opener") or "",
                "email": row.get("Email") or row.get("email") or "",
                "email_status": row.get("email_status") or "",
                "owner_name": row.get("owner_name") or "",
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

    return {"file": path.name, "counts": counts, "leads": enriched}


class LeadgenHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return  # Keep console clean

    def do_OPTIONS(self) -> None:
        _json_response(self, 200, {"ok": True})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        try:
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

            if parsed.path == "/api/leads":
                qs = parse_qs(parsed.query)
                filename = (qs.get("file") or [""])[0]
                if not filename:
                    _json_response(self, 400, {"error": "Missing ?file= parameter"})
                    return
                _json_response(self, 200, _get_leads(filename))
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
                rows: list[dict] = []
                if mailer.SENT_LOG_PATH.exists():
                    with mailer.SENT_LOG_PATH.open("r", encoding="utf-8", newline="") as f:
                        rows = list(csv.DictReader(f))
                rows.reverse()
                _json_response(self, 200, {"rows": rows})
                return

            if parsed.path == "/api/settings":
                _json_response(self, 200, {"settings": settings_store.load_settings()})
                return

            if parsed.path == "/api/queue":
                cfg = settings_store.load_settings()
                items = scheduler.load_queue()
                sent_today = scheduler.count_sent_today(
                    items, cfg, sent_log_path=mailer.SENT_LOG_PATH
                )
                overdue_count = sum(1 for it in items if it.get("status") == "overdue")
                _json_response(
                    self,
                    200,
                    {
                        "items": items,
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

            if parsed.path == "/api/generate/status":
                with _GENERATE_LOCK:
                    snap = dict(_GENERATE_STATE)
                _json_response(self, 200, snap)
                return

            _json_response(self, 404, {"error": f"Unknown endpoint: {parsed.path}"})
        except FileNotFoundError as exc:
            _json_response(self, 404, {"error": str(exc)})
        except Exception as exc:
            _json_response(self, 500, {"error": f"{type(exc).__name__}: {exc}"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            body = _read_json_body(self)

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

                        industry = str(
                            item.get("industry")
                            or email_composer.resolve_industry(
                                str(item.get("category") or ""), str(business)
                            ).key
                        )
                        if live_enabled and not scheduler.is_in_send_window(
                            now_utc, industry=industry, settings=cfg
                        ):
                            results.append(
                                {
                                    "email": to_email,
                                    "business": business,
                                    "status": "failed",
                                    "error": "Outside configured send window or in industry busy hours",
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
                        print(f"[API SEND ERROR] to={to_email}: {err_msg}", file=sys.stderr)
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
                    email_only=bool(body.get("email_only", True)),
                    dry_run=False,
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
                                },
                            )
                            return
                        _GENERATE_STATE["running"] = True
                        _GENERATE_STATE["progress"] = "Starting lead generation..."
                        _GENERATE_STATE["result"] = None

                    def _run_bg() -> None:
                        def _on_progress(msg: str) -> None:
                            with _GENERATE_LOCK:
                                _GENERATE_STATE["progress"] = msg

                        try:
                            res = daily_leads.run_daily(**run_kwargs, progress_cb=_on_progress)
                        except Exception as exc:
                            res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
                        with _GENERATE_LOCK:
                            _GENERATE_STATE["running"] = False
                            _GENERATE_STATE["progress"] = ""
                            _GENERATE_STATE["result"] = res

                    threading.Thread(target=_run_bg, daemon=True).start()
                    _json_response(self, 200, {"ok": True, "started": True, "running": True})
                    return

                res = daily_leads.run_daily(**run_kwargs)
                _json_response(self, 200 if res.get("ok") else 500, res)
                return

            _json_response(self, 404, {"error": f"Unknown endpoint: {parsed.path}"})
        except Exception as exc:
            _json_response(self, 500, {"error": f"{type(exc).__name__}: {exc}"})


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
