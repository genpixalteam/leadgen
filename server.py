"""
Local HTTP API server for the D:\\leadgen Vite + React dashboard.

Runs on http://127.0.0.1:8787 using Python's built-in ThreadingHTTPServer.
"""

from __future__ import annotations

import csv
import json
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import daily_leads  # noqa: E402
import mailer  # noqa: E402

EXPORTS_DIR = ROOT_DIR / "data" / "exports"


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
    env = mailer.load_env()
    sender_name = env.get("SENDER_NAME") or "Your Name"
    sent_emails = mailer.load_sent_emails()
    extra_brands = mailer.load_exclude_brands()

    enriched: list[dict] = []
    counts = {"total": len(rows), "eligible": 0, "excluded": 0, "already_sent": 0}

    for idx, row in enumerate(rows):
        ok, reason = mailer.evaluate_lead(
            row,
            allowed_tiers={"A", "B"},
            sent_emails=sent_emails,
            extra_brands=extra_brands,
        )
        subj, body = mailer.render_email(row, sender_name=sender_name)
        if ok:
            counts["eligible"] += 1
        else:
            counts["excluded"] += 1
            if reason == "already_sent":
                counts["already_sent"] += 1

        enriched.append(
            {
                "index": idx,
                "business": row.get("Business") or row.get("name") or "",
                "category": row.get("Category") or row.get("category") or "",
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
                "default_subject": subj,
                "default_body": body,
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
                sender_name = body.get("sender_name") or env.get("SENDER_NAME") or "Your Name"
                lead_raw = body.get("raw") or body.get("lead") or {}
                use_gemini = bool(body.get("use_gemini"))

                if use_gemini:
                    subj, text, used_gem, err = mailer.customize_with_gemini(
                        lead_raw,
                        api_key=env.get("GEMINI_API_KEY") or "",
                        model=env.get("GEMINI_MODEL") or "gemini-3.5-flash-lite",
                        sender_name=sender_name,
                    )
                    _json_response(
                        self,
                        200,
                        {"subject": subj, "body": text, "used_gemini": used_gem, "error": err},
                    )
                    return

                subj, text = mailer.render_email(
                    lead_raw,
                    sender_name=sender_name,
                    subject_template=body.get("subject_template") or None,
                    body_template=body.get("body_template") or None,
                )
                _json_response(
                    self,
                    200,
                    {"subject": subj, "body": text, "used_gemini": False, "error": ""},
                )
                return

            if parsed.path == "/api/send":
                env = mailer.load_env()
                gmail_user = env.get("GMAIL_USER") or ""
                gmail_pass = env.get("GMAIL_APP_PASSWORD") or ""
                sender_name = env.get("SENDER_NAME") or "Your Name"
                reply_to = env.get("REPLY_TO") or gmail_user
                smtp_host = env.get("SMTP_HOST") or "smtp.gmail.com"
                smtp_port = int(env.get("SMTP_PORT") or 587)
                smtp_encryption = env.get("SMTP_ENCRYPTION") or "STARTTLS"

                items = body.get("leads") or []
                delay = max(0, int(body.get("delay", 15)))
                test_to = (body.get("test_to") or "").strip()
                source_file = body.get("source_file") or ""

                results: list[dict] = []
                for idx, item in enumerate(items):
                    to_email = test_to or (item.get("email") or "").strip()
                    subj = (item.get("subject") or "").strip()
                    text = (item.get("body") or "").strip()
                    business = item.get("business") or ""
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
                        )
                        if not test_to:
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
                        results.append({"email": to_email, "business": business, "status": "sent", "error": ""})
                        if idx < len(items) - 1 and delay > 0:
                            time.sleep(delay)
                    except Exception as exc:
                        err_msg = f"{type(exc).__name__}: {exc}"
                        results.append(
                            {"email": to_email, "business": business, "status": "failed", "error": err_msg}
                        )
                _json_response(self, 200, {"ok": True, "results": results})
                return

            if parsed.path == "/api/generate":
                raw_limit = body.get("limit")
                raw_enrich = body.get("enrich_cap")
                res = daily_leads.run_daily(
                    category_override=body.get("category") or "",
                    city_override=body.get("city") or "",
                    source_override=body.get("source") or "",
                    vertical_override=body.get("vertical") or "",
                    limit_override=int(raw_limit) if raw_limit not in (None, "") else None,
                    enrich_cap_override=int(raw_enrich) if raw_enrich not in (None, "") else None,
                    exclude_seen=bool(body.get("exclude_seen", True)),
                    dry_run=False,
                )
                _json_response(self, 200 if res.get("ok") else 500, res)
                return

            _json_response(self, 404, {"error": f"Unknown endpoint: {parsed.path}"})
        except Exception as exc:
            _json_response(self, 500, {"error": f"{type(exc).__name__}: {exc}"})


def main() -> None:
    host, port = "127.0.0.1", 8787
    server = ThreadingHTTPServer((host, port), LeadgenHandler)
    print(f"Leadgen API listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
