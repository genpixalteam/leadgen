"""Reply parser, quote/signature stripper, and Gmail IMAP reply detector.

Safeguards:
- Strips quoted text, reply headers, signatures, and our own opt-out footer first.
- Auto-suppresses ONLY when the entire new reply is a clear opt-out
  ('no', 'stop', 'unsubscribe', 'not interested').
- Flags ambiguous replies for manual review without auto-suppressing.
- Handles bounces and out-of-office (OOO) replies separately.
"""

from __future__ import annotations

import email
import html
import imaplib
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.utils import parseaddr
from typing import Any

CLEAR_OPT_OUTS = {
    "no",
    "stop",
    "unsubscribe",
    "not interested",
    "no thanks",
    "no thank you",
    "please unsubscribe",
    "remove me",
    "stop emailing me",
    "do not email",
}

_AMBIGUOUS_OPT_OUT_HINTS = (
    "no,",
    "no ",
    "stop ",
    "unsubscribe",
    "not interested",
    "remove me",
    "don't email",
    "do not email",
    "take me off",
)

_BOUNCE_SENDER_HINTS = ("mailer-daemon", "postmaster", "mail-daemon")
_BOUNCE_TEXT_HINTS = (
    "delivery status notification",
    "undeliverable",
    "mail delivery failed",
    "delivery has failed",
    "returned mail",
    "address not found",
    "550 5.1.1",
    "550-5.1.1",
    "user unknown",
)

_OOO_HINTS = (
    "out of office",
    "automatic reply",
    "auto-reply",
    "autoreply",
    "away from the office",
    "away from my desk",
    "on vacation",
    "limited access to email",
    "currently out of the office",
)

_QUOTE_CUTOFF_RES = [
    re.compile(r"^On\s+.+\s+wrote:\s*$", re.IGNORECASE),
    re.compile(r"^-{2,}\s*Original Message\s*-{2,}\s*$", re.IGNORECASE),
    re.compile(r"^_{5,}\s*$"),
    re.compile(r"^From:\s+.+$", re.IGNORECASE),
    re.compile(r"^--\s*$"),
    re.compile(r"^Sent from my\s+(iPhone|iPad|Android|Galaxy|Pixel|Mobile)", re.IGNORECASE),
    re.compile(r"^Get Outlook for (Android|iOS)\b", re.IGNORECASE),
    re.compile(r"^Sent from Yahoo Mail\b", re.IGNORECASE),
]

_OUR_OPT_OUT_RE = re.compile(
    r'not for you\?\s*reply\s*["\']?no["\']?\s*and\s*i\s*won\'t\s*email\s*again\.?',
    re.IGNORECASE,
)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_IMAP_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_TRANSPORT_ERRORS = (TimeoutError, OSError, imaplib.IMAP4.abort)
_UID_RE = re.compile(rb"\bUID\s+(\d+)", re.IGNORECASE)
_RFC822_SIZE_RE = re.compile(rb"\bRFC822\.SIZE\s+(\d+)", re.IGNORECASE)


@dataclass
class ReplyClassification:
    kind: str  # "opt_out" | "bounce" | "ooo" | "ambiguous" | "reply"
    new_text: str
    reason: str


def strip_quoted_and_signature(body: str) -> str:
    """Return only the newly written reply text, stripping quotes and signatures."""
    if not body:
        return ""
    text = body.replace("\r\n", "\n").replace("\r", "\n")
    text = _OUR_OPT_OUT_RE.sub("", text)

    raw_lines = text.split("\n")
    lines: list[str] = []
    idx = 0
    while idx < len(raw_lines):
        cur = raw_lines[idx]
        if re.match(r"^\s*On\s+\S", cur, re.IGNORECASE) and not re.search(
            r"\bwrote:\s*$", cur, re.IGNORECASE
        ):
            collapsed = False
            for span in (1, 2):
                if idx + span < len(raw_lines) and all(
                    raw_lines[j].strip() for j in range(idx, idx + span + 1)
                ):
                    candidate = " ".join(
                        raw_lines[j].strip() for j in range(idx, idx + span + 1)
                    )
                    if re.match(r"^On\s+.+\s+wrote:\s*$", candidate, re.IGNORECASE):
                        lines.append(candidate)
                        idx += span + 1
                        collapsed = True
                        break
            if collapsed:
                continue
        lines.append(cur)
        idx += 1

    kept_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if any(pat.match(stripped) for pat in _QUOTE_CUTOFF_RES):
            break
        if stripped.startswith(">"):
            continue
        kept_lines.append(line)

    cleaned = "\n".join(kept_lines).strip()
    return cleaned


def _normalize_for_opt_out(text: str) -> str:
    low = re.sub(r"\s+", " ", (text or "").strip().lower())
    return low.strip(" .,!?:;\"'")


def classify_reply(
    *,
    subject: str = "",
    body: str = "",
    from_email: str = "",
) -> ReplyClassification:
    """Classify an incoming email into opt_out, bounce, ooo, ambiguous, or reply."""
    sender_low = (from_email or "").strip().lower()
    subj_low = (subject or "").strip().lower()
    raw_low = (body or "").strip().lower()
    combined_low = f"{subj_low}\n{raw_low}"

    if any(h in sender_low for h in _BOUNCE_SENDER_HINTS) or any(
        h in combined_low for h in _BOUNCE_TEXT_HINTS
    ):
        return ReplyClassification(
            kind="bounce",
            new_text=strip_quoted_and_signature(body),
            reason="Delivery failure / bounce detected",
        )

    new_text = strip_quoted_and_signature(body)
    new_low = new_text.lower()

    if any(h in subj_low for h in _OOO_HINTS) or any(h in new_low for h in _OOO_HINTS):
        return ReplyClassification(
            kind="ooo",
            new_text=new_text,
            reason="Out-of-office / automatic reply detected",
        )

    normalized = _normalize_for_opt_out(new_text)
    if normalized in CLEAR_OPT_OUTS:
        return ReplyClassification(
            kind="opt_out",
            new_text=new_text,
            reason=f"Exact opt-out reply: '{normalized}'",
        )

    if not normalized:
        return ReplyClassification(
            kind="ambiguous",
            new_text=new_text,
            reason="Empty reply body after stripping quotes",
        )

    if any(hint in normalized for hint in _AMBIGUOUS_OPT_OUT_HINTS):
        return ReplyClassification(
            kind="ambiguous",
            new_text=new_text,
            reason="Contains opt-out phrase with extra context; needs manual review",
        )

    return ReplyClassification(
        kind="reply",
        new_text=new_text,
        reason="Active reply received",
    )


def _safe_decode(data: bytes, charset: str | None) -> str:
    enc = (charset or "").strip() or "utf-8"
    try:
        return data.decode(enc, errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def _decode_mime_header(val: str | None) -> str:
    if not val:
        return ""
    parts: list[str] = []
    for chunk, enc in decode_header(val):
        if isinstance(chunk, bytes):
            parts.append(_safe_decode(chunk, enc))
        else:
            parts.append(str(chunk))
    return "".join(parts)


def _html_to_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    text = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", " ", raw_html)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|tr|h[1-6]|blockquote)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.replace("\r\n", "\n").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _extract_plain_body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        html_fallback = ""
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "")
            if "attachment" in disp.lower():
                continue
            if ctype == "text/plain":
                payload = part.get_payload(decode=True)
                if payload is not None:
                    text = _safe_decode(payload, part.get_content_charset())
                    if text.strip():
                        return text
            elif ctype == "text/html" and not html_fallback:
                payload = part.get_payload(decode=True)
                if payload is not None:
                    html_fallback = _html_to_text(_safe_decode(payload, part.get_content_charset()))
        return html_fallback

    payload = msg.get_payload(decode=True)
    if payload is None:
        raw = msg.get_payload()
        if isinstance(raw, str):
            return _html_to_text(raw) if msg.get_content_type() == "text/html" else raw
        return ""
    decoded = _safe_decode(payload, msg.get_content_charset())
    if msg.get_content_type() == "text/html":
        return _html_to_text(decoded)
    return decoded


def _is_ignored_bounce_email(addr: str, own_low: str) -> bool:
    em = (addr or "").strip().lower()
    if not em or "@" not in em:
        return True
    if own_low and em == own_low:
        return True
    return any(h in em for h in _BOUNCE_SENDER_HINTS)


def extract_bounce_recipients(
    msg: email.message.Message,
    body: str = "",
    own_addr: str = "",
) -> list[str]:
    """Extract unique lowercased bounced recipient addresses from DSN headers/parts or body."""
    own_low = (own_addr or "").strip().lower()
    found: list[str] = []
    seen: set[str] = set()

    def _collect(text: str) -> None:
        for match in _EMAIL_RE.findall(text or ""):
            em = match.strip().lower()
            if em not in seen and not _is_ignored_bounce_email(em, own_low):
                seen.add(em)
                found.append(em)

    # 1) X-Failed-Recipients header(s)
    for val in msg.get_all("X-Failed-Recipients", []):
        _collect(str(val))

    # 2) message/delivery-status (Final-Recipient / Original-Recipient) & 3) message/rfc822 (To/Delivered-To/X-Original-To)
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype == "message/delivery-status":
            payload = part.get_payload()
            if isinstance(payload, list):
                for sub in payload:
                    if hasattr(sub, "get_all"):
                        for hdr in ("Final-Recipient", "Original-Recipient"):
                            for val in sub.get_all(hdr, []):
                                _collect(str(val))
                    else:
                        for ln in str(sub).splitlines():
                            if re.match(r"^(?:Final|Original)-Recipient:", ln, re.IGNORECASE):
                                _collect(ln)
            elif payload is not None:
                raw_text = (
                    payload.decode("utf-8", errors="replace")
                    if isinstance(payload, (bytes, bytearray))
                    else str(payload)
                )
                for ln in raw_text.splitlines():
                    if re.match(r"^(?:Final|Original)-Recipient:", ln, re.IGNORECASE):
                        _collect(ln)
        elif ctype == "message/rfc822":
            payload = part.get_payload()
            inner_msgs: list[email.message.Message] = []
            if isinstance(payload, list):
                inner_msgs = [m for m in payload if hasattr(m, "get_all")]
            elif isinstance(payload, (bytes, bytearray)):
                inner_msgs = [email.message_from_bytes(payload)]
            elif isinstance(payload, str):
                inner_msgs = [email.message_from_string(payload)]
            for inner in inner_msgs:
                for hdr in ("To", "Delivered-To", "X-Original-To"):
                    for val in inner.get_all(hdr, []):
                        _collect(str(val))

    # 4) Fallback to body emails only when structured DSN headers yielded nothing
    if not found and body:
        _collect(body)

    return found


def _close_client(client: Any, *, force: bool = False) -> None:
    if client is None:
        return
    if not force:
        logout_fn = getattr(client, "logout", None)
        if callable(logout_fn):
            try:
                logout_fn()
                return
            except Exception:
                pass
    shutdown_fn = getattr(client, "shutdown", None)
    if callable(shutdown_fn):
        try:
            shutdown_fn()
            return
        except Exception:
            pass
    sock = getattr(client, "sock", None)
    if sock is not None:
        try:
            sock.close()
        except Exception:
            pass


def _extract_raw_bytes(msg_data: Any) -> bytes | None:
    for item in msg_data or ():
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
            return bytes(item[1])
    return None


def _parse_rfc822_sizes(msg_data: Any) -> dict[bytes, int]:
    size_by_id: dict[bytes, int] = {}
    for item in msg_data or ():
        if isinstance(item, (bytes, bytearray)):
            meta = bytes(item)
        elif isinstance(item, tuple) and item and isinstance(item[0], (bytes, bytearray)):
            meta = bytes(item[0])
        else:
            continue
        uid_match = _UID_RE.search(meta)
        size_match = _RFC822_SIZE_RE.search(meta)
        if uid_match and size_match:
            size_by_id[uid_match.group(1)] = int(size_match.group(1))
    return size_by_id


def _assemble_header_snippet(msg_data: Any) -> bytes | None:
    header_bytes: bytes | None = None
    text_bytes: bytes | None = None
    for item in msg_data or ():
        if not (isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray))):
            continue
        meta = bytes(item[0]).upper() if isinstance(item[0], (bytes, bytearray)) else b""
        payload = bytes(item[1])
        if b"HEADER" in meta and header_bytes is None:
            header_bytes = payload
        elif b"TEXT" in meta and text_bytes is None:
            text_bytes = payload

    if header_bytes is not None and text_bytes is not None:
        sep = b"" if header_bytes.endswith((b"\r\n\r\n", b"\n\n")) else b"\r\n\r\n"
        return header_bytes + sep + text_bytes
    if header_bytes is not None:
        return header_bytes
    if text_bytes is not None:
        return text_bytes
    return None


def fetch_recent_replies(
    *,
    gmail_user: str,
    gmail_app_password: str,
    limit: int = 50,
    imap_client: Any = None,
    folders: tuple[str, ...] = ("INBOX", "[Gmail]/Spam"),
    since_days: int = 14,
    timeout: float = 30.0,
    max_message_bytes: int = 1_048_576,
) -> list[dict[str, Any]]:
    """Fetch recent inbox/spam messages via Gmail IMAP and classify them."""
    if imap_client is None and (
        not gmail_user
        or not gmail_app_password
        or "your.name@" in gmail_user.lower()
        or "xxxx" in gmail_app_password.lower()
    ):
        return []

    owns_client = imap_client is None
    client: Any = imap_client
    results: list[dict[str, Any]] = []
    folders_succeeded = 0
    last_transport_err: Exception | None = None
    since_dt = datetime.now(timezone.utc) - timedelta(days=max(1, int(since_days)))
    since_str = f"{since_dt.day:02d}-{_IMAP_MONTHS[since_dt.month - 1]}-{since_dt.year}"

    try:
        for folder in folders:
            if not folder:
                continue

            if client is None and owns_client:
                try:
                    client = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=timeout)
                    client.login(gmail_user, gmail_app_password.replace(" ", ""))
                except _TRANSPORT_ERRORS as exc:
                    print(
                        f"[IMAP WARN] connect/login ({folder}) failed: {type(exc).__name__}: {exc}",
                        file=sys.stderr,
                    )
                    last_transport_err = exc
                    _close_client(client, force=True)
                    client = None
                    continue

            use_uid = callable(getattr(client, "uid", None))
            mailbox = (
                f'"{folder}"'
                if folder.upper() != "INBOX"
                and any(ch in folder for ch in " []")
                and not (folder.startswith('"') and folder.endswith('"'))
                else folder
            )
            try:
                sel_status, _ = client.select(mailbox, readonly=True)
            except _TRANSPORT_ERRORS as exc:
                print(
                    f"[IMAP WARN] select({mailbox}) failed: {type(exc).__name__}: {exc}",
                    file=sys.stderr,
                )
                last_transport_err = exc
                if owns_client:
                    _close_client(client, force=True)
                    client = None
                continue
            except imaplib.IMAP4.error:
                continue
            if sel_status != "OK":
                continue

            status, data = "NO", None
            search_transport_failed = False
            try:
                if use_uid:
                    status, data = client.uid("SEARCH", None, "SINCE", since_str)
                else:
                    status, data = client.search(None, "SINCE", since_str)
            except _TRANSPORT_ERRORS as exc:
                print(
                    f"[IMAP WARN] search SINCE ({mailbox}) failed: {type(exc).__name__}: {exc}",
                    file=sys.stderr,
                )
                last_transport_err = exc
                if owns_client:
                    _close_client(client, force=True)
                    client = None
                search_transport_failed = True
            except imaplib.IMAP4.error:
                status, data = "NO", None
            if search_transport_failed:
                continue

            if status != "OK":
                try:
                    if use_uid:
                        status, data = client.uid("SEARCH", None, "ALL")
                    else:
                        status, data = client.search(None, "ALL")
                except _TRANSPORT_ERRORS as exc:
                    print(
                        f"[IMAP WARN] search ALL ({mailbox}) failed: {type(exc).__name__}: {exc}",
                        file=sys.stderr,
                    )
                    last_transport_err = exc
                    if owns_client:
                        _close_client(client, force=True)
                        client = None
                    continue
                except imaplib.IMAP4.error:
                    continue
            if status != "OK":
                continue

            folders_succeeded += 1
            if not data or not data[0]:
                continue

            msg_ids = data[0].split()[-max(1, int(limit)) :]
            size_by_id: dict[bytes, int] = {}
            if use_uid and msg_ids:
                try:
                    st_sz, sz_data = client.uid("FETCH", b",".join(msg_ids), "(RFC822.SIZE)")
                    if st_sz == "OK" and sz_data:
                        size_by_id = _parse_rfc822_sizes(sz_data)
                except _TRANSPORT_ERRORS as exc:
                    print(
                        f"[IMAP WARN] size fetch ({mailbox}) failed: {type(exc).__name__}: {exc}",
                        file=sys.stderr,
                    )
                    last_transport_err = exc
                    if owns_client:
                        _close_client(client, force=True)
                        client = None
                    continue
                except imaplib.IMAP4.error:
                    size_by_id = {}

            for mid in reversed(msg_ids):
                raw_bytes: bytes | None = None
                is_oversized = (
                    use_uid
                    and max_message_bytes > 0
                    and size_by_id.get(mid, 0) > max_message_bytes
                )
                try:
                    if is_oversized:
                        try:
                            st, msg_data = client.uid(
                                "FETCH", mid, "(BODY.PEEK[HEADER] BODY.PEEK[TEXT]<0.16384>)"
                            )
                            if st == "OK" and msg_data:
                                raw_bytes = _assemble_header_snippet(msg_data)
                        except imaplib.IMAP4.error:
                            raw_bytes = None
                        if not raw_bytes:
                            st, msg_data = client.uid("FETCH", mid, "(BODY.PEEK[HEADER])")
                            if st == "OK" and msg_data:
                                raw_bytes = _assemble_header_snippet(msg_data) or _extract_raw_bytes(
                                    msg_data
                                )
                    elif use_uid:
                        st, msg_data = client.uid("FETCH", mid, "(BODY.PEEK[])")
                        if st == "OK" and msg_data:
                            raw_bytes = _extract_raw_bytes(msg_data)
                    else:
                        st, msg_data = client.fetch(mid, "(RFC822)")
                        if st == "OK" and msg_data:
                            raw_bytes = _extract_raw_bytes(msg_data)
                except _TRANSPORT_ERRORS as exc:
                    print(
                        f"[IMAP WARN] fetch {mid!r} ({mailbox}) failed: {type(exc).__name__}: {exc}",
                        file=sys.stderr,
                    )
                    last_transport_err = exc
                    if owns_client:
                        _close_client(client, force=True)
                        client = None
                    break
                except imaplib.IMAP4.error as exc:
                    print(
                        f"[IMAP WARN] fetch {mid!r} ({mailbox}) error: {exc}",
                        file=sys.stderr,
                    )
                    continue

                if not raw_bytes:
                    continue

                try:
                    parsed = email.message_from_bytes(raw_bytes)
                    _, from_addr = parseaddr(parsed.get("From") or "")
                    subject = _decode_mime_header(parsed.get("Subject"))
                    in_reply_to = (parsed.get("In-Reply-To") or "").strip()
                    references = (parsed.get("References") or "").strip()
                    body = _extract_plain_body(parsed)
                    classified = classify_reply(subject=subject, body=body, from_email=from_addr)
                    target_emails = (
                        extract_bounce_recipients(parsed, body=body, own_addr=gmail_user)
                        if classified.kind == "bounce"
                        else []
                    )
                    results.append(
                        {
                            "from_email": from_addr.strip().lower(),
                            "target_emails": target_emails,
                            "subject": subject,
                            "in_reply_to": in_reply_to,
                            "references": references,
                            "kind": classified.kind,
                            "new_text": classified.new_text,
                            "reason": classified.reason,
                        }
                    )
                except Exception as exc:
                    print(
                        f"[IMAP WARN] parse/classify {mid!r} ({mailbox}) failed: {type(exc).__name__}: {exc}",
                        file=sys.stderr,
                    )
                    continue
    finally:
        if owns_client and client is not None:
            _close_client(client, force=False)

    if folders_succeeded == 0 and not results and last_transport_err is not None:
        raise last_transport_err
    return results
