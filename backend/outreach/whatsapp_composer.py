"""WhatsApp click-to-chat and personalized intro message builder for GenPixel.

Strictly human-initiated: generates wa.me URLs and prefilled draft messages
for manual review; never sends messages automatically.
"""

from __future__ import annotations

from urllib.parse import quote

from backend.pipeline.india_utils import normalize_indian_phone


def resolve_whatsapp_contact(
    phone: str = "",
    whatsapp_links: list[dict] | None = None,
) -> dict[str, str]:
    """Determine WhatsApp availability without assuming landlines have WhatsApp."""
    if whatsapp_links:
        first = whatsapp_links[0]
        num = str(first.get("number") or "").strip().lstrip("+")
        if num:
            return {
                "whatsapp_number": num,
                "whatsapp_status": "verified_link",
                "whatsapp_source_url": str(first.get("source_url") or ""),
                "phone_e164": f"+{num}",
                "phone_type": "mobile",
            }

    info = normalize_indian_phone(phone)
    if info["wa_digits"]:
        return {
            "whatsapp_number": info["wa_digits"],
            "whatsapp_status": "likely_mobile",
            "whatsapp_source_url": "",
            "phone_e164": info["e164"],
            "phone_type": info["phone_type"],
        }

    return {
        "whatsapp_number": "",
        "whatsapp_status": "unavailable",
        "whatsapp_source_url": "",
        "phone_e164": info["e164"],
        "phone_type": info["phone_type"],
    }


def _service_hook(lead: dict) -> str:
    website = (lead.get("website") or "").strip()
    why = (lead.get("why") or "").lower()
    services = lead.get("recommended_services") or []

    if not website:
        return "creating a clean, mobile-friendly website so local customers can find you on Google"
    if "facebook" in website.lower() or "instagram" in website.lower():
        return "turning your social presence into a fast, dedicated website with online enquiries"
    if "no https" in why or "http" in why or "ssl" in why:
        return "securing and modernizing your website so visitors don't see a 'Not secure' warning"
    if "mobile" in why or "slow" in why or "outdated" in why or "stale" in why:
        return "modernizing your website for faster mobile loading and better customer enquiries"
    if services:
        return f"helping with {services[0].lower()}"
    return "upgrading your website and online enquiry flow"


def build_whatsapp_message(lead: dict, sender_name: str = "GenPixel Team") -> str:
    """Build a concise, polite introductory WhatsApp message for manual review."""
    name = (lead.get("business") or lead.get("name") or "there").strip()
    city = (lead.get("city") or "").strip()
    cat = (lead.get("category") or "").replace("_", " ").strip()

    hook = _service_hook(lead)
    loc_part = f" in {city}" if city else ""
    cat_part = f" ({cat})" if cat else ""

    return (
        f"Hi {name} team, this is {sender_name} from GenPixel (software & web development agency). "
        f"We came across your business{cat_part}{loc_part} and noticed an opportunity around {hook}. "
        f"Would you be open to a quick 5-minute chat or seeing a sample layout we can share?"
    )


def build_whatsapp_url(whatsapp_number: str, message: str) -> str:
    """Build standard wa.me click-to-chat URL."""
    digits = "".join(ch for ch in str(whatsapp_number or "") if ch.isdigit())
    if not digits:
        return ""
    if message:
        return f"https://wa.me/{digits}?text={quote(message, safe='')}"
    return f"https://wa.me/{digits}"
