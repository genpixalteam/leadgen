"""Centralized studio, visual, and sending settings for D:\\leadgen.

Non-secret settings live in data/settings.json so they can be edited in one place
(via the Settings tab or API). SMTP/API credentials remain in .env.
"""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"
SETTINGS_PATH = DATA_DIR / "settings.json"
ENV_PATH = ROOT_DIR / ".env"

DEFAULT_INDUSTRY_BUSY_HOURS: dict[str, list[list[str]]] = {
    "restaurant": [["12:00", "14:30"], ["19:00", "22:00"]],
    "clinic": [["09:30", "13:00"], ["17:00", "20:30"]],
    "salon": [["11:00", "14:00"], ["17:00", "20:00"]],
    "gym": [["06:00", "10:00"], ["17:30", "21:00"]],
    "shop": [["11:00", "13:30"], ["17:30", "20:30"]],
    "default": [["12:00", "14:00"]],
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "sender_name": "Your Name",
    "company": "Genpixel",
    "sender_email": "",
    "whatsapp_number": "",
    "portfolio_link": "https://genpixelteam.in/",
    "service_offered": "a clean, mobile-friendly website",
    "seasonal_line": "",
    "show_logo": True,
    "include_links_in_signature": True,
    "include_opt_out_line": True,
    "colors": {
        "text": "#1F2937",
        "secondary": "#4B5563",
        "link": "#047857",
        "background": "#FFFFFF",
    },
    "timezone": "Asia/Kolkata",
    "send_days": [0, 1, 2, 3, 4, 5],  # Monday (0) through Saturday (5)
    "send_start_hour": 10,
    "send_end_hour": 18,
    "daily_cap": 15,
    "followup_days": 3,
    "industry_busy_hours": DEFAULT_INDUSTRY_BUSY_HOURS,
    "live_sending_enabled": False,  # Safe dry-run by default
}


def load_env_values(env_path: Path = ENV_PATH) -> dict[str, str]:
    """Read key=value pairs from .env plus os.environ."""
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


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        elif v is not None:
            out[k] = v
    return out


def _is_default_settings_path(settings_path: Path) -> bool:
    try:
        return Path(settings_path).resolve() == SETTINGS_PATH.resolve()
    except Exception:
        return False


def load_settings(
    settings_path: Path = SETTINGS_PATH,
    env_path: Path = ENV_PATH,
) -> dict[str, Any]:
    """Load settings from defaults -> .env fallbacks -> PostgreSQL (or data/settings.json)."""
    env = load_env_values(env_path)
    cfg = deepcopy(DEFAULT_SETTINGS)

    if env.get("SENDER_NAME"):
        cfg["sender_name"] = env["SENDER_NAME"]
    if env.get("SENDER_BRAND"):
        cfg["company"] = env["SENDER_BRAND"]
    if env.get("REPLY_TO") or env.get("GMAIL_USER"):
        cfg["sender_email"] = env.get("REPLY_TO") or env.get("GMAIL_USER") or ""
    if env.get("SENDER_WEBSITE"):
        cfg["portfolio_link"] = env["SENDER_WEBSITE"]
    if env.get("SENDER_PHONE"):
        cfg["whatsapp_number"] = env["SENDER_PHONE"]
    if (env.get("SIGNATURE_LOGO_MODE") or "").strip().lower() == "none":
        cfg["show_logo"] = False

    saved: dict[str, Any] | None = None
    if _is_default_settings_path(settings_path):
        from backend.storage import lead_store, pg_adapter

        if pg_adapter.is_postgres_configured():
            try:
                saved = lead_store.load_settings_db()
                if saved is None and settings_path.exists():
                    raw = json.loads(settings_path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        saved = raw
                        lead_store.save_settings_db(saved)
            except Exception:
                saved = None

    if saved is None and settings_path.exists():
        try:
            raw = json.loads(settings_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                saved = raw
        except json.JSONDecodeError:
            pass

    if isinstance(saved, dict):
        cfg = _deep_merge(cfg, saved)
        env_gmail = (env.get("GMAIL_USER") or "").strip()
        env_reply = (env.get("REPLY_TO") or env_gmail).strip()
        if env_gmail and env_reply and not bool(saved.get("allow_reply_to_override", False)):
            saved_email = str(saved.get("sender_email") or "").strip()
            if saved_email.lower() != env_reply.lower():
                cfg["sender_email"] = env_reply

    return cfg


def save_settings(
    updates: dict[str, Any],
    settings_path: Path = SETTINGS_PATH,
    env_path: Path = ENV_PATH,
) -> dict[str, Any]:
    """Validate, merge, and persist settings to data/settings.json."""
    current = load_settings(settings_path=settings_path, env_path=env_path)
    merged = _deep_merge(current, updates)

    # Clamp numeric bounds safely
    merged["send_start_hour"] = max(0, min(23, int(merged.get("send_start_hour", 10))))
    merged["send_end_hour"] = max(1, min(24, int(merged.get("send_end_hour", 18))))
    if merged["send_end_hour"] <= merged["send_start_hour"]:
        merged["send_end_hour"] = min(24, merged["send_start_hour"] + 1)

    merged["daily_cap"] = max(1, min(500, int(merged.get("daily_cap", 15))))
    merged["followup_days"] = max(1, min(14, int(merged.get("followup_days", 3))))
    merged["live_sending_enabled"] = bool(merged.get("live_sending_enabled", False))
    merged["show_logo"] = bool(merged.get("show_logo", True))
    merged["include_links_in_signature"] = bool(merged.get("include_links_in_signature", True))
    merged["include_opt_out_line"] = bool(merged.get("include_opt_out_line", True))

    raw_days = merged.get("send_days")
    if isinstance(raw_days, list):
        merged["send_days"] = sorted({int(d) for d in raw_days if 0 <= int(d) <= 6})
    if not merged.get("send_days"):
        merged["send_days"] = [0, 1, 2, 3, 4, 5]

    if _is_default_settings_path(settings_path):
        from backend.storage import lead_store, pg_adapter

        if pg_adapter.is_postgres_configured():
            lead_store.save_settings_db(merged)
            return merged

    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
    return merged
