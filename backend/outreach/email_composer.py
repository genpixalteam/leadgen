"""Cold email copy composer, short-name normalizer, and strict content validator.

Enforces:
- Subject < 45 chars containing business short_name
- Body < 80 words, simple English, max 2 sentences per paragraph
- Verified-only observations (never invents facts; flags 'needs_review' when absent)
- Industry-adapted problem & offer (no Google Maps pitch, no double-asks)
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from backend.outreach.industry_profiles import IndustryProfile, resolve_industry

_LEGAL_SUFFIX_RE = re.compile(
    r",?\s*\b(private\s+limited|pvt\.?\s*ltd\.?|limited|ltd\.?|llp|llc|inc\.?|corp\.?|co\.?)\b\.?",
    re.IGNORECASE,
)

_BANNED_PHRASES = (
    "i came across",
    "while looking at local",
    "hope this email finds you",
    "hope this finds you well",
    "phone number",
    "hours and directions",
    "directions and phone",
    "opening hours",
)

_SMALL_WORDS = {"and", "or", "the", "of", "in", "at", "for", "by", "to", "&"}


@dataclass
class ComposedEmail:
    subject: str
    body: str
    short_name: str
    industry: str
    needs_review: bool
    review_reason: str
    observation: str
    cta: str
    warnings: list[str]
    word_count: int
    subject_length: int


def normalize_business_name(raw_name: str, city: str = "") -> str:
    """Produce a clean, properly capitalized short business name."""
    name = re.sub(r"_+", " ", (raw_name or "").strip())
    name = re.sub(r"\s+", " ", name).strip()
    if not name:
        return "your business"

    # Strip legal suffixes
    short = _LEGAL_SUFFIX_RE.sub("", name).strip(" ,.-")

    # Strip trailing ", City" or " City" if it's redundant
    clean_city = (city or "").strip()
    if clean_city and len(short) > len(clean_city) + 3:
        short = re.sub(rf"(?:,|\s+in|\s+)\s*{re.escape(clean_city)}$", "", short, flags=re.IGNORECASE).strip(" ,.-")

    if not short:
        short = name

    # Fix capitalization word-by-word without destroying intentional CamelCase (e.g. CarePlus)
    words = short.split(" ")
    fixed_words: list[str] = []
    for idx, w in enumerate(words):
        if not w:
            continue
        has_mixed = any(c.islower() for c in w) and any(c.isupper() for c in w)
        if has_mixed and not w.isupper():
            fixed_words.append(w)
        elif w.isupper() and len(w) <= 3 and idx > 0:
            fixed_words.append(w)
        else:
            low = w.lower()
            if idx > 0 and low in _SMALL_WORDS:
                fixed_words.append(low)
            else:
                fixed_words.append(low.capitalize())

    result = " ".join(fixed_words) if fixed_words else short

    # Keep short_name concise for <45 char subjects
    parts = result.split(" ")
    if len(result) > 26 and len(parts) > 3:
        result = " ".join(parts[:3])
    return result


def extract_owner_first_name(raw_owner: str) -> str:
    """Clean and extract the owner's first name if present."""
    owner = re.sub(r"\s+", " ", (raw_owner or "").strip())
    if not owner:
        return ""
    first = owner.split(" ")[0].strip(",.")
    if not first or first.lower() in {"owner", "manager", "admin", "team", "unknown"}:
        return ""
    return first.capitalize() if first.islower() or first.isupper() else first


def _possessive(name: str) -> str:
    return f"{name}'" if (name or "").lower().endswith("s") else f"{name}'s"


def extract_verified_observation(row: dict[str, Any], short_name: str) -> tuple[str, bool, str]:
    """Build one true, verified observation from lead data.

    Returns (observation_sentence, is_no_website_verified, missing_reason).
    Never invents observations. If unverified, returns ("", False, reason).
    """
    website = str(row.get("Website") or row.get("website") or "").strip()
    why = str(row.get("Why a lead") or row.get("why") or "").strip()
    qualify_reason = str(row.get("qualify_reason") or "").strip()
    site_reachable = str(row.get("site_reachable") or "").strip().lower()
    has_https = str(row.get("has_https") or "").strip().lower()
    mobile_friendly = str(row.get("mobile_friendly") or "").strip().lower()
    load_ms_raw = str(row.get("load_ms") or "").strip()
    a11y_issues = str(row.get("a11y_top_issues") or "").strip()
    is_provisional = (
        str(row.get("Confidence") or row.get("confidence") or "").strip().lower() == "provisional"
        or str(row.get("Needs render") or row.get("needs_render") or "").strip().lower() in {"yes", "true", "1"}
    )

    why_low = f"{why} {qualify_reason}".lower()
    poss = _possessive(short_name)

    if not website:
        if "no website" in why_low or "no_website" in why_low or site_reachable == "no_website":
            return f"I noticed {short_name} doesn't have a website listed online yet.", True, ""
        return "", False, "No verified observation (missing website is not verified in lead data)"

    # Website exists — deterministic signals allowed even if provisional
    if site_reachable in {"no", "false", "0", "unreachable"} or (
        not is_provisional and any(k in why_low for k in ("unreachable", "timeout", "down", "404", "500"))
    ):
        return f"I tried opening {poss} website and noticed it didn't load properly.", False, ""

    if has_https in {"no", "false", "0"} or (
        not is_provisional and any(k in why_low for k in ("ssl", "https", "http://", "not secure"))
    ):
        return f"I noticed {poss} website currently shows a 'Not Secure' warning in browsers.", False, ""

    if is_provisional:
        return "", False, "Unconfirmed provisional observation (needs render to confirm)"

    if mobile_friendly in {"no", "false", "0"} or any(k in why_low for k in ("mobile", "viewport", "responsive")):
        return f"I checked {poss} website and noticed the layout is hard to read on mobile phones.", False, ""

    try:
        load_ms = float(load_ms_raw) if load_ms_raw else 0.0
    except ValueError:
        load_ms = 0.0
    if load_ms >= 3500 or any(k in why_low for k in ("slow", "load", "ms", "render")):
        return f"I checked {poss} website and noticed it loads slowly on mobile.", False, ""

    if any(k in why_low for k in ("booking", "appointment", "calendar")):
        return f"I noticed {poss} website doesn't make it easy to book online.", False, ""

    if any(k in why_low for k in ("menu", "order")):
        return f"I noticed {poss} website doesn't give visitors a quick way to view your menu.", False, ""

    if a11y_issues or any(k in why_low for k in ("outdated", "old", "stale", "copyright")):
        return f"I noticed {poss} website looks dated compared to newer local competitors.", False, ""

    return "", False, "No verified observation (website exists with no verified issue in lead data)"


def _count_words(text: str) -> int:
    return len(re.findall(r"\b\S+\b", text or ""))


def _split_sentences(paragraph: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", paragraph.strip())
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    return [p for p in parts if p.strip()]


def build_subject(short_name: str) -> str:
    """Build a subject line strictly under 45 characters containing short_name."""
    candidates = [
        f"Quick idea for {short_name}",
        f"Site idea for {short_name}",
        f"{short_name} website idea",
        f"For {short_name}",
    ]
    for c in candidates:
        if len(c) < 45:
            return c
    # Truncate short_name cleanly if it's unusually long
    prefix = "Quick idea for "
    max_name_len = 44 - len(prefix) - 1
    trimmed = short_name[:max_name_len].rstrip()
    return f"{prefix}{trimmed}"


def validate_email_copy(
    subject: str,
    body: str,
    *,
    full_name: str = "",
    short_name: str = "",
) -> list[str]:
    """Return a list of rule violations for subject and body."""
    errors: list[str] = []
    subj = (subject or "").strip()
    text = (body or "").strip()

    if not subj:
        errors.append("Subject is empty.")
    elif len(subj) >= 45:
        errors.append(f"Subject must be under 45 chars (got {len(subj)}).")

    if short_name and short_name.lower() not in subj.lower():
        errors.append(f"Subject should include short name '{short_name}'.")

    wc = _count_words(text)
    if wc >= 80:
        errors.append(f"Body must be under 80 words (got {wc}).")

    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    for idx, para in enumerate(paragraphs, 1):
        sents = _split_sentences(para)
        if len(sents) > 2:
            errors.append(f"Paragraph {idx} has {len(sents)} sentences (max 2).")

    q_count = text.count("?")
    if q_count != 1:
        errors.append(f"Email must have exactly 1 question CTA (found {q_count}).")

    low = text.lower()
    for phrase in _BANNED_PHRASES:
        if phrase in low:
            errors.append(f"Avoid mail-merge / Google Maps phrase: '{phrase}'.")

    if full_name and short_name and full_name.lower() != short_name.lower():
        if full_name.lower() in low:
            errors.append("Do not repeat the full legal business name in the body.")

    return errors


def compose_email(
    row: dict[str, Any],
    settings: dict[str, Any],
) -> ComposedEmail:
    """Compose a deterministic, fact-only cold email matching all structure & design rules."""
    raw_name = str(row.get("Business") or row.get("name") or "").strip()
    city = str(row.get("City") or row.get("city") or "").strip()
    category = str(row.get("Category") or row.get("category") or "").strip()
    raw_owner = str(row.get("owner_name") or "").strip()

    short_name = normalize_business_name(raw_name, city=city)
    owner_first = extract_owner_first_name(raw_owner)
    profile: IndustryProfile = resolve_industry(category, raw_name)

    observation, is_no_site, missing_reason = extract_verified_observation(row, short_name)
    subject = build_subject(short_name)
    greeting = f"Hi {owner_first}," if owner_first else f"Hi {short_name} team,"
    cta = f"Can I make a sample for {short_name} and send it over?"

    if not observation:
        return ComposedEmail(
            subject=subject,
            body="",
            short_name=short_name,
            industry=profile.key,
            needs_review=True,
            review_reason=missing_reason,
            observation="",
            cta=cta,
            warnings=[missing_reason],
            word_count=0,
            subject_length=len(subject),
        )

    problem = profile.problem_no_site if is_no_site else profile.problem_site_issue
    hook_and_problem = f"{observation} Without that fixed, {problem}."

    custom_service = str(settings.get("service_offered") or "").strip().rstrip(".")
    if custom_service:
        cs_low = custom_service.lower()
        out_low = profile.outcome.lower()
        if (
            out_low in cs_low
            or ("inquir" in cs_low and "inquir" in out_low)
            or ("booking" in cs_low and "booking" in out_low)
        ):
            offer = f"I help local businesses with {custom_service}."
        else:
            offer = f"I help local businesses with {custom_service} for {profile.outcome}."
    else:
        offer = f"{profile.offer_clause}."

    seasonal = str(settings.get("seasonal_line") or "").strip()
    paragraphs = [greeting, hook_and_problem, offer]
    if seasonal:
        candidate_with_seasonal = "\n\n".join([greeting, hook_and_problem, offer, seasonal, cta])
        if _count_words(candidate_with_seasonal) < 80:
            paragraphs.append(seasonal)

    paragraphs.append(cta)
    body = "\n\n".join(paragraphs)

    # If custom service pushed word count >= 80, fall back to concise industry offer
    if _count_words(body) >= 80:
        body = "\n\n".join([greeting, hook_and_problem, f"{profile.offer_clause}.", cta])

    warnings = validate_email_copy(
        subject,
        body,
        full_name=raw_name,
        short_name=short_name,
    )

    return ComposedEmail(
        subject=subject,
        body=body,
        short_name=short_name,
        industry=profile.key,
        needs_review=False,
        review_reason="",
        observation=observation,
        cta=cta,
        warnings=warnings,
        word_count=_count_words(body),
        subject_length=len(subject),
    )


def compose_followup(
    *,
    short_name: str,
    owner_name: str = "",
    original_subject: str = "",
) -> tuple[str, str]:
    """Compose a short, polite 3-4 day follow-up in the same thread."""
    owner_first = extract_owner_first_name(owner_name)
    greeting = f"Hi {owner_first}," if owner_first else f"Hi {short_name} team,"
    body = (
        f"{greeting}\n\n"
        f"Just following up on my note earlier this week.\n\n"
        f"Would you like me to put together a quick sample for {short_name}?"
    )
    base_subj = re.sub(r"^(?:re:\s*)+", "", (original_subject or "").strip(), flags=re.IGNORECASE).strip()
    if not base_subj:
        base_subj = build_subject(short_name)
    for cand in (
        f"Re: {base_subj}",
        f"Re: {build_subject(short_name)}",
        build_subject(short_name),
    ):
        if not validate_email_copy(cand, body, short_name=short_name):
            return cand, body
    return build_subject(short_name), body


def rewrite_with_gemini(
    row: dict[str, Any],
    settings: dict[str, Any],
    *,
    api_key: str,
    model: str = "gemini-3.5-flash-lite",
) -> tuple[ComposedEmail, bool, str]:
    """Optionally rewrite deterministic draft with Gemini, enforcing the exact same validator."""
    base = compose_email(row, settings)
    if base.needs_review or not api_key:
        err = base.review_reason if base.needs_review else "GEMINI_API_KEY not set"
        return base, False, err

    import requests

    raw_name = str(row.get("Business") or row.get("name") or "").strip()
    profile = resolve_industry(str(row.get("Category") or row.get("category") or ""), raw_name)
    owner_first = extract_owner_first_name(str(row.get("owner_name") or ""))
    greeting = f"Hi {owner_first}," if owner_first else f"Hi {base.short_name} team,"

    custom_service = str(settings.get("service_offered") or "").strip().rstrip(".")
    service_rule = f"- Offer / service: '{custom_service}'.\n" if custom_service else ""

    prompt = (
        "Rewrite this cold email to sound natural and personal. Strict rules:\n"
        f"- Subject MUST be under 45 characters and include '{base.short_name}'.\n"
        f"- Start with exact greeting: '{greeting}'\n"
        f"- Use ONLY this verified observation: '{base.observation}'\n"
        f"{service_rule}"
        f"- Industry outcome: '{profile.outcome}'. Do NOT mention phone numbers, hours, or directions.\n"
        "- Do NOT invent ratings, reviews, or new facts.\n"
        "- Body MUST be under 80 words total, max 2 sentences per paragraph.\n"
        f"- End with ONE yes/no question on its own line, like: '{base.cta}'\n"
        "- Plain text only, no emojis, no signature.\n"
        'Return ONLY JSON: {"subject": "...", "body": "..."}'
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"},
    }
    try:
        resp = requests.post(url, json=payload, timeout=25)
        resp.raise_for_status()
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
            parsed = parsed[0]
        if not isinstance(parsed, dict):
            return base, False, "Gemini output was not a JSON object"
        subj = str(parsed.get("subject") or "").strip()
        body = str(parsed.get("body") or "").strip()
        errors = validate_email_copy(subj, body, full_name=raw_name, short_name=base.short_name)
        if errors:
            return base, False, f"Gemini output rejected by validator: {'; '.join(errors)}"
        rewritten = ComposedEmail(
            subject=subj,
            body=body,
            short_name=base.short_name,
            industry=base.industry,
            needs_review=False,
            review_reason="",
            observation=base.observation,
            cta=body.split("\n\n")[-1].strip(),
            warnings=[],
            word_count=_count_words(body),
            subject_length=len(subj),
        )
        return rewritten, True, ""
    except Exception as exc:
        return base, False, f"{type(exc).__name__}: {exc}"
