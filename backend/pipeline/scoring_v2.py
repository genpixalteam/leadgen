"""Transparent 0-100 GenPixel Lead Quality & Opportunity Scoring.

Evaluates businesses on ICP relevance, digital/technical gap, credibility,
and UX audit — deliberately assigning 0 points for simply having an email.
"""

from __future__ import annotations

import re

_HIGH_FIT_CATEGORIES = (
    "clinic",
    "dentist",
    "hospital",
    "diagnostic",
    "pharmacy",
    "salon",
    "beauty",
    "spa",
    "restaurant",
    "cafe",
    "bakery",
    "hotel",
    "resort",
    "real_estate",
    "architect",
    "interior",
    "gym",
    "fitness",
    "yoga",
    "boutique",
    "jewel",
    "fashion",
    "clothing",
    "coaching",
    "academy",
    "institute",
    "school",
    "travel",
    "tour",
    "auto",
    "garage",
    "car",
    "lawyer",
    "legal",
    "accountant",
    "ca",
    "consult",
    "manufacturer",
    "export",
    "logistics",
    "packers",
)

_NON_COMMERCIAL_KEYWORDS = (
    "place_of_worship",
    "temple",
    "mosque",
    "church",
    "cemetery",
    "government",
    "courthouse",
    "police",
    "post_office",
    "public_building",
    "nonprofit",
    "charity",
)

_WEAK_SOCIAL_HOSTS = (
    "facebook.com",
    "fb.com",
    "instagram.com",
    "linktr.ee",
    "linktree.com",
    "business.site",
    "wixsite.com",
    "justdial.com",
    "indiamart.com",
    "sulekha.com",
    "youtube.com",
)

_BOOKING_CATS = ("clinic", "dentist", "salon", "spa", "gym", "fitness", "hotel", "restaurant", "consult")
_ECOMM_CATS = ("boutique", "jewel", "fashion", "clothing", "shop", "store", "bakery", "electronics")
_DIY_BUILDERS = {"Wix", "Weebly", "GoDaddy Sites", "Site123", "Jimdo"}


def _is_weak_social_url(url: str) -> bool:
    u = (url or "").lower()
    return any(h in u for h in _WEAK_SOCIAL_HOSTS)


def score_lead_v2(lead: dict, audit: dict | None = None) -> dict:
    """Compute transparent 0-100 score, breakdown, tier, and recommended services."""
    name = (lead.get("business") or lead.get("name") or "").strip()
    cat = (lead.get("category") or lead.get("category_normalized") or "").lower().replace(" ", "_")
    website = (lead.get("website") or lead.get("Website") or "").strip()
    why = (lead.get("why") or lead.get("Why a lead") or "").lower()
    phone = (lead.get("phone") or lead.get("Phone") or lead.get("phone_e164") or "").strip()
    address = (lead.get("address") or lead.get("city") or "").strip()
    owner = (lead.get("owner_name") or "").strip()

    audit_d = audit if isinstance(audit, dict) else (lead.get("audit") or {})

    # Disqualify non-commercial
    if any(k in cat for k in _NON_COMMERCIAL_KEYWORDS):
        return {
            "quality_score": 0,
            "tier": "C",
            "breakdown": {"icp_relevance": 0, "digital_gap": 0, "credibility": 0, "technical_ux": 0},
            "recommended_services": [],
            "reasons": ["Non-commercial category"],
        }

    reasons: list[str] = []
    services: list[str] = []

    # 1. ICP & Service Relevance (0-25)
    if any(k in cat for k in _HIGH_FIT_CATEGORIES):
        icp_pts = 25
        reasons.append("High-fit commercial SMB category")
    elif cat:
        icp_pts = 16
        reasons.append("Commercial local business")
    else:
        icp_pts = 10

    # 2. Digital Gap & Service Opportunity (0-35)
    gap_pts = 0
    if not website:
        gap_pts = 30
        reasons.append("No website")
        services.extend(["Website Design & Development", "UI/UX Design"])
    elif _is_weak_social_url(website):
        gap_pts = 28
        reasons.append("Social/directory-only presence")
        services.extend(["Website Design & Development", "Custom Web Application"])
    else:
        reachable = audit_d.get("reachable")
        https = audit_d.get("https")
        if reachable is False or "unreachable" in why or "ssl" in why or "broken" in why:
            gap_pts = 32
            reasons.append("Unreachable or broken SSL website")
            services.extend(["Website Redesign & Modernization", "Custom Web Application"])
        elif https is False or "no https" in why or website.lower().startswith("http://"):
            gap_pts = 25
            reasons.append("HTTP-only (Not Secure)")
            services.append("Website Redesign & Modernization")
        elif (audit_d.get("builder") or "") in _DIY_BUILDERS or "diy" in why:
            gap_pts = 20
            reasons.append(f"DIY builder ({audit_d.get('builder') or 'template'})")
            services.append("Custom Web Application")
        else:
            gap_pts = 10

        if audit_d.get("reachable") and not audit_d.get("has_enquiry_form"):
            gap_pts = min(35, gap_pts + 5)
            reasons.append("No online enquiry form detected")
            if "Website Redesign & Modernization" not in services:
                services.append("Website Redesign & Modernization")

        if any(k in cat for k in _BOOKING_CATS) and not audit_d.get("has_booking"):
            gap_pts = min(35, gap_pts + 5)
            services.append("Custom Web / Booking System")
        if any(k in cat for k in _ECOMM_CATS) and not audit_d.get("has_ecommerce"):
            gap_pts = min(35, gap_pts + 5)
            services.append("E-commerce Development")

    # 3. Business Credibility & Activity (0-20)
    cred_pts = 0
    if phone:
        cred_pts += 8
    if address:
        cred_pts += 4
    if website:
        cred_pts += 4
    if owner or name:
        cred_pts += 4 if owner else 2

    # 4. Technical & UX Audit (0-20)
    tech_pts = 0
    if website:
        if audit_d.get("mobile_viewport") is False or "mobile" in why:
            tech_pts += 8
            reasons.append("Not mobile-friendly")
            if "UI/UX Design" not in services:
                services.append("UI/UX Design")
        load_ms = audit_d.get("load_ms")
        if (isinstance(load_ms, (int, float)) and load_ms > 4000) or "slow" in why:
            tech_pts += 6
            reasons.append("Slow page load")
        c_year = audit_d.get("copyright_year")
        if (isinstance(c_year, int) and c_year <= 2023) or "stale" in why or "outdated" in why:
            tech_pts += 6
            reasons.append("Outdated site copyright")
    tech_pts = min(20, tech_pts)

    total = max(0, min(100, icp_pts + gap_pts + cred_pts + tech_pts))
    tier = "A" if total >= 80 else ("B" if total >= 55 else "C")

    # Deduplicate services preserving order
    dedup_services: list[str] = []
    for s in services:
        if s not in dedup_services:
            dedup_services.append(s)
    if not dedup_services:
        dedup_services = ["Website Redesign & Modernization"]

    return {
        "quality_score": total,
        "business_fit_score": total,
        "tier": tier,
        "breakdown": {
            "icp_relevance": icp_pts,
            "digital_gap": gap_pts,
            "credibility": cred_pts,
            "technical_ux": tech_pts,
        },
        "recommended_services": dedup_services,
        "reasons": reasons,
    }


def compute_contactability_score(
    *,
    email: str = "",
    email_status: str = "",
    whatsapp_status: str = "",
    phone_e164: str = "",
) -> int:
    """Compute independent 0-100 Email & Channel Contactability Score."""
    em = (email or "").strip().lower()
    st = (email_status or "").strip().lower()
    pts = 0
    if em and "@" in em:
        if st in ("verified", "deliverable"):
            pts += 55
        elif st in ("likely_valid", "likely valid"):
            pts += 42
        elif st != "invalid":
            pts += 25

        dom = em.rsplit("@", 1)[-1]
        if dom not in ("gmail.com", "yahoo.com", "yahoo.co.in", "hotmail.com", "outlook.com", "rediffmail.com"):
            pts += 15
        else:
            pts += 5

        local = em.split("@", 1)[0]
        if local in ("info", "contact", "hello", "sales", "enquiry", "inquiry", "support", "team"):
            pts += 10

    if whatsapp_status in ("verified_link", "website_link", "likely_mobile"):
        pts += 15
    elif phone_e164:
        pts += 8

    return max(0, min(100, pts))


def compute_outreach_priority(
    *,
    quality_score: int,
    contact_status: str,
    whatsapp_status: str,
    phone_e164: str,
    threshold: int = 55,
) -> str:
    """Assign actionable outreach channel priority."""
    if quality_score < threshold:
        return "LOW_QUALITY"
    if contact_status in ("EMAIL_VERIFIED", "EMAIL_LIKELY_VALID", "EMAIL_UNVERIFIED"):
        return "EMAIL_OUTREACH"
    if whatsapp_status in ("verified_link", "likely_mobile"):
        return "WHATSAPP_OUTREACH"
    if phone_e164:
        return "CALL_OUTREACH"
    return "ENRICH_QUEUE"
