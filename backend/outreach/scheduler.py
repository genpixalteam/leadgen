"""Outreach send queue, industry-aware scheduling, and threaded follow-up manager.

Safeguards:
- Send only on configured days (default Mon-Sat) and hours (default 10:00-18:00)
  in the configured timezone (default Asia/Kolkata), avoiding industry busy hours.
- Every email (including follow-ups) requires explicit approval of its final text.
- Any edit to subject/body resets approved = False.
- On startup, overdue queued emails are marked 'overdue' (no catch-up bursts).
- Daily send cap (default 20) + atomic 'sending' state + idempotency key to prevent
  duplicate sends after a crash or restart.
- Dry-run safety: never dispatches real SMTP emails unless live_sending_enabled is True.
"""

from __future__ import annotations

import csv
import json
import threading
import uuid
from datetime import datetime, time, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.outreach import suppression
from backend.outreach.email_composer import compose_followup

ROOT_DIR = Path(__file__).resolve().parents[2]
QUEUE_PATH = ROOT_DIR / "data" / "outreach_queue.json"

_QUEUE_LOCK = threading.Lock()


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime, default_tz: tzinfo = timezone.utc) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=default_tz).astimezone(timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_iso_utc(raw: str, default_tz: tzinfo = timezone.utc) -> datetime:
    text = (raw or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    return _ensure_utc(dt, default_tz=default_tz)


def _resolve_tz(tz_name: str) -> tzinfo:
    name = (tz_name or "Asia/Kolkata").strip()
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        if name.lower() in {"asia/kolkata", "asia/calcutta", "ist"}:
            return timezone(timedelta(hours=5, minutes=30), name="IST")
        return timezone.utc


def _parse_hhmm(val: str) -> tuple[int, int]:
    parts = val.strip().split(":")
    return int(parts[0]), int(parts[1])


def _is_in_busy_window(local_dt: datetime, busy_windows: list[list[str]]) -> bool:
    cur_mins = local_dt.hour * 60 + local_dt.minute
    for window in busy_windows:
        if len(window) != 2:
            continue
        sh, sm = _parse_hhmm(window[0])
        eh, em = _parse_hhmm(window[1])
        start_mins = sh * 60 + sm
        end_mins = eh * 60 + em
        if start_mins <= cur_mins < end_mins:
            return True
    return False


def _window_params(
    industry: str,
    settings: dict[str, Any],
) -> tuple[tzinfo, set[int], int, int, list[list[str]]]:
    tz_name = str(settings.get("timezone") or "Asia/Kolkata")
    tz = _resolve_tz(tz_name)
    raw_days = settings.get("send_days")
    send_days = set(raw_days if raw_days is not None else [0, 1, 2, 3, 4, 5])
    start_hour = int(settings.get("send_start_hour", 10))
    end_hour = int(settings.get("send_end_hour", 18))
    busy_map = settings.get("industry_busy_hours") or {}
    busy_windows = busy_map.get(industry) or busy_map.get("default") or []
    return tz, send_days, start_hour, end_hour, busy_windows


def is_in_send_window(
    dt_utc: datetime,
    *,
    industry: str,
    settings: dict[str, Any],
) -> bool:
    """Return True iff dt_utc is inside send_days, send_start_hour..send_end_hour, and outside busy hours."""
    tz, send_days, start_hour, end_hour, busy_windows = _window_params(industry, settings)
    local = _ensure_utc(dt_utc).astimezone(tz)
    if local.weekday() not in send_days:
        return False
    if not (start_hour <= local.hour < end_hour):
        return False
    return not _is_in_busy_window(local, busy_windows)


def _advance_to_valid_window(
    local: datetime,
    *,
    tz: tzinfo,
    send_days: set[int],
    start_hour: int,
    end_hour: int,
    busy_windows: list[list[str]],
) -> datetime | None:
    for _ in range(14 * 24 * 4):
        if local.weekday() not in send_days or local.hour >= end_hour:
            next_day = (local + timedelta(days=1)).date()
            local = datetime.combine(next_day, time(start_hour, 0), tzinfo=tz)
            continue
        if local.hour < start_hour:
            local = local.replace(hour=start_hour, minute=0, second=0, microsecond=0)
            continue
        cur_mins = local.hour * 60 + local.minute
        jumped_busy = False
        for window in busy_windows:
            if len(window) != 2:
                continue
            sh, sm = _parse_hhmm(window[0])
            eh, em = _parse_hhmm(window[1])
            start_mins = sh * 60 + sm
            end_mins = eh * 60 + em
            if start_mins <= cur_mins < end_mins:
                if eh >= 24:
                    next_day = (local + timedelta(days=1)).date()
                    local = datetime.combine(next_day, time(0, 0), tzinfo=tz)
                else:
                    local = local.replace(hour=eh, minute=em, second=0, microsecond=0)
                jumped_busy = True
                break
        if jumped_busy:
            continue
        return local
    return None


def next_valid_send_time(
    start_utc: datetime,
    *,
    industry: str,
    settings: dict[str, Any],
    slot_offset_minutes: int = 0,
    jitter_seconds: int = 0,
) -> datetime:
    """Find the earliest valid window >= start_utc, then advance offset+jitter within valid windows."""
    tz, send_days, start_hour, end_hour, busy_windows = _window_params(industry, settings)
    base_utc = _ensure_utc(start_utc)
    if not send_days or start_hour >= end_hour:
        return base_utc

    local_start = base_utc.astimezone(tz).replace(microsecond=0)
    cursor = _advance_to_valid_window(
        local_start,
        tz=tz,
        send_days=send_days,
        start_hour=start_hour,
        end_hour=end_hour,
        busy_windows=busy_windows,
    )
    if cursor is None:
        return base_utc

    remaining_secs = max(0, int(slot_offset_minutes) * 60 + int(jitter_seconds))
    hops = 0
    while remaining_secs > 0 and hops < 14 * 24:
        hops += 1
        cursor = _advance_to_valid_window(
            cursor,
            tz=tz,
            send_days=send_days,
            start_hour=start_hour,
            end_hour=end_hour,
            busy_windows=busy_windows,
        )
        if cursor is None:
            break

        cur_sec = cursor.hour * 3600 + cursor.minute * 60 + cursor.second
        next_stop = end_hour * 3600
        for window in busy_windows:
            if len(window) != 2:
                continue
            sh, sm = _parse_hhmm(window[0])
            b_start = sh * 3600 + sm * 60
            if cur_sec < b_start < next_stop:
                next_stop = b_start

        avail = next_stop - cur_sec
        if avail <= 0:
            cursor = cursor + timedelta(seconds=1)
            continue
        step = min(remaining_secs, avail)
        cursor = cursor + timedelta(seconds=step)
        remaining_secs -= step

    if cursor is not None:
        settled = _advance_to_valid_window(
            cursor,
            tz=tz,
            send_days=send_days,
            start_hour=start_hour,
            end_hour=end_hour,
            busy_windows=busy_windows,
        )
        if settled is not None:
            return settled.astimezone(timezone.utc)

    return base_utc


def _is_default_queue(path: Path | None) -> bool:
    return path is None or Path(path).resolve() == QUEUE_PATH.resolve()


def load_queue(path: Path = QUEUE_PATH) -> list[dict[str, Any]]:
    if _is_default_queue(path):
        import lead_store

        return lead_store.load_queue_db()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def save_queue(items: list[dict[str, Any]], path: Path = QUEUE_PATH) -> None:
    if _is_default_queue(path):
        import lead_store

        lead_store.save_queue_db(items)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def reconcile_on_startup(
    path: Path = QUEUE_PATH,
    *,
    now_utc: datetime | None = None,
) -> dict[str, int]:
    """Mark past-due queued items as 'overdue' (no burst) and interrupted 'sending' items for review."""
    now = _ensure_utc(now_utc) if now_utc else _now_utc()
    counts = {"overdue": 0, "interrupted": 0}
    with _QUEUE_LOCK:
        items = load_queue(path)
        changed = False
        for item in items:
            if item.get("status") == "queued":
                sched_raw = item.get("scheduled_at") or ""
                try:
                    sched_dt = _parse_iso_utc(sched_raw, default_tz=timezone.utc)
                except ValueError:
                    continue
                if sched_dt < now:
                    item["status"] = "overdue"
                    item["updated_at"] = now.isoformat()
                    counts["overdue"] += 1
                    changed = True
            elif item.get("status") == "sending":
                item["status"] = "interrupted"
                item["error"] = "Server stopped while sending; verify before resending."
                item["updated_at"] = now.isoformat()
                counts["interrupted"] += 1
                changed = True
        if changed:
            save_queue(items, path)
    return counts


def enqueue_initial_email(
    lead: dict[str, Any],
    *,
    subject: str,
    body: str,
    approved: bool,
    settings: dict[str, Any],
    source_file: str = "",
    path: Path = QUEUE_PATH,
    now_utc: datetime | None = None,
    slot_offset_minutes: int = 0,
    sent_emails: set[str] | None = None,
    allow_unapproved: bool = False,
) -> dict[str, Any]:
    """Queue an initial email for its next valid industry send window."""
    if not approved and not allow_unapproved:
        raise ValueError("Email must be approved before queueing.")
    clean_subj = (subject or "").strip()
    clean_body = (body or "").strip()
    if not clean_subj or not clean_body:
        raise ValueError("Subject and body must not be empty.")
    email_addr = (lead.get("email") or "").strip().lower()
    if not email_addr or "@" not in email_addr:
        raise ValueError("Lead has no valid email address.")
    if suppression.is_suppressed(email_addr):
        raise ValueError(f"{email_addr} is on the Do-Not-Email list.")
    if lead.get("needs_review"):
        raise ValueError("Lead is marked 'Needs review' and cannot be queued.")

    known_sent = (
        {e.strip().lower() for e in sent_emails if e}
        if sent_emails is not None
        else None
    )
    if known_sent is None and path.resolve() == QUEUE_PATH.resolve():
        import mailer

        known_sent = mailer.load_sent_emails()
    if known_sent and email_addr in known_sent:
        raise ValueError(f"{email_addr} already exists in sent_log.csv")

    now = _ensure_utc(now_utc) if now_utc else _now_utc()
    industry = str(lead.get("industry") or "default")
    idempotency_key = f"{email_addr}::initial"

    with _QUEUE_LOCK:
        items = load_queue(path)
        for existing in items:
            ex_key = existing.get("idempotency_key") or ""
            ex_email = (existing.get("email") or "").strip().lower()
            ex_stage = existing.get("stage") or "initial"
            if (
                ex_key == idempotency_key
                or (ex_email == email_addr and ex_stage == "initial")
            ) and existing.get("status") not in {"cancelled", "failed"}:
                raise ValueError(f"Duplicate send prevented: {email_addr} is already queued or sent.")

        sched_dt = next_valid_send_time(
            now,
            industry=industry,
            settings=settings,
            slot_offset_minutes=slot_offset_minutes,
        )
        item = {
            "id": uuid.uuid4().hex[:12],
            "idempotency_key": idempotency_key,
            "stage": "initial",
            "parent_id": "",
            "email": email_addr,
            "business": str(lead.get("business") or ""),
            "short_name": str(lead.get("short_name") or lead.get("business") or ""),
            "category": str(lead.get("category") or ""),
            "industry": industry,
            "city": str(lead.get("city") or ""),
            "tier": str(lead.get("tier") or ""),
            "owner_name": str(lead.get("owner_name") or ""),
            "source_file": source_file,
            "subject": clean_subj,
            "body": clean_body,
            "approved": bool(approved),
            "status": "queued",
            "scheduled_at": sched_dt.isoformat(),
            "message_id": "",
            "thread_message_id": "",
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "sent_at": "",
            "error": "",
        }
        items.append(item)
        save_queue(items, path)
        return item


def update_item_copy(
    item_id: str,
    *,
    subject: str,
    body: str,
    path: Path = QUEUE_PATH,
) -> dict[str, Any]:
    """Edit subject/body of a queued/overdue item; ALWAYS resets approved to False."""
    with _QUEUE_LOCK:
        items = load_queue(path)
        for item in items:
            if item.get("id") == item_id:
                item["subject"] = subject.strip()
                item["body"] = body.strip()
                item["approved"] = False
                item["updated_at"] = _now_utc().isoformat()
                save_queue(items, path)
                return item
    raise KeyError(f"Queue item not found: {item_id}")


def set_item_approval(
    item_id: str,
    *,
    approved: bool,
    path: Path = QUEUE_PATH,
) -> dict[str, Any]:
    """Approve or unapprove a queue item (including follow-ups)."""
    with _QUEUE_LOCK:
        items = load_queue(path)
        for item in items:
            if item.get("id") == item_id:
                item["approved"] = bool(approved)
                item["updated_at"] = _now_utc().isoformat()
                save_queue(items, path)
                return item
    raise KeyError(f"Queue item not found: {item_id}")


def reschedule_item(
    item_id: str,
    *,
    settings: dict[str, Any],
    scheduled_at: str = "",
    path: Path = QUEUE_PATH,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Move an overdue or queued item to a future valid send window."""
    now = _ensure_utc(now_utc) if now_utc else _now_utc()
    tz = _resolve_tz(str(settings.get("timezone") or "Asia/Kolkata"))
    with _QUEUE_LOCK:
        items = load_queue(path)
        for item in items:
            if item.get("id") == item_id:
                if scheduled_at:
                    target = _parse_iso_utc(scheduled_at, default_tz=tz)
                else:
                    target = next_valid_send_time(
                        now,
                        industry=str(item.get("industry") or "default"),
                        settings=settings,
                    )
                item["scheduled_at"] = target.isoformat()
                item["status"] = "queued"
                item["updated_at"] = now.isoformat()
                save_queue(items, path)
                return item
    raise KeyError(f"Queue item not found: {item_id}")


def cancel_item(item_id: str, *, reason: str = "cancelled", path: Path = QUEUE_PATH) -> dict[str, Any]:
    with _QUEUE_LOCK:
        items = load_queue(path)
        for item in items:
            if item.get("id") == item_id:
                item["status"] = "cancelled"
                item["error"] = reason
                item["updated_at"] = _now_utc().isoformat()
                save_queue(items, path)
                return item
    raise KeyError(f"Queue item not found: {item_id}")


def count_sent_today(
    items: list[dict[str, Any]],
    settings: dict[str, Any],
    now_utc: datetime | None = None,
    *,
    sent_log_path: Path | None = None,
) -> int:
    tz = _resolve_tz(str(settings.get("timezone") or "Asia/Kolkata"))
    today_local = _ensure_utc(now_utc or _now_utc()).astimezone(tz).date()
    count = 0
    queue_sends: list[tuple[str, datetime]] = []
    for item in items:
        if item.get("status") == "sent" and item.get("sent_at"):
            try:
                sent_dt = _parse_iso_utc(item["sent_at"], default_tz=tz)
                if sent_dt.astimezone(tz).date() == today_local:
                    count += 1
                    queue_sends.append(((item.get("email") or "").strip().lower(), sent_dt))
            except ValueError:
                continue

    if sent_log_path is not None:
        default_sent_log = ROOT_DIR / "data" / "sent_log.csv"
        if Path(sent_log_path).resolve() == default_sent_log.resolve():
            from backend.storage import lead_store
            sent_rows = lead_store.list_sent_log()
        elif sent_log_path.exists():
            with sent_log_path.open("r", encoding="utf-8", newline="") as f:
                sent_rows = list(csv.DictReader(f))
        else:
            sent_rows = []
        matched_indices: set[int] = set()
        for row in sent_rows:
                status = (row.get("status") or "").strip().lower()
                if status not in {"sent", "ok", "success"}:
                    continue
                ts_raw = (row.get("timestamp") or "").strip()
                if not ts_raw:
                    continue
                try:
                    row_dt = _parse_iso_utc(ts_raw, default_tz=tz)
                except ValueError:
                    continue
                if row_dt.astimezone(tz).date() != today_local:
                    continue
                em = (row.get("email") or "").strip().lower()
                matched = False
                for q_idx, (q_em, q_dt) in enumerate(queue_sends):
                    if q_idx in matched_indices:
                        continue
                    if q_em == em and abs((row_dt - q_dt).total_seconds()) < 120:
                        matched_indices.add(q_idx)
                        matched = True
                        break
                if not matched:
                    count += 1

    return count


def process_due_items(
    *,
    settings: dict[str, Any],
    send_fn: Callable[[dict[str, Any]], str],
    suppression_path: Path = suppression.DO_NOT_EMAIL_PATH,
    path: Path = QUEUE_PATH,
    now_utc: datetime | None = None,
    max_per_tick: int = 1,
    sent_log_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Dispatch due, approved items respecting dry-run, daily cap, send windows, and crash-safe locking."""
    if not settings.get("live_sending_enabled", False):
        return []

    if sent_log_path is None and path.resolve() == QUEUE_PATH.resolve():
        import mailer

        sent_log_path = mailer.SENT_LOG_PATH

    now = _ensure_utc(now_utc) if now_utc else _now_utc()
    tz = _resolve_tz(str(settings.get("timezone") or "Asia/Kolkata"))
    daily_cap = int(settings.get("daily_cap", 20))
    followup_days = int(settings.get("followup_days", 3))
    tick_limit = max(0, int(max_per_tick))
    dispatched: list[dict[str, Any]] = []

    sent_log_emails: set[str] = set()
    if sent_log_path is not None and sent_log_path.exists():
        import mailer

        sent_log_emails = mailer.load_sent_emails(sent_log_path)

    while len(dispatched) < tick_limit:
        candidate_id: str | None = None
        candidate_snapshot: dict[str, Any] = {}
        with _QUEUE_LOCK:
            items = load_queue(path)
            if count_sent_today(items, settings, now, sent_log_path=sent_log_path) >= daily_cap:
                break

            sent_keys = {
                it.get("idempotency_key")
                for it in items
                if it.get("status") in {"sent", "sending"}
            }

            for item in items:
                if item.get("status") != "queued":
                    continue
                if not item.get("approved"):
                    continue
                try:
                    sched = _parse_iso_utc(item.get("scheduled_at") or "", default_tz=tz)
                except ValueError:
                    continue
                if sched > now:
                    continue

                industry = str(item.get("industry") or "default")
                if not is_in_send_window(now, industry=industry, settings=settings):
                    item["scheduled_at"] = next_valid_send_time(
                        now, industry=industry, settings=settings
                    ).isoformat()
                    item["updated_at"] = now.isoformat()
                    save_queue(items, path)
                    continue

                em = (item.get("email") or "").strip().lower()
                if suppression.is_suppressed(em, suppression_path):
                    item["status"] = "cancelled"
                    item["error"] = "Suppressed on Do-Not-Email list"
                    item["updated_at"] = now.isoformat()
                    save_queue(items, path)
                    continue

                if (item.get("stage") or "initial") == "initial" and em in sent_log_emails:
                    item["status"] = "cancelled"
                    item["error"] = "Already recorded in sent_log.csv"
                    item["updated_at"] = now.isoformat()
                    save_queue(items, path)
                    continue

                if item.get("idempotency_key") in sent_keys:
                    item["status"] = "cancelled"
                    item["error"] = "Duplicate idempotency key prevented"
                    item["updated_at"] = now.isoformat()
                    save_queue(items, path)
                    continue

                if not (item.get("subject") or "").strip() or not (item.get("body") or "").strip():
                    item["status"] = "cancelled"
                    item["error"] = "Empty subject or body"
                    item["updated_at"] = now.isoformat()
                    save_queue(items, path)
                    continue

                # Persist 'sending' BEFORE calling SMTP to prevent duplicate sends on crash
                item["status"] = "sending"
                item["updated_at"] = now.isoformat()
                save_queue(items, path)
                candidate_id = item["id"]
                candidate_snapshot = dict(item)
                break

        if not candidate_id:
            break

        try:
            msg_id = send_fn(candidate_snapshot)
            with _QUEUE_LOCK:
                items = load_queue(path)
                sent_item: dict[str, Any] | None = None
                for it in items:
                    if it.get("id") == candidate_id:
                        it["status"] = "sent"
                        it["message_id"] = msg_id
                        it["sent_at"] = now.isoformat()
                        it["updated_at"] = now.isoformat()
                        sent_item = it
                        break

                # Schedule ONE follow-up 3-4 days later (requires user approval!)
                if sent_item and sent_item.get("stage") == "initial":
                    sent_log_emails.add((sent_item.get("email") or "").strip().lower())
                    fu_key = f"{sent_item['email']}::followup::{sent_item['id']}"
                    if not any(x.get("idempotency_key") == fu_key for x in items):
                        fu_subj, fu_body = compose_followup(
                            short_name=sent_item.get("short_name") or sent_item.get("business") or "",
                            owner_name=sent_item.get("owner_name") or "",
                            original_subject=sent_item.get("subject") or "",
                        )
                        fu_sched = next_valid_send_time(
                            now + timedelta(days=followup_days),
                            industry=str(sent_item.get("industry") or "default"),
                            settings=settings,
                        )
                        items.append(
                            {
                                "id": uuid.uuid4().hex[:12],
                                "idempotency_key": fu_key,
                                "stage": "followup",
                                "parent_id": sent_item["id"],
                                "email": sent_item["email"],
                                "business": sent_item["business"],
                                "short_name": sent_item["short_name"],
                                "category": sent_item["category"],
                                "industry": sent_item["industry"],
                                "city": sent_item["city"],
                                "tier": sent_item["tier"],
                                "owner_name": sent_item["owner_name"],
                                "source_file": sent_item["source_file"],
                                "subject": fu_subj,
                                "body": fu_body,
                                "approved": False,  # Follow-up ALSO requires approval!
                                "status": "queued",
                                "scheduled_at": fu_sched.isoformat(),
                                "message_id": "",
                                "thread_message_id": msg_id,
                                "created_at": now.isoformat(),
                                "updated_at": now.isoformat(),
                                "sent_at": "",
                                "error": "",
                            }
                        )
                save_queue(items, path)
                if sent_item:
                    dispatched.append(sent_item)
        except Exception as exc:
            with _QUEUE_LOCK:
                items = load_queue(path)
                for it in items:
                    if it.get("id") == candidate_id:
                        it["status"] = "failed"
                        it["error"] = f"{type(exc).__name__}: {exc}"
                        it["updated_at"] = now.isoformat()
                        break
                save_queue(items, path)

    return dispatched


def apply_reply_events(
    events: list[dict[str, Any]],
    *,
    suppression_path: Path = suppression.DO_NOT_EMAIL_PATH,
    path: Path = QUEUE_PATH,
    sent_emails: set[str] | None = None,
) -> dict[str, int]:
    """Process classified IMAP replies: cancel follow-ups, auto-suppress clear opt-outs & bounces."""
    summary = {"opt_out": 0, "replied": 0, "bounce": 0, "ooo": 0, "ambiguous": 0}
    if not events:
        return summary

    if sent_emails is not None:
        known_sent = {e.strip().lower() for e in sent_emails if e}
    elif path.resolve() == QUEUE_PATH.resolve():
        import mailer

        known_sent = mailer.load_sent_emails()
    else:
        known_sent = set()

    with _QUEUE_LOCK:
        items = load_queue(path)
        changed = False
        for ev in events:
            from_em = (ev.get("from_email") or "").strip().lower()
            kind = ev.get("kind") or "reply"
            if kind == "bounce":
                raw_targets = [
                    str(e).strip().lower()
                    for e in (ev.get("target_emails") or [])
                    if str(e).strip()
                ]
                if (
                    not raw_targets
                    and from_em
                    and not any(h in from_em for h in ("mailer-daemon", "postmaster", "mail-daemon"))
                ):
                    raw_targets = [from_em]
                targets = list(dict.fromkeys(raw_targets))
            else:
                targets = [from_em] if from_em else []

            for target_em in targets:
                if not target_em or "@" not in target_em:
                    continue
                matched = [
                    it
                    for it in items
                    if (it.get("email") or "").strip().lower() == target_em
                ]
                if not matched and target_em not in known_sent:
                    continue

                if kind == "opt_out":
                    suppression.add_suppressed(
                        target_em,
                        reason=str(ev.get("reason") or "opt_out"),
                        source="imap_reply",
                        path=suppression_path,
                    )
                    summary["opt_out"] += 1
                    for it in matched:
                        if it.get("stage") == "followup" and it.get("status") in {"queued", "overdue"}:
                            it["status"] = "cancelled"
                            it["error"] = "Cancelled: recipient opted out"
                            it["updated_at"] = _now_utc().isoformat()
                            changed = True
                elif kind == "bounce":
                    suppression.add_suppressed(
                        target_em,
                        reason="bounce",
                        source="imap_bounce",
                        path=suppression_path,
                    )
                    summary["bounce"] += 1
                    for it in matched:
                        if it.get("stage") == "followup" and it.get("status") in {"queued", "overdue"}:
                            it["status"] = "bounced"
                            it["error"] = str(ev.get("reason") or "Bounce detected")
                            it["updated_at"] = _now_utc().isoformat()
                            changed = True
                elif kind == "ooo":
                    summary["ooo"] += 1
                    for it in matched:
                        if it.get("stage") == "followup" and it.get("status") in {"queued", "overdue"}:
                            it["status"] = "ooo_review"
                            it["error"] = f"Out-of-office reply: {str(ev.get('new_text', ''))[:120]}"
                            it["updated_at"] = _now_utc().isoformat()
                            changed = True
                elif kind == "ambiguous":
                    summary["ambiguous"] += 1
                    for it in matched:
                        if it.get("stage") == "followup" and it.get("status") in {"queued", "overdue"}:
                            it["status"] = "ambiguous_review"
                            it["error"] = f"Ambiguous reply (review): {str(ev.get('new_text', ''))[:120]}"
                            it["updated_at"] = _now_utc().isoformat()
                            changed = True
                else:
                    summary["replied"] += 1
                    for it in matched:
                        if it.get("stage") == "followup" and it.get("status") in {"queued", "overdue"}:
                            it["status"] = "replied"
                            it["error"] = f"Cancelled: recipient replied ({str(ev.get('new_text', ''))[:80]})"
                            it["updated_at"] = _now_utc().isoformat()
                            changed = True

        if changed:
            save_queue(items, path)
    return summary
