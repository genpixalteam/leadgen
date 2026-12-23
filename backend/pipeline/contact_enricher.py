"""Multi-page website contact & email enricher for GenPixel.

Extracts publicly listed business emails, WhatsApp links, phone numbers, and
website audit signals from homepages, /contact, /about, /footer, and JSON-LD
without fabricating addresses.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import json
import re
import time
from datetime import datetime, timezone
from urllib.parse import unquote, urljoin, urlparse

import requests

from backend.pipeline.india_utils import (
    belongs_to_business_india,
    email_domain,
    is_blocked_tld,
    is_freemail_domain,
    normalize_indian_phone,
    reg_domain,
    site_domain,
)

_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_MAILTO_RE = re.compile(r'mailto:([^"\'?>\s]+)', re.IGNORECASE)
_CFEMAIL_RE = re.compile(r'data-cfemail=["\']([0-9a-fA-F]+)["\']', re.IGNORECASE)
_OBFUSCATED_EMAIL_RE = re.compile(
    r"([A-Za-z0-9._%+\-]+)\s*(?:\[at\]|\(at\)|\{at\}|\s+at\s+)\s*"
    r"([A-Za-z0-9.\-]+)\s*(?:\[dot\]|\(dot\)|\{dot\}|\.)\s*([A-Za-z]{2,})",
    re.IGNORECASE,
)

_WA_LINK_RE = re.compile(
    r"(?:https?://(?:wa\.me/|api\.whatsapp\.com/send\?[^\"'\s]*phone=)|whatsapp://send\?[^\"'\s]*phone=)"
    r"\+?([0-9]{8,15})",
    re.IGNORECASE,
)
_TEL_LINK_RE = re.compile(r'tel:([^"\'?>\s]+)', re.IGNORECASE)

_JUNK_LOCALS = (
    "noreply",
    "no-reply",
    "donotreply",
    "do-not-reply",
    "mailer-daemon",
    "postmaster",
    "bounce",
    "notifications",
    "notification",
    "webmaster",
    "hostmaster",
)
_JUNK_DOMAINS = (
    "sentry.io",
    "sentry-next.wixpress.com",
    "sentry.wixpress.com",
    "wix.com",
    "wixpress.com",
    "squarespace.com",
    "weebly.com",
    "godaddy.com",
    "wordpress.com",
    "webflow.com",
    "duda.co",
    "example.com",
    "example.org",
    "example.net",
    "domain.com",
    "email.com",
    "yourdomain.com",
    "schema.org",
    "w3.org",
    "googleapis.com",
    "gstatic.com",
    "cloudflare.com",
    "jquery.com",
)
_IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".ico")
_IMAGE_TAIL_RE = re.compile(r"@\d+x", re.IGNORECASE)

_PREFERRED_PREFIXES = (
    "info",
    "contact",
    "hello",
    "sales",
    "enquiry",
    "inquiry",
    "support",
    "office",
    "admin",
    "team",
    "care",
    "booking",
    "appointments",
)

_CANDIDATE_PATHS = (
    "contact",
    "contact-us",
    "contactus",
    "about",
    "about-us",
    "aboutus",
    "reach-us",
    "enquiry",
    "team",
    "privacy",
    "privacy-policy",
    "terms",
    "contact.html",
    "about.html",
)

_LINK_RE = re.compile(r"""<a\b[^>]*href=["']([^"'#]+)["'][^>]*>(.*?)</a>""", re.I | re.S)
_CONTACTISH_RE = re.compile(
    r"contact|about|team|reach|enquir|inquir|support|connect|get-in-touch", re.I
)


def decode_cfemail(hex_str: str) -> str:
    """Decode Cloudflare email protection hex string (data-cfemail)."""
    s = (hex_str or "").strip()
    if len(s) < 4 or len(s) % 2 != 0:
        return ""
    try:
        key = int(s[:2], 16)
        chars = [chr(int(s[i : i + 2], 16) ^ key) for i in range(2, len(s), 2)]
        decoded = "".join(chars).strip()
        return decoded if _EMAIL_RE.fullmatch(decoded) else ""
    except ValueError:
        return ""


def deobfuscate_text(raw_html: str) -> str:
    """Decode HTML entities and URL-encoded @ before regex extraction."""
    if not raw_html:
        return ""
    text = html.unescape(raw_html)
    text = text.replace("%40", "@")
    return text


def _is_junk_email(email: str) -> bool:
    e = (email or "").lower().strip().strip(".")
    if "@" not in e:
        return True
    local, _, domain = e.partition("@")
    if not local or not domain or "." not in domain:
        return True
    if _IMAGE_TAIL_RE.search(e) or e.endswith(_IMAGE_EXT) or domain.endswith(_IMAGE_EXT):
        return True
    if any(local == j or local.startswith(j + "+") or local.startswith(j + ".") for j in _JUNK_LOCALS):
        return True
    if any(domain == d or domain.endswith("." + d) for d in _JUNK_DOMAINS):
        return True
    if domain.startswith(("2x", "3x")):
        return True
    return False


def _email_rank(email: str) -> tuple[int, int, str]:
    local = email.lower().partition("@")[0]
    try:
        idx = _PREFERRED_PREFIXES.index(local)
    except ValueError:
        idx = len(_PREFERRED_PREFIXES)
    return (idx, len(email), email.lower())


def extract_json_ld_contacts(raw_html: str) -> dict[str, list[str]]:
    """Extract emails and phones from <script type="application/ld+json">."""
    emails: list[str] = []
    phones: list[str] = []
    if not raw_html:
        return {"emails": emails, "phones": phones}

    scripts = re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        raw_html,
        re.IGNORECASE | re.DOTALL,
    )

    def _walk(obj: object) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                kl = str(k).lower()
                if kl == "email" and isinstance(v, str):
                    emails.append(v.replace("mailto:", "").strip())
                elif kl in ("telephone", "phone") and isinstance(v, str):
                    phones.append(v.strip())
                else:
                    _walk(v)
        elif isinstance(obj, list):
            for item in obj:
                _walk(item)

    for block in scripts:
        try:
            data = json.loads(block.strip())
            _walk(data)
        except Exception:
            continue
    return {"emails": emails, "phones": phones}


def extract_footer_html(raw_html: str) -> str:
    """Return <footer> blocks if present, else tail slice of HTML."""
    if not raw_html:
        return ""
    footers = re.findall(r"<footer\b[^>]*>.*?</footer>", raw_html, re.IGNORECASE | re.DOTALL)
    if footers:
        return "\n".join(footers)
    return raw_html[-max(4000, len(raw_html) // 4) :]


def extract_emails_from_html(raw_html: str, website: str = "") -> list[str]:
    """Extract, validate, filter, and rank business emails from HTML."""
    if not raw_html:
        return []

    candidates: list[str] = []
    # 1. Cloudflare protected emails
    for hex_val in _CFEMAIL_RE.findall(raw_html):
        dec = decode_cfemail(hex_val)
        if dec:
            candidates.append(dec)

    # 2. JSON-LD structured data
    ld = extract_json_ld_contacts(raw_html)
    candidates.extend(ld["emails"])

    # 3. mailto: + footer + full deobfuscated HTML
    unescaped = deobfuscate_text(raw_html)
    footer = deobfuscate_text(extract_footer_html(raw_html))
    for chunk in (footer, unescaped):
        for m in _MAILTO_RE.findall(chunk):
            candidates.append(unquote(m))
        candidates.extend(_EMAIL_RE.findall(chunk))

    # 4. [at] / [dot] obfuscated emails on visible text
    visible = re.sub(r"<[^>]+>", " ", unescaped)
    for local, dom, tld in _OBFUSCATED_EMAIL_RE.findall(visible):
        candidates.append(f"{local}@{dom}.{tld}")

    found: list[str] = []
    seen: set[str] = set()
    for raw in candidates:
        m = _EMAIL_RE.search((raw or "").strip().strip("."))
        if not m:
            continue
        email = m.group(0).lower()
        if email in seen or _is_junk_email(email) or is_blocked_tld(email):
            continue
        seen.add(email)
        found.append(email)

    site_dom = site_domain(website)

    def _rank_key(em: str) -> tuple[int, int, int, str]:
        dom = reg_domain(email_domain(em))
        domain_match = 0 if (site_dom and dom == site_dom) else (1 if is_freemail_domain(em) else 2)
        pref_idx, length, low = _email_rank(em)
        return (domain_match, pref_idx, length, low)

    return sorted(found, key=_rank_key)


def extract_whatsapp_links(raw_html: str) -> list[str]:
    """Extract normalized WhatsApp digits (e.g. '919876543210') from wa.me links."""
    if not raw_html:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for digits in _WA_LINK_RE.findall(raw_html):
        info = normalize_indian_phone("+" + digits)
        wa = info.get("wa_digits") or (digits if 10 <= len(digits) <= 15 else "")
        if wa and wa not in seen:
            seen.add(wa)
            out.append(wa)
    return out


def extract_tel_links(raw_html: str) -> list[str]:
    """Extract phone strings from tel: links and JSON-LD."""
    if not raw_html:
        return []
    raw_phones = _TEL_LINK_RE.findall(raw_html) + extract_json_ld_contacts(raw_html)["phones"]
    out: list[str] = []
    seen: set[str] = set()
    for p in raw_phones:
        info = normalize_indian_phone(unquote(p))
        e164 = info.get("e164")
        if e164 and e164 not in seen:
            seen.add(e164)
            out.append(e164)
    return out


def _host(url: str) -> str:
    u = url if "://" in url else "http://" + url
    return (urlparse(u).hostname or "").lower().removeprefix("www.")


def discover_contact_urls(base_url: str, homepage_html: str, max_pages: int = 5) -> list[str]:
    """Find up to `max_pages` same-host contact/about/team URLs."""
    u = base_url if "://" in base_url else "https://" + base_url
    parsed = urlparse(u)
    root = f"{parsed.scheme}://{parsed.netloc}/"
    base_host = _host(root)
    urls: list[str] = []
    seen: set[str] = set()

    def _add(cand: str) -> None:
        clean = cand.split("#", 1)[0].strip()
        if not clean or clean in seen:
            return
        if _host(clean) != base_host:
            return
        if clean.lower().startswith(("mailto:", "tel:", "javascript:")):
            return
        seen.add(clean)
        urls.append(clean)

    for href, label in _LINK_RE.findall(homepage_html or ""):
        if href.lower().startswith(("mailto:", "tel:", "javascript:")):
            continue
        clean_label = re.sub(r"<[^>]+>", " ", label)
        if _CONTACTISH_RE.search(href) or _CONTACTISH_RE.search(clean_label):
            _add(urljoin(root, href))

    for path in _CANDIDATE_PATHS:
        _add(urljoin(root, path))

    return urls[:max_pages]


def _detect_site_signals(raw_html: str, final_url: str, load_ms: int | None) -> dict:
    low = (raw_html or "")[:60000].lower()
    visible_text = re.sub(r"<[^>]+>", " ", raw_html or "")
    visible_len = len(re.sub(r"\s+", " ", visible_text).strip())

    cf_blocked = any(
        sig in low
        for sig in (
            "cf-browser-verification",
            "just a moment...",
            "attention required! | cloudflare",
            "challenge-platform",
        )
    )
    js_shell = (
        visible_len < 300
        and any(sig in low for sig in ('id="root"', 'id="__next"', 'id="app"', "ng-app"))
    )
    has_enquiry_form = bool(
        re.search(r"<form\b", low)
        and re.search(r"(contact|enquir|inquir|message|email|phone|submit|send)", low)
    )
    has_ecommerce = any(
        sig in low for sig in ("add to cart", "woocommerce", "shopify", "razorpay", "checkout")
    )
    has_booking = any(
        sig in low for sig in ("calendly", "book now", "book appointment", "schedule a call")
    )

    year_match = re.findall(r"(?:©|&copy;|copyright)[^0-9]{0,20}(20\d{2})", low)
    copyright_year = max((int(y) for y in year_match), default=None)

    builder = ""
    for sig, name in (
        ("wix.com", "Wix"),
        ("squarespace", "Squarespace"),
        ("weebly", "Weebly"),
        ("godaddy", "GoDaddy Sites"),
        ("wordpress", "WordPress"),
        ("shopify", "Shopify"),
        ("webflow", "Webflow"),
    ):
        if sig in low:
            builder = name
            break

    return {
        "reachable": True,
        "https": (final_url or "").startswith("https://"),
        "mobile_viewport": 'name="viewport"' in low,
        "load_ms": load_ms,
        "has_enquiry_form": has_enquiry_form,
        "has_ecommerce": has_ecommerce,
        "has_booking": has_booking,
        "copyright_year": copyright_year,
        "builder": builder,
        "needs_js_render": js_shell,
        "cloudflare_blocked": cf_blocked,
    }


def _fetch_html(url: str, timeout: int = 8) -> tuple[str, str, int | None]:
    target = url if url.startswith(("http://", "https://")) else "https://" + url
    t0 = time.time()
    try:
        r = requests.get(
            target,
            headers={"User-Agent": _BROWSER_UA, "Accept": "text/html,application/xhtml+xml"},
            timeout=timeout,
            allow_redirects=True,
        )
        ms = int((time.time() - t0) * 1000)
        if r.status_code < 400 and r.text:
            return r.text, r.url, ms
    except requests.exceptions.SSLError:
        if target.startswith("https://"):
            try:
                r = requests.get(
                    "http://" + target[8:],
                    headers={"User-Agent": _BROWSER_UA},
                    timeout=timeout,
                    allow_redirects=True,
                )
                ms = int((time.time() - t0) * 1000)
                if r.status_code < 400 and r.text:
                    return r.text, r.url, ms
            except Exception:
                pass
    except Exception:
        pass
    return "", "", None


def _verify_mx_status(email: str, website: str = "", *, do_smtp: bool = False) -> tuple[str, str]:
    """Classify email as verified, likely_valid, unverified, or invalid."""
    if _is_junk_email(email) or is_blocked_tld(email):
        return "invalid", "junk or blocked TLD"
    try:
        from leadgen.deliverability import verify_email

        v = verify_email(email, do_smtp=do_smtp)
        if v.status in ("invalid", "undeliverable"):
            return "invalid", v.reason
        if v.status == "deliverable":
            if do_smtp:
                return "verified", v.reason
            site_dom = site_domain(website)
            em_dom = reg_domain(email_domain(email))
            if site_dom and em_dom == site_dom:
                return "likely_valid", f"MX valid & matches {site_dom}"
            if not is_freemail_domain(email):
                return "likely_valid", "MX valid business domain"
            return "unverified", "MX valid (freemail / unconfirmed mailbox)"
        if v.status == "risky":
            return "unverified", v.reason
        return "unverified", v.reason
    except Exception:
        return "unverified", "mx check skipped"


def enrich_lead_contacts(
    lead: dict,
    *,
    timeout: int = 8,
    max_pages: int = 5,
    verify_mx: bool = True,
) -> dict:
    """Enrich a single lead dict with multi-page emails, WhatsApp, phones, and audit."""
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    website = (lead.get("website") or lead.get("Website") or "").strip()
    existing_email = (lead.get("email") or lead.get("Email") or "").strip().lower()

    discovered_emails: list[dict] = []
    seen_emails: set[str] = set()
    whatsapp_links: list[dict] = []
    seen_wa: set[str] = set()
    tel_phones: list[str] = []
    pages_checked = 0
    audit_signals: dict = {
        "reachable": False,
        "https": False,
        "mobile_viewport": False,
        "load_ms": None,
        "has_enquiry_form": False,
        "has_ecommerce": False,
        "has_booking": False,
        "copyright_year": None,
        "builder": "",
        "needs_js_render": False,
        "cloudflare_blocked": False,
    }

    if existing_email:
        if not _is_junk_email(existing_email) and not is_blocked_tld(existing_email):
            st, reason = _verify_mx_status(existing_email, website) if verify_mx else ("unverified", "")
            if st != "invalid":
                seen_emails.add(existing_email)
                discovered_emails.append(
                    {
                        "email": existing_email,
                        "source_url": lead.get("email_source_url") or lead.get("source_url") or website,
                        "discovered_at": now_iso,
                        "verification_status": st,
                        "verification_reason": reason,
                        "is_primary": True,
                    }
                )

    if website:
        home_html, final_url, load_ms = _fetch_html(website, timeout=timeout)
        if home_html:
            pages_checked += 1
            audit_signals = _detect_site_signals(home_html, final_url, load_ms)
            pages = [(final_url or website, home_html)]
            sub_urls = discover_contact_urls(final_url or website, home_html, max_pages=max_pages)
            for u in sub_urls:
                sub_html, sub_final, _ = _fetch_html(u, timeout=timeout)
                if sub_html:
                    pages_checked += 1
                    pages.append((sub_final or u, sub_html))

            for page_url, page_html in pages:
                for em in extract_emails_from_html(page_html, website):
                    if em not in seen_emails:
                        seen_emails.add(em)
                        st, reason = _verify_mx_status(em, website) if verify_mx else ("unverified", "")
                        if st != "invalid":
                            discovered_emails.append(
                                {
                                    "email": em,
                                    "source_url": page_url,
                                    "discovered_at": now_iso,
                                    "verification_status": st,
                                    "verification_reason": reason,
                                    "is_primary": False,
                                }
                            )
                for wa in extract_whatsapp_links(page_html):
                    if wa not in seen_wa:
                        seen_wa.add(wa)
                        whatsapp_links.append(
                            {"number": wa, "source_url": page_url, "status": "website_link"}
                        )
                for ph in extract_tel_links(page_html):
                    if ph not in tel_phones:
                        tel_phones.append(ph)

    # Sort emails by verification quality + business prefix rank
    status_order = {"verified": 0, "likely_valid": 1, "unverified": 2, "invalid": 3}
    discovered_emails.sort(
        key=lambda item: (status_order.get(item["verification_status"], 9), _email_rank(item["email"]))
    )
    for i, item in enumerate(discovered_emails):
        item["is_primary"] = i == 0

    raw_phone = (lead.get("phone") or lead.get("Phone") or "").strip()
    phone_info = normalize_indian_phone(raw_phone or (tel_phones[0] if tel_phones else ""))

    primary_email = discovered_emails[0]["email"] if discovered_emails else ""
    primary_status = discovered_emails[0]["verification_status"] if discovered_emails else ""

    if primary_email:
        contact_status = {
            "verified": "EMAIL_VERIFIED",
            "likely_valid": "EMAIL_LIKELY_VALID",
            "unverified": "EMAIL_UNVERIFIED",
        }.get(primary_status, "EMAIL_UNVERIFIED")
    elif whatsapp_links or phone_info["e164"]:
        contact_status = "EMAIL_NOT_FOUND"
    else:
        contact_status = "NO_CONTACT_INFO"

    return {
        "emails": discovered_emails,
        "primary_email": primary_email,
        "primary_email_status": primary_status,
        "whatsapp_links": whatsapp_links,
        "phone_info": phone_info,
        "tel_phones": tel_phones,
        "audit_signals": audit_signals,
        "pages_checked": pages_checked,
        "contact_status": contact_status,
        "enriched_at": now_iso,
    }


def enrich_leads_batch(
    leads: list[dict],
    *,
    max_workers: int = 8,
    timeout: int = 8,
    max_pages: int = 6,
    verify_mx: bool = True,
) -> list[tuple[dict, dict]]:
    """Enrich multiple leads concurrently, returning list of (lead, enrich_result)."""
    if not leads:
        return []
    workers = max(1, min(int(max_workers), len(leads)))
    results: list[tuple[dict, dict]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        fut_map = {
            pool.submit(
                enrich_lead_contacts,
                lead,
                timeout=timeout,
                max_pages=max_pages,
                verify_mx=verify_mx,
            ): lead
            for lead in leads
        }
        for fut in as_completed(fut_map):
            lead = fut_map[fut]
            try:
                res = fut.result()
            except Exception:
                res = {"emails": [], "primary_email": "", "primary_email_status": "", "contact_status": "EMAIL_NOT_FOUND", "audit_signals": {}, "whatsapp_links": [], "tel_phones": [], "pages_checked": 0}
            results.append((lead, res))
    return results
