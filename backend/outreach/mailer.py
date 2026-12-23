"""
Small-business cold-email outreach for D:\\leadgen.

Reads an exported .xlsx (auto-pairing with its sibling *_crm.csv when Email is
absent), filters out non-commercial categories, big chains/giants, and already-
sent recipients, renders personalized subject/body (template or optional Gemini),
and sends via Gmail SMTP with dry-run safety by default.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import smtplib
import sys
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

from backend.outreach import quota_tracker, suppression
from backend.storage import logger as app_logger
from backend.outreach.email_composer import compose_email, rewrite_with_gemini
from leadgen.quality import looks_like_chain
from leadgen.templates import render_opener
from backend.storage.settings_store import load_settings
from backend.outreach.signature import (
    build_email_html,
    build_email_plain,
    load_signature_config,
    resolve_logo_src,
)

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"
SENT_LOG_PATH = DATA_DIR / "sent_log.csv"
EXCLUDE_BRANDS_PATH = DATA_DIR / "exclude_brands.txt"
ENV_PATH = ROOT_DIR / ".env"

NON_COMMERCIAL_CATEGORIES: set[str] = {
    "place_of_worship",
    "hindu_place_of_worship",
    "christian_place_of_worship",
    "islamic_place_of_worship",
    "sikh_place_of_worship",
    "buddhist_place_of_worship",
    "jain_place_of_worship",
    "temple",
    "mosque",
    "church",
    "gurdwara",
    "synagogue",
    "monastery",
    "shrine",
    "cemetery",
    "grave_yard",
    "government",
    "government_office",
    "courthouse",
    "police",
    "fire_station",
    "post_office",
    "embassy",
    "school",
    "college",
    "university",
    "kindergarten",
    "public_school",
    "library",
    "museum",
    "park",
    "monument",
    "ngo",
    "charity",
    "nonprofit",
    "non_profit",
    "community_center",
    "social_or_community_service",
    "foundation",
}

DEFAULT_NO_SITE_SUBJECT = "Quick website idea for {name} in {city}"
DEFAULT_NO_SITE_BODY = (
    "Hi {greeting_name},\n\n"
    "I came across {name} in {city} while looking at local {category_label} "
    "businesses and noticed you don't have a website yet.\n\n"
    "I help local {category_label} businesses set up simple, clean websites that "
    "work great on phones so customers searching Google in {city} can find your "
    "hours, directions, and phone number right away.\n\n"
    "Would you be open to a quick 10-minute chat or seeing a sample design?\n\n"
    "Best,\n{sender}"
)

DEFAULT_SITE_ISSUE_SUBJECT = "Quick note on {name}'s website"
DEFAULT_SITE_ISSUE_BODY = (
    "Hi {greeting_name},\n\n"
    "I came across {name} in {city} and took a quick look at {website}. "
    "I noticed {issue_plain}.\n\n"
    "I help local {category_label} businesses refresh their websites so they "
    "open fast on phones and turn Google searches into real calls and visits. "
    "Would you be open to a quick 10-minute chat?\n\n"
    "Best,\n{sender}"
)

SENT_LOG_FIELDS = [
    "timestamp",
    "email",
    "business",
    "category",
    "city",
    "tier",
    "subject",
    "status",
    "source_file",
    "error",
]


def load_env(env_path: Path = ENV_PATH) -> dict[str, str]:
    """Load key=value pairs from .env without overriding existing os.environ."""
    values: dict[str, str] = {}
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                values[key] = val
    for k, v in os.environ.items():
        if v:
            values[k] = v
    return values


def load_exclude_brands(path: Path = EXCLUDE_BRANDS_PATH) -> list[str]:
    """Read lowercased brand/domain substrings from data/exclude_brands.txt."""
    if not path.exists():
        return []
    items: list[str] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip().lower()
        if line and not line.startswith("#"):
            items.append(line)
    return items


_DEFAULT_SENT_LOG_PATH = DATA_DIR / "sent_log.csv"


def _is_default_sent_log(path: Path | None) -> bool:
    return path is None or Path(path).resolve() == _DEFAULT_SENT_LOG_PATH.resolve()


def load_sent_emails(path: Path = SENT_LOG_PATH) -> set[str]:
    """Return lowercased email addresses already successfully sent."""
    if _is_default_sent_log(path):
        import lead_store

        return lead_store.get_sent_emails_set()
    if not path.exists():
        return set()
    sent: set[str] = set()
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            email = (row.get("email") or "").strip().lower()
            status = (row.get("status") or "").strip().lower()
            if email and status in {"sent", "ok", "success"}:
                sent.add(email)
    return sent


def append_sent_log(entry: dict[str, str], path: Path = SENT_LOG_PATH) -> None:
    """Append a single send record to SQLite (default) or a custom CSV path."""
    if _is_default_sent_log(path):
        import lead_store

        lead_store.add_sent_log(entry)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=SENT_LOG_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerow({k: entry.get(k, "") for k in SENT_LOG_FIELDS})


def _norm_key(val: object) -> str:
    return re.sub(r"\s+", " ", str(val or "").strip().lower())


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return [dict(r) for r in csv.DictReader(f)]


def _read_xlsx_rows(path: Path) -> list[dict[str, object]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows_iter = ws.iter_rows(values_only=True)
    headers = [str(h).strip() if h is not None else "" for h in next(rows_iter, [])]
    out: list[dict[str, object]] = []
    for row in rows_iter:
        if not any(v is not None and str(v).strip() != "" for v in row):
            continue
        out.append({headers[i]: (row[i] if i < len(row) else "") for i in range(len(headers)) if headers[i]})
    wb.close()
    return out


def _sibling_crm_path(xlsx_path: Path) -> Path | None:
    candidate = xlsx_path.with_name(f"{xlsx_path.stem}_crm.csv")
    return candidate if candidate.exists() else None


def load_leads(input_path: Path) -> list[dict[str, str]]:
    """
    Load leads from .xlsx or .csv.
    If an .xlsx lacks an Email column, automatically pair with <stem>_crm.csv.
    """
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    if input_path.suffix.lower() == ".csv":
        raw_rows = _read_csv_rows(input_path)
        return [{k: ("" if v is None else str(v).strip()) for k, v in r.items()} for r in raw_rows]

    xlsx_rows = _read_xlsx_rows(input_path)
    normalized = [
        {k: ("" if v is None else str(v).strip()) for k, v in r.items()} for r in xlsx_rows
    ]
    if not normalized:
        return []

    has_email_col = any(k.lower() == "email" for k in normalized[0])
    crm_path = None if has_email_col else _sibling_crm_path(input_path)
    if crm_path is None:
        return normalized

    crm_rows = _read_csv_rows(crm_path)
    by_full: dict[tuple[str, str, str], dict[str, str]] = {}
    by_name_city: dict[tuple[str, str], dict[str, str]] = {}
    by_name: dict[str, dict[str, str]] = {}

    for cr in crm_rows:
        b = _norm_key(cr.get("Business") or cr.get("name"))
        c = _norm_key(cr.get("City") or cr.get("city"))
        p = _norm_key(cr.get("Phone") or cr.get("phone"))
        if b:
            by_full[(b, c, p)] = cr
            by_name_city.setdefault((b, c), cr)
            by_name.setdefault(b, cr)

    merge_keys = (
        "Email",
        "email_status",
        "email_reason",
        "owner_name",
        "Owner Title",
        "Phone (E.164)",
        "site_reachable",
        "has_https",
        "mobile_friendly",
        "qualify_reason",
        "load_ms",
        "a11y_top_issues",
        "Confidence",
        "Needs render",
        "Category (normalized)",
        "mail_finding",
    )
    for idx, row in enumerate(normalized):
        b = _norm_key(row.get("Business") or row.get("name"))
        c = _norm_key(row.get("City") or row.get("city"))
        p = _norm_key(row.get("Phone") or row.get("phone"))
        match = by_full.get((b, c, p)) or by_name_city.get((b, c)) or by_name.get(b)
        if match is None and idx < len(crm_rows) and _norm_key(crm_rows[idx].get("Business")) == b:
            match = crm_rows[idx]
        if match:
            for mk in merge_keys:
                if not row.get(mk) and match.get(mk):
                    row[mk] = str(match[mk]).strip()
    return normalized


def _is_non_commercial(category: str) -> bool:
    cat = _norm_key(category).replace(" ", "_")
    if not cat:
        return False
    if cat in NON_COMMERCIAL_CATEGORIES:
        return True
    tokens = set(cat.split("_"))
    if tokens & {"nonprofit", "foundation", "social_or_community_service"}:
        return True
    return any(
        tok in cat
        for tok in (
            "place_of_worship",
            "cemetery",
            "government",
            "courthouse",
            "nonprofit",
            "social_or_community_service",
        )
    )


def _is_chain_or_giant(row: dict[str, str], extra_brands: list[str]) -> bool:
    name = row.get("Business") or row.get("name") or ""
    email = (row.get("Email") or row.get("email") or "").lower()
    website = (row.get("Website") or row.get("website") or "").lower()

    rec = {"name": name, "brand": row.get("brand", "")}
    if looks_like_chain(rec):
        return True

    haystack_name = f" {name.lower()} "
    for brand in extra_brands:
        if "." in brand:
            if brand in email or brand in website:
                return True
        else:
            if re.search(rf"(?<![a-z0-9]){re.escape(brand)}(?![a-z0-9])", haystack_name):
                return True
    return False


def evaluate_lead(
    row: dict[str, str],
    *,
    allowed_tiers: set[str],
    sent_emails: set[str],
    extra_brands: list[str],
    suppressed_emails: set[str] | None = None,
    include_risky: bool = False,
    exclude_noncommercial: bool = True,
    exclude_chains: bool = True,
    dedupe_sent: bool = True,
) -> tuple[bool, str]:
    """Return (is_eligible, excluded_reason)."""
    email = (row.get("Email") or row.get("email") or "").strip().lower()
    if not email or "@" not in email:
        return False, "no_email"

    status = (row.get("email_status") or "").strip().lower()
    allowed_statuses = {"deliverable", "risky"} if include_risky else {"deliverable"}
    if status not in allowed_statuses:
        return False, f"email_{status or 'blank'}"

    tier = (row.get("Tier") or row.get("tier") or "").strip().upper()
    if allowed_tiers and tier not in allowed_tiers:
        return False, f"tier_{tier or 'blank'}"

    category = row.get("Category") or row.get("category") or ""
    if exclude_noncommercial and _is_non_commercial(category):
        return False, "non_commercial"

    if exclude_chains and _is_chain_or_giant(row, extra_brands):
        return False, "chain_or_giant"

    if dedupe_sent and email in sent_emails:
        return False, "already_sent"

    if suppressed_emails is not None:
        if email in suppressed_emails:
            return False, "do_not_email"
    elif suppression.is_suppressed(email):
        return False, "do_not_email"

    return True, ""


def _human_category(raw: str) -> str:
    cleaned = str(raw or "local").replace("_", " ").strip()
    return cleaned or "local"


def _layman_issue(why: str, has_website: bool) -> str:
    """Translate technical audit findings into simple, everyday client language."""
    if not has_website:
        return "you don't have a website yet"
    low = (why or "").lower()
    notes: list[str] = []
    if any(k in low for k in ("ssl", "https", "http://", "not secure")):
        notes.append("it shows a 'Not Secure' warning in Google Chrome")
    if any(k in low for k in ("slow", "load", "ms", "render", "timeout")):
        notes.append("it takes a little while to open on phones, which can make visitors leave")
    if any(k in low for k in ("mobile", "viewport", "responsive")):
        notes.append("the text and buttons are hard to read on a mobile phone")
    if any(k in low for k in ("outdated", "old", "stale", "copyright")):
        notes.append("the design looks a bit dated compared to newer local businesses")
    if any(k in low for k in ("booking", "appointment", "calendar")):
        notes.append("customers can't easily book an appointment online")
    if any(k in low for k in ("menu", "order")):
        notes.append("customers can't easily view your menu or order online")
    if any(k in low for k in ("seo", "title", "meta", "description")):
        notes.append("it's harder for local customers to find it on Google")

    if not notes:
        return "a few simple updates could make it easier for local customers to reach you"
    if len(notes) == 1:
        return notes[0]
    return f"{notes[0]} and {notes[1]}"


def build_template_context(row: dict[str, str], sender_name: str = "Your Name") -> dict[str, str]:
    name = (row.get("Business") or row.get("name") or "your business").strip()
    city = (row.get("City") or row.get("city") or "your area").strip()
    category = (row.get("Category") or row.get("category") or "local").strip()
    owner = (row.get("owner_name") or "").strip()
    website = (row.get("Website") or row.get("website") or "").strip()
    why = (row.get("Why a lead") or row.get("why") or "").strip()
    pitch = (row.get("Pitch") or row.get("opener") or "").strip()

    return {
        "name": name,
        "business": name,
        "city": city,
        "category": category,
        "category_label": _human_category(category),
        "owner": owner,
        "greeting_name": owner if owner else f"{name} team",
        "website": website,
        "why": why,
        "issue_plain": _layman_issue(why, bool(website)),
        "pitch": pitch,
        "email": (row.get("Email") or row.get("email") or "").strip(),
        "phone": (row.get("Phone") or row.get("phone") or "").strip(),
        "sender": sender_name or "Your Name",
    }


def render_email(
    row: dict[str, str],
    *,
    sender_name: str = "Your Name",
    subject_template: str | None = None,
    body_template: str | None = None,
    settings: dict | None = None,
) -> tuple[str, str]:
    """Render (subject, body) using the validated composer (or explicit custom template)."""
    if subject_template or body_template:
        ctx = build_template_context(row, sender_name=sender_name)
        subj_tmpl = subject_template or DEFAULT_NO_SITE_SUBJECT
        body_tmpl = body_template or DEFAULT_NO_SITE_BODY
        return render_opener(subj_tmpl, ctx).strip(), render_opener(body_tmpl, ctx).strip()

    cfg = settings or load_settings()
    composed = compose_email(row, cfg)
    return composed.subject, composed.body


def customize_with_gemini(
    row: dict[str, str],
    *,
    api_key: str,
    model: str = "gemini-3.5-flash-lite",
    sender_name: str = "Your Name",
    settings: dict | None = None,
) -> tuple[str, str, bool, str]:
    """Use Gemini API with strict post-validation; falls back to deterministic copy."""
    cfg = settings or load_settings()
    if sender_name and sender_name != "Your Name":
        cfg = {**cfg, "sender_name": sender_name}
    composed, used_gem, err = rewrite_with_gemini(row, cfg, api_key=api_key, model=model)
    return composed.subject, composed.body, used_gem, err


def send_via_gmail(
    *,
    gmail_user: str,
    gmail_app_password: str,
    to_email: str,
    subject: str,
    body: str,
    sender_name: str = "",
    reply_to: str = "",
    smtp_host: str = "smtp.gmail.com",
    smtp_port: int = 465,
    smtp_encryption: str = "SSL",
    in_reply_to: str = "",
    references: str = "",
    settings: dict | None = None,
    dry_run: bool = False,
) -> str:
    """Send a single multipart/alternative email via SMTP and return its Message-ID."""
    if not (subject or "").strip() or not (body or "").strip():
        raise ValueError("Refusing to send email with empty subject or body")

    smtp_host = (smtp_host or "smtp.gmail.com").strip()
    try:
        smtp_port = int(smtp_port or 465)
    except (TypeError, ValueError):
        smtp_port = 465
    smtp_encryption = (smtp_encryption or ("SSL" if smtp_port == 465 else "STARTTLS")).strip().upper()

    if not dry_run and (
        not gmail_user
        or not gmail_app_password
        or "your.name@" in gmail_user.lower()
        or "xxxx" in gmail_app_password.lower()
    ):
        raise RuntimeError("Missing or placeholder GMAIL_USER / GMAIL_APP_PASSWORD in .env")

    sig_cfg = load_signature_config(
        ENV_PATH,
        overrides={
            k: v
            for k, v in {
                "sender_name": sender_name or None,
                "sender_email": reply_to or gmail_user or None,
            }.items()
            if v
        },
    )
    if settings:
        sig_cfg = {**sig_cfg, **settings}

    effective_sender = sender_name or str(sig_cfg.get("sender_name") or "").strip()
    effective_reply_to = reply_to or str(sig_cfg.get("sender_email") or gmail_user or "").strip()
    domain = gmail_user.split("@")[1] if "@" in (gmail_user or "") else "leadgen.local"
    msg_id = make_msgid(domain=domain)

    msg = EmailMessage()
    from_header = (
        formataddr((effective_sender, gmail_user))
        if effective_sender and gmail_user
        else (gmail_user or effective_sender)
    )
    msg["From"] = from_header
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Message-ID"] = msg_id
    msg["Date"] = formatdate(localtime=True)
    if effective_reply_to:
        msg["Reply-To"] = effective_reply_to
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = references or in_reply_to

    full_plain = build_email_plain(body, sig_cfg)
    msg.set_content(full_plain)

    logo_src, logo_path = resolve_logo_src(sig_cfg, preview=False)
    html_body = build_email_html(body, sig_cfg, logo_src=logo_src, subject=subject)
    msg.add_alternative(html_body, subtype="html")
    if logo_path is not None and logo_path.exists():
        html_part = msg.get_payload()[-1]
        html_part.add_related(
            logo_path.read_bytes(),
            maintype="image",
            subtype="png",
            cid=f"<{logo_path.stem}>",
            filename=logo_path.name,
        )

    if dry_run:
        app_logger.log_event(
            "email_send",
            "EMAIL_DRY_RUN",
            f"Simulated email (Test Mode) — subject: {subject}",
            recipient=to_email,
            status="dry_run",
            details={"message_id": msg_id, "subject": subject},
        )
        return msg_id

    recipient_count = max(1, len([addr for addr in str(to_email or "").split(",") if addr.strip()]))
    allowed, quota_reason, _ = quota_tracker.can_send(
        gmail_user, recipient_count, smtp_host=smtp_host
    )
    if not allowed:
        raise RuntimeError(f"QUOTA_EXHAUSTED: {quota_reason}")

    enc = smtp_encryption
    password = gmail_app_password.replace(" ", "")
    try:
        if enc in {"SSL", "SMTPS"}:
            with smtplib.SMTP_SSL(smtp_host, int(smtp_port), timeout=30) as smtp:
                smtp.login(gmail_user, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, int(smtp_port), timeout=30) as smtp:
                smtp.ehlo()
                if enc == "STARTTLS":
                    smtp.starttls()
                    smtp.ehlo()
                smtp.login(gmail_user, password)
                smtp.send_message(msg)
        quota_tracker.record_send_result(
            sender_email=gmail_user,
            message_id=msg_id,
            recipient_count=recipient_count,
            accepted=True,
            smtp_host=smtp_host,
        )
        app_logger.log_event(
            "email_send",
            "EMAIL_SMTP_ACCEPTED",
            f"Email accepted by SMTP ({smtp_host}:{smtp_port}) — subject: {subject}",
            recipient=to_email,
            status="sent",
            details={"message_id": msg_id, "sender": gmail_user, "subject": subject},
        )
    except smtplib.SMTPAuthenticationError as exc:
        quota_tracker.record_send_result(
            sender_email=gmail_user,
            message_id=msg_id,
            recipient_count=recipient_count,
            accepted=False,
            exc=exc,
            smtp_host=smtp_host,
        )
        app_logger.log_event(
            "email_send",
            "EMAIL_SMTP_AUTH_ERROR",
            f"SMTP authentication failed ({smtp_host}:{smtp_port}): {exc}",
            level="ERROR",
            recipient=to_email,
            status="failed",
            details={"sender": gmail_user, "error": str(exc)},
        )
        raise
    except (smtplib.SMTPException, OSError) as exc:
        quota_tracker.record_send_result(
            sender_email=gmail_user,
            message_id=msg_id,
            recipient_count=recipient_count,
            accepted=False,
            exc=exc,
            smtp_host=smtp_host,
        )
        app_logger.log_event(
            "email_send",
            "EMAIL_SMTP_ERROR",
            f"SMTP send failed ({smtp_host}:{smtp_port}): {type(exc).__name__}: {exc}",
            level="ERROR",
            recipient=to_email,
            status="failed",
            details={"sender": gmail_user, "error": str(exc)},
        )
        print(
            f"[SMTP ERROR] to={to_email} host={smtp_host}:{smtp_port}: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        raise

    return msg_id


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Small-business Gmail cold mailer for leadgen exports")
    ap.add_argument("--input", required=True, help="Path to .xlsx or _crm.csv export")
    ap.add_argument("--tier", default="A,B", help="Comma-separated tiers to include (default: A,B)")
    ap.add_argument("--limit", type=int, default=20, help="Max emails to process (default: 20)")
    ap.add_argument("--delay", type=int, default=15, help="Seconds between sends (default: 15)")
    ap.add_argument("--send", action="store_true", help="Actually send via Gmail SMTP (default is dry-run)")
    ap.add_argument("--test-to", default="", help="Override recipient email for safe 1-email testing")
    ap.add_argument("--use-gemini", action="store_true", help="Customize email copy with Gemini API")
    ap.add_argument("--allow-fallback", action="store_true", help="Allow template fallback if --use-gemini fails")
    ap.add_argument("--include-risky", action="store_true", help="Also allow email_status=risky")
    ap.add_argument("--no-exclude-noncommercial", action="store_true", help="Keep non-commercial categories")
    ap.add_argument("--no-exclude-chains", action="store_true", help="Keep chains/big brands")
    ap.add_argument("--no-dedupe", action="store_true", help="Do not skip addresses in data/sent_log.csv")
    args = ap.parse_args(argv)

    test_to = args.test_to.strip()
    if args.test_to != "" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", test_to):
        print(
            f"Error: invalid --test-to email address: {args.test_to!r}",
            file=sys.stderr,
        )
        return 2
    is_test_mode = bool(test_to)

    env = load_env()
    cfg = load_settings()
    sender_name = str(cfg.get("sender_name") or env.get("SENDER_NAME") or "Your Name")
    gmail_user = env.get("GMAIL_USER") or ""
    gmail_pass = env.get("GMAIL_APP_PASSWORD") or ""
    reply_to = str(cfg.get("sender_email") or env.get("REPLY_TO") or gmail_user)
    smtp_host = env.get("SMTP_HOST") or "smtp.gmail.com"
    try:
        smtp_port = int(env.get("SMTP_PORT") or 465)
    except (TypeError, ValueError):
        smtp_port = 465
    smtp_encryption = (env.get("SMTP_ENCRYPTION") or ("SSL" if smtp_port == 465 else "STARTTLS")).strip().upper()
    gemini_key = env.get("GEMINI_API_KEY") or ""
    gemini_model = env.get("GEMINI_MODEL") or "gemini-3.5-flash-lite"

    input_path = Path(args.input)
    rows = load_leads(input_path)
    allowed_tiers = {t.strip().upper() for t in args.tier.split(",") if t.strip()}
    sent_emails = load_sent_emails()
    extra_brands = load_exclude_brands()

    eligible: list[dict[str, str]] = []
    excluded_counts: dict[str, int] = {}

    for row in rows:
        ok, reason = evaluate_lead(
            row,
            allowed_tiers=allowed_tiers,
            sent_emails=sent_emails,
            extra_brands=extra_brands,
            include_risky=args.include_risky,
            exclude_noncommercial=not args.no_exclude_noncommercial,
            exclude_chains=not args.no_exclude_chains,
            dedupe_sent=not args.no_dedupe,
        )
        if ok:
            if compose_email(row, cfg).needs_review:
                excluded_counts["needs_review"] = excluded_counts.get("needs_review", 0) + 1
            else:
                eligible.append(row)
        else:
            excluded_counts[reason] = excluded_counts.get(reason, 0) + 1

    seen_batch_emails: set[str] = set()
    deduped_eligible: list[dict[str, str]] = []
    for row in eligible:
        em = str(row.get("Email") or row.get("email") or "").strip().lower()
        if em in seen_batch_emails:
            excluded_counts["duplicate_in_batch"] = excluded_counts.get("duplicate_in_batch", 0) + 1
            continue
        seen_batch_emails.add(em)
        deduped_eligible.append(row)
    eligible = deduped_eligible

    batch = eligible[: max(0, args.limit)]
    print(f"Input: {input_path} ({len(rows)} total rows)")
    print(f"Eligible: {len(eligible)} | Selected for batch: {len(batch)}")
    if excluded_counts:
        summary = ", ".join(f"{k}={v}" for k, v in sorted(excluded_counts.items()))
        print(f"Excluded: {summary}")
    print(f"Mode: {'LIVE SEND (Gmail SMTP)' if args.send else 'DRY-RUN PREVIEW (use --send to dispatch)'}")
    print("-" * 72)

    if not batch:
        print("No eligible leads to process.")
        return 0

    for idx, row in enumerate(batch, 1):
        to_email = test_to if is_test_mode else (row.get("Email") or "").strip()
        business = row.get("Business") or row.get("name") or ""
        category = row.get("Category") or row.get("category") or ""
        city = row.get("City") or row.get("city") or ""
        tier = row.get("Tier") or row.get("tier") or ""

        if args.use_gemini:
            subj, body, used_gem, gem_err = customize_with_gemini(
                row,
                api_key=gemini_key,
                model=gemini_model,
                sender_name=sender_name,
                settings=cfg,
            )
            if not used_gem and not args.allow_fallback:
                print(f"[{idx}/{len(batch)}] SKIPPED (Gemini failed: {gem_err}): {business}")
                continue
            tag = " [gemini]" if used_gem else f" [template fallback: {gem_err}]"
        else:
            subj, body = render_email(row, sender_name=sender_name, settings=cfg)
            tag = ""

        if not (body or "").strip():
            print(f"[{idx}/{len(batch)}] SKIPPED (empty body / needs_review): {business}")
            continue

        print(f"[{idx}/{len(batch)}] Tier {tier} | {business} ({category}, {city}) -> {to_email}{tag}")
        print(f"Subject: {subj}")
        print(body)
        print("-" * 72)

        if args.send:
            try:
                send_via_gmail(
                    gmail_user=gmail_user,
                    gmail_app_password=gmail_pass,
                    to_email=to_email,
                    subject=subj,
                    body=body,
                    sender_name=sender_name,
                    reply_to=reply_to,
                    smtp_host=smtp_host,
                    smtp_port=smtp_port,
                    smtp_encryption=smtp_encryption,
                    settings=cfg,
                )
                print(f"  -> SENT to {to_email}")
                if not is_test_mode:
                    append_sent_log(
                        {
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "email": to_email,
                            "business": business,
                            "category": category,
                            "city": city,
                            "tier": tier,
                            "subject": subj,
                            "status": "sent",
                            "source_file": input_path.name,
                            "error": "",
                        }
                    )
                    sent_emails.add(to_email.lower())
                if idx < len(batch) and args.delay > 0:
                    time.sleep(args.delay)
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                print(f"  -> FAILED: {err_msg}", file=sys.stderr)
                if not is_test_mode:
                    append_sent_log(
                        {
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "email": to_email,
                            "business": business,
                            "category": category,
                            "city": city,
                            "tier": tier,
                            "subject": subj,
                            "status": "failed",
                            "source_file": input_path.name,
                            "error": err_msg,
                        }
                    )
                return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
