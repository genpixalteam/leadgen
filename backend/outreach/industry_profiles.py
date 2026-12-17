"""Industry classification and copy/scheduling profiles for any local business."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class IndustryProfile:
    key: str
    label: str
    problem_no_site: str
    problem_site_issue: str
    offer_clause: str
    outcome: str


PROFILES: dict[str, IndustryProfile] = {
    "restaurant": IndustryProfile(
        key="restaurant",
        label="restaurant",
        problem_no_site="diners searching Google can't browse your menu or reserve a table directly",
        problem_site_issue="hungry guests may leave before seeing your menu or booking a table",
        offer_clause="I build fast, mobile-friendly restaurant sites with clear menus and direct table or order links",
        outcome="more table bookings and direct orders",
    ),
    "clinic": IndustryProfile(
        key="clinic",
        label="clinic",
        problem_no_site="patients searching nearby have no direct way to check services or book an appointment",
        problem_site_issue="patients looking for care may struggle to book an appointment from their phone",
        offer_clause="I build clean clinic websites that make services clear and let patients request appointments in seconds",
        outcome="more patient appointments",
    ),
    "salon": IndustryProfile(
        key="salon",
        label="salon",
        problem_no_site="clients looking for treatments can't view your service list or book a slot online",
        problem_site_issue="clients browsing on their phone may drop off before booking a slot",
        offer_clause="I design simple salon websites with clear service menus and easy booking links",
        outcome="more steady bookings",
    ),
    "gym": IndustryProfile(
        key="gym",
        label="gym",
        problem_no_site="people searching nearby can't see your membership plans or book a trial visit",
        problem_site_issue="prospective members on mobile may leave before checking plans or trials",
        offer_clause="I build focused fitness websites that highlight plans and turn visitors into trial sign-ups",
        outcome="more new memberships",
    ),
    "shop": IndustryProfile(
        key="shop",
        label="local shop",
        problem_no_site="nearby shoppers can't preview your products or inquire before visiting",
        problem_site_issue="shoppers on mobile may leave before seeing what you carry or reaching out",
        offer_clause="I create clean storefront websites that showcase your key products and drive direct inquiries",
        outcome="more customer inquiries",
    ),
    "default": IndustryProfile(
        key="default",
        label="local business",
        problem_no_site="local customers searching online have no official page to learn what you offer or inquire",
        problem_site_issue="visitors on their phone may leave before understanding your services or reaching out",
        offer_clause="I build fast, simple websites that turn local searches into direct customer inquiries",
        outcome="more customer inquiries",
    ),
}

_KEYWORD_MAP: list[tuple[tuple[str, ...], str]] = [
    (
        (
            "restaurant",
            "restaurants",
            "cafe",
            "cafes",
            "coffee",
            "bakery",
            "bakeries",
            "pizza",
            "bistro",
            "diner",
            "food",
            "catering",
            "sweet",
            "ice_cream",
            "tea",
            "kitchen",
            "hotel",
            "hotels",
            "bar",
            "pub",
            "beer",
        ),
        "restaurant",
    ),
    (
        (
            "clinic",
            "clinics",
            "hospital",
            "dental",
            "dentist",
            "dentists",
            "doctor",
            "doctors",
            "medical",
            "physio",
            "pharmacy",
            "optician",
            "eye_care",
            "diagnostic",
            "health",
            "vet",
            "veterinary",
        ),
        "clinic",
    ),
    (
        (
            "salon",
            "salons",
            "spa",
            "barber",
            "beauty",
            "hair",
            "nail",
            "makeup",
            "grooming",
            "parlour",
            "parlor",
        ),
        "salon",
    ),
    (
        ("gym", "gyms", "fitness", "yoga", "pilates", "crossfit", "martial", "dance_studio", "sports"),
        "gym",
    ),
    (
        (
            "shop",
            "shops",
            "store",
            "stores",
            "retail",
            "boutique",
            "jewel",
            "jeweler",
            "jewellery",
            "jewelry",
            "apparel",
            "clothing",
            "fashion",
            "furniture",
            "electronics",
            "hardware",
            "florist",
            "book",
            "books",
            "bookstore",
            "gift",
            "gifts",
            "optical",
            "food_and_beverage_store",
            "grocery_store",
            "supermarket",
            "flour_mill",
        ),
        "shop",
    ),
]


def _match_text(text: str) -> IndustryProfile | None:
    joined = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    if not joined:
        return None
    padded = f"_{joined}_"
    for keywords, profile_key in _KEYWORD_MAP:
        if any(f"_{kw}_" in padded for kw in keywords if "_" in kw):
            return PROFILES[profile_key]
    tokens = set(joined.split("_"))
    for keywords, profile_key in _KEYWORD_MAP:
        if any(kw in tokens for kw in keywords if "_" not in kw):
            return PROFILES[profile_key]
    return None


def resolve_industry(raw_category: str, business_name: str = "") -> IndustryProfile:
    """Map any raw category/business name to an IndustryProfile (with safe default)."""
    for candidate in (raw_category, business_name):
        matched = _match_text(candidate)
        if matched is not None:
            return matched
    return PROFILES["default"]
