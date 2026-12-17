"""India-focused phone normalization, freemail, and domain matching utilities."""

from __future__ import annotations

import re

INDIAN_FREEMAIL_DOMAINS: frozenset[str] = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "yahoo.co.in",
        "yahoo.in",
        "ymail.com",
        "rediffmail.com",
        "hotmail.com",
        "hotmail.co.in",
        "outlook.com",
        "live.com",
        "live.in",
        "msn.com",
        "icloud.com",
        "me.com",
        "protonmail.com",
        "proton.me",
        "aol.com",
        "zoho.in",
        "gmx.com",
    }
)

BLOCKED_TLDS: tuple[str, ...] = (
    ".gov",
    ".edu",
    ".mil",
    ".gov.in",
    ".nic.in",
    ".ac.in",
    ".edu.in",
)

_SECOND_LEVEL_TLDS: frozenset[str] = frozenset(
    {
        "co.in",
        "ac.in",
        "org.in",
        "net.in",
        "gov.in",
        "edu.in",
        "firm.in",
        "gen.in",
        "ind.in",
        "co.uk",
        "org.uk",
        "com.au",
        "co.nz",
        "com.sg",
    }
)


def reg_domain(host: str) -> str:
    """Return registered domain (preserving 3-label ccTLDs like .co.in)."""
    clean = (host or "").lower().strip().rstrip(".")
    parts = [p for p in clean.split(".") if p]
    if len(parts) >= 3 and ".".join(parts[-2:]) in _SECOND_LEVEL_TLDS:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else clean


def site_domain(url: str) -> str:
    """Extract registered domain from a URL."""
    m = re.match(r"^(?:https?://)?(?:www\.)?([^/:?#]+)", (url or "").strip(), re.I)
    return reg_domain(m.group(1)) if m else ""


def email_domain(email: str) -> str:
    return (email or "").rsplit("@", 1)[-1].strip().lower()


def is_blocked_tld(email: str) -> bool:
    dom = email_domain(email)
    return any(dom.endswith(tld) for tld in BLOCKED_TLDS)


def is_freemail_domain(email_or_domain: str) -> bool:
    dom = email_domain(email_or_domain) if "@" in email_or_domain else email_or_domain.strip().lower()
    return dom in INDIAN_FREEMAIL_DOMAINS


def belongs_to_business_india(email: str, website: str = "") -> tuple[bool, str]:
    """Check if an email plausibly belongs to the business (India-aware).

    Returns (ok, reason).
    """
    e = (email or "").strip().lower()
    if not e or "@" not in e:
        return False, "invalid email"
    if is_blocked_tld(e):
        return False, "blocked TLD (.gov/.edu/.mil/.nic.in)"
    dom = email_domain(e)
    if dom in INDIAN_FREEMAIL_DOMAINS:
        return True, "indian/consumer mailbox provider"
    site = site_domain(website)
    if not site:
        return True, "no website to compare"
    if reg_domain(dom) == site:
        return True, "matches business domain"
    return False, f"wrong organization ({dom} is not {site})"


def normalize_indian_phone(raw: str) -> dict[str, str]:
    """Normalize an Indian (or international) phone number.

    Returns dict with:
      - e164: '+919876543210' (or '' if invalid)
      - phone_type: 'mobile' | 'landline' | 'international' | 'invalid'
      - wa_digits: '919876543210' if Indian mobile (or international mobile), else ''
      - display: formatted string
    """
    s = (raw or "").strip()
    if not s:
        return {"e164": "", "phone_type": "invalid", "wa_digits": "", "display": ""}

    # Take first number if multiple are separated by / , ;
    first = re.split(r"[/,;|\n]+", s)[0].strip()
    has_plus = first.startswith("+")
    digits = re.sub(r"\D", "", first)
    if len(digits) < 7 or len(set(digits)) == 1:
        return {"e164": "", "phone_type": "invalid", "wa_digits": "", "display": ""}

    # Handle explicit non-India international numbers (e.g. +1...)
    if has_plus and not digits.startswith("91"):
        if 8 <= len(digits) <= 15:
            return {
                "e164": f"+{digits}",
                "phone_type": "international",
                "wa_digits": "",
                "display": f"+{digits}",
            }
        return {"e164": "", "phone_type": "invalid", "wa_digits": "", "display": ""}

    # Normalize Indian numbers
    local = digits
    if local.startswith("91") and len(local) == 12:
        local = local[2:]
    elif local.startswith("0") and len(local) == 11:
        local = local[1:]

    if len(local) == 10:
        if local[0] in ("6", "7", "8", "9"):
            e164 = f"+91{local}"
            return {
                "e164": e164,
                "phone_type": "mobile",
                "wa_digits": f"91{local}",
                "display": f"+91 {local[:5]} {local[5:]}",
            }
        # 10-digit STD landline (e.g. 0265-2345678 -> 2652345678)
        e164 = f"+91{local}"
        return {
            "e164": e164,
            "phone_type": "landline",
            "wa_digits": "",
            "display": e164,
        }

    # Short local landline without STD code (7-8 digits)
    if 7 <= len(digits) <= 8:
        return {
            "e164": digits,
            "phone_type": "landline",
            "wa_digits": "",
            "display": digits,
        }

    return {"e164": "", "phone_type": "invalid", "wa_digits": "", "display": ""}
