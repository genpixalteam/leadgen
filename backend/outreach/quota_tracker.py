"""Gmail & Google Workspace rolling 24-hour sending quota tracker.

Implements Google's official sending rules:
- Rolling 24-hour window (not midnight reset)
- Separate tracking of messages sent and individual recipients
- Account-type-specific defaults (Free Gmail 500, Workspace 2,000/3,000,
  Workspace Trial 500, SMTP Relay 10,000)
- SMTP quota error detection (550 5.4.5, 550 5.7.1, 421 4.7.0)
- Thread-safe per-account reservation & idempotent event recording
"""

from __future__ import annotations

import re
import smtplib
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from backend.storage import lead_store

_QUOTA_LOCK = threading.Lock()

SMTP_MAX_RECIPIENTS_PER_MSG = 100

ACCOUNT_LIMIT_PRESETS: dict[str, dict[str, Any]] = {
    "gmail_free": {
        "label": "Free Gmail (@gmail.com)",
        "daily_message_limit": 500,
        "daily_recipient_limit": 500,
    },
    "workspace": {
        "label": "Google Workspace (Standard)",
        "daily_message_limit": 2000,
        "daily_recipient_limit": 3000,
    },
    "workspace_trial": {
        "label": "Google Workspace (Trial / New)",
        "daily_message_limit": 500,
        "daily_recipient_limit": 500,
    },
    "smtp_relay": {
        "label": "Workspace SMTP Relay (smtp-relay.gmail.com)",
        "daily_message_limit": 10000,
        "daily_recipient_limit": 10000,
    },
}

_QUOTA_ERR_PATTERNS = re.compile(
    r"(5\.4\.5|5\.7\.1|4\.7\.0|sending limit|daily.*limit|quota exceeded|too many.*recipients)",
    re.IGNORECASE,
)


def _now_utc(now_utc: datetime | None = None) -> datetime:
    if now_utc is None:
        return datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        return now_utc.replace(tzinfo=timezone.utc)
    return now_utc.astimezone(timezone.utc)


def _parse_iso(ts: str) -> datetime | None:
    s = (ts or "").strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def detect_account_defaults(email: str, smtp_host: str = "smtp.gmail.com") -> dict[str, Any]:
    """Infer Google account preset from email domain and SMTP host."""
    host = (smtp_host or "smtp.gmail.com").strip().lower()
    dom = (email or "").strip().lower().rsplit("@", 1)[-1]
    if "smtp-relay.gmail.com" in host:
        atype = "smtp_relay"
    elif dom in ("gmail.com", "googlemail.com", ""):
        atype = "gmail_free"
    else:
        atype = "workspace"
    preset = ACCOUNT_LIMIT_PRESETS[atype]
    return {
        "account_type": atype,
        "smtp_host": host or "smtp.gmail.com",
        "daily_message_limit": preset["daily_message_limit"],
        "daily_recipient_limit": preset["daily_recipient_limit"],
    }


def ensure_account(
    email: str,
    *,
    smtp_host: str = "smtp.gmail.com",
    account_type: str | None = None,
    db_path: Path = lead_store.DB_PATH,
) -> dict[str, Any] | None:
    clean = (email or "").strip().lower()
    if not clean or "@" not in clean or "your.name@" in clean:
        return None
    existing = lead_store.get_sending_account(clean, db_path=db_path)
    if existing:
        return existing
    defaults = detect_account_defaults(clean, smtp_host=smtp_host)
    if account_type and account_type in ACCOUNT_LIMIT_PRESETS:
        preset = ACCOUNT_LIMIT_PRESETS[account_type]
        defaults["account_type"] = account_type
        defaults["daily_message_limit"] = preset["daily_message_limit"]
        defaults["daily_recipient_limit"] = preset["daily_recipient_limit"]
    return lead_store.upsert_sending_account(clean, db_path=db_path, **defaults)


def is_quota_smtp_error(exc: Exception) -> tuple[bool, int | None, str]:
    """Inspect an SMTP exception for Google sending quota/rate-limit codes."""
    code: int | None = None
    msg = str(exc or "")
    if isinstance(exc, smtplib.SMTPResponseException):
        code = int(exc.smtp_code)
        raw_err = exc.smtp_error.decode("utf-8", "replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
        msg = f"{code} {raw_err}".strip()
    is_quota = bool(
        (code in (550, 421, 554) and _QUOTA_ERR_PATTERNS.search(msg))
        or _QUOTA_ERR_PATTERNS.search(msg)
    )
    return is_quota, code, msg


def get_account_quota_status(
    sender_email: str,
    *,
    now_utc: datetime | None = None,
    smtp_host: str = "smtp.gmail.com",
    db_path: Path = lead_store.DB_PATH,
) -> dict[str, Any]:
    """Calculate rolling 24h sending quota status for one Gmail/Workspace account."""
    clean = (sender_email or "").strip().lower()
    now = _now_utc(now_utc)
    acct = ensure_account(clean, smtp_host=smtp_host, db_path=db_path)
    if not acct:
        defaults = detect_account_defaults(clean, smtp_host=smtp_host)
        acct = {
            "email": clean,
            **defaults,
            "restricted_until": "",
            "restriction_reason": "",
            "is_active": 1,
        }

    window_start = (now - timedelta(hours=24)).isoformat(timespec="seconds")
    events = lead_store.list_smtp_events_since(clean, window_start, status="accepted", db_path=db_path)

    messages_sent = len(events)
    recipients_sent = sum(int(ev.get("recipient_count") or 1) for ev in events)

    msg_limit = max(1, int(acct.get("daily_message_limit") or 500))
    rcp_limit = max(1, int(acct.get("daily_recipient_limit") or msg_limit))
    atype = acct.get("account_type") or "gmail_free"

    if atype == "gmail_free":
        effective_used = max(messages_sent, recipients_sent)
        effective_limit = msg_limit
    else:
        msg_pct = messages_sent / msg_limit
        rcp_pct = recipients_sent / rcp_limit
        if rcp_pct > msg_pct:
            effective_used = recipients_sent
            effective_limit = rcp_limit
        else:
            effective_used = messages_sent
            effective_limit = msg_limit

    remaining = max(0, effective_limit - effective_used)
    usage_pct = round(min(100.0, (effective_used * 100.0) / effective_limit), 1)

    restricted_dt = _parse_iso(acct.get("restricted_until") or "")
    is_restricted = bool(restricted_dt and restricted_dt > now)

    next_slot_at = ""
    if is_restricted and restricted_dt is not None:
        next_slot_at = restricted_dt.isoformat(timespec="seconds")
    elif events:
        oldest_dt = _parse_iso(events[0].get("sent_at") or "")
        if oldest_dt is not None:
            next_slot_at = (oldest_dt + timedelta(hours=24)).isoformat(timespec="seconds")

    if is_restricted or remaining <= 0 or usage_pct >= 100.0:
        status = "EXHAUSTED"
    elif usage_pct >= 90.0:
        status = "CRITICAL"
    elif usage_pct >= 70.0:
        status = "APPROACHING"
    else:
        status = "NORMAL"

    preset_meta = ACCOUNT_LIMIT_PRESETS.get(atype, ACCOUNT_LIMIT_PRESETS["gmail_free"])
    return {
        "email": clean,
        "account_type": atype,
        "account_label": preset_meta["label"],
        "smtp_host": acct.get("smtp_host") or smtp_host,
        "total_sent": effective_used,
        "messages_sent_24h": messages_sent,
        "recipients_sent_24h": recipients_sent,
        "daily_limit": effective_limit,
        "daily_message_limit": msg_limit,
        "daily_recipient_limit": rcp_limit,
        "remaining": remaining,
        "usage_pct": usage_pct,
        "status": status,
        "is_restricted": is_restricted,
        "restricted_until": acct.get("restricted_until") or "",
        "restriction_reason": acct.get("restriction_reason") or "",
        "next_slot_at": next_slot_at,
        "is_active": bool(acct.get("is_active", 1)),
    }


def can_send(
    sender_email: str,
    recipient_count: int = 1,
    *,
    now_utc: datetime | None = None,
    smtp_host: str = "smtp.gmail.com",
    db_path: Path = lead_store.DB_PATH,
) -> tuple[bool, str, dict[str, Any]]:
    """Thread-safe check whether `sender_email` can accept `recipient_count` right now."""
    with _QUOTA_LOCK:
        st = get_account_quota_status(
            sender_email, now_utc=now_utc, smtp_host=smtp_host, db_path=db_path
        )
        if recipient_count > SMTP_MAX_RECIPIENTS_PER_MSG:
            return (
                False,
                f"Exceeds Gmail's {SMTP_MAX_RECIPIENTS_PER_MSG}-recipient per-message SMTP limit.",
                st,
            )
        if st["status"] == "EXHAUSTED" or st["remaining"] < max(1, recipient_count):
            when = st["next_slot_at"] or "within 24 hours"
            reason = st["restriction_reason"] or "Rolling 24-hour Gmail sending quota exhausted"
            return (
                False,
                f"{reason}. Eligible again after {when}.",
                st,
            )
        return True, "", st


def record_send_result(
    *,
    sender_email: str,
    message_id: str,
    recipient_count: int = 1,
    accepted: bool,
    exc: Exception | None = None,
    now_utc: datetime | None = None,
    smtp_host: str = "smtp.gmail.com",
    db_path: Path = lead_store.DB_PATH,
) -> dict[str, Any]:
    """Record accepted or failed/rejected SMTP attempt; lock account on quota errors."""
    now = _now_utc(now_utc)
    clean = (sender_email or "").strip().lower()
    with _QUOTA_LOCK:
        ensure_account(clean, smtp_host=smtp_host, db_path=db_path)
        if accepted:
            lead_store.record_smtp_send_event(
                sender_email=clean,
                message_id=message_id,
                recipient_count=recipient_count,
                status="accepted",
                sent_at=now.isoformat(timespec="seconds"),
                db_path=db_path,
            )
        else:
            is_quota, code, err_msg = is_quota_smtp_error(exc) if exc else (False, None, "failed")
            ev_status = "rejected" if is_quota else "failed"
            lead_store.record_smtp_send_event(
                sender_email=clean,
                message_id=message_id,
                recipient_count=recipient_count,
                status=ev_status,
                smtp_code=code,
                error_text=err_msg,
                sent_at=now.isoformat(timespec="seconds"),
                db_path=db_path,
            )
            if is_quota:
                window_start = (now - timedelta(hours=24)).isoformat(timespec="seconds")
                events = lead_store.list_smtp_events_since(
                    clean, window_start, status="accepted", db_path=db_path
                )
                oldest = _parse_iso(events[0]["sent_at"]) if events else None
                until_dt = (oldest + timedelta(hours=24)) if oldest else (now + timedelta(hours=24))
                if until_dt <= now:
                    until_dt = now + timedelta(hours=24)
                lead_store.set_account_restriction(
                    clean,
                    restricted_until=until_dt.isoformat(timespec="seconds"),
                    reason=err_msg or "Gmail daily sending limit exceeded",
                    db_path=db_path,
                )
        return get_account_quota_status(clean, now_utc=now, smtp_host=smtp_host, db_path=db_path)


def list_all_quotas(
    default_email: str = "",
    default_host: str = "smtp.gmail.com",
    *,
    now_utc: datetime | None = None,
    db_path: Path = lead_store.DB_PATH,
) -> list[dict[str, Any]]:
    """Return rolling 24h quota status for all configured sending accounts."""
    if default_email:
        ensure_account(default_email, smtp_host=default_host, db_path=db_path)
    accounts = lead_store.list_sending_accounts(db_path=db_path)
    return [
        get_account_quota_status(
            a["email"],
            now_utc=now_utc,
            smtp_host=a.get("smtp_host") or default_host,
            db_path=db_path,
        )
        for a in accounts
        if a.get("is_active", 1)
    ]
