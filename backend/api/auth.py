"""Stdlib password hashing (PBKDF2-SHA256) and HMAC-signed session cookies."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

from backend.storage import lead_store, pg_adapter

SESSION_COOKIE_NAME = "leadgen_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600  # 7 days
_PBKDF2_ITERS = 200_000


def hash_password(password: str) -> str:
    if not password or len(password) < 4:
        raise ValueError("Password must be at least 4 characters")
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERS)
    return f"pbkdf2_sha256${_PBKDF2_ITERS}${base64.b64encode(salt).decode('ascii')}${base64.b64encode(dk).decode('ascii')}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        alg, iters_s, salt_b64, dk_b64 = stored_hash.split("$", 3)
        if alg != "pbkdf2_sha256":
            return False
        iters = int(iters_s)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        actual = hashlib.pbkdf2_hmac("sha256", (password or "").encode("utf-8"), salt, iters)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def get_auth_secret(*, db_path: Path = lead_store.DB_PATH) -> str:
    env = pg_adapter._read_env()
    sec = (env.get("AUTH_SECRET") or "").strip()
    if sec:
        return sec
    # Persist a generated secret in app_settings so sessions survive restarts
    try:
        settings = lead_store.load_settings_db(db_path=db_path) or {}
        if settings.get("_auth_secret"):
            return str(settings["_auth_secret"])
        generated = secrets.token_urlsafe(32)
        settings["_auth_secret"] = generated
        lead_store.save_settings_db(settings, db_path=db_path)
        return generated
    except Exception:
        return secrets.token_urlsafe(32)


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode(text + pad)


def create_session_token(
    user: dict[str, Any],
    *,
    secret: str,
    ttl_seconds: int = SESSION_TTL_SECONDS,
) -> str:
    payload = {
        "uid": user.get("id"),
        "email": user.get("email"),
        "name": user.get("name") or "",
        "role": user.get("role") or "admin",
        "exp": int(time.time()) + int(ttl_seconds),
    }
    raw_b64 = _b64u_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), raw_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{raw_b64}.{_b64u_encode(sig)}"


def verify_session_token(token: str, *, secret: str) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    try:
        raw_b64, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(secret.encode("utf-8"), raw_b64.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64u_decode(sig_b64), expected_sig):
            return None
        payload = json.loads(_b64u_decode(raw_b64).decode("utf-8"))
        if int(payload.get("exp") or 0) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def extract_session_from_headers(headers: Any, *, secret: str) -> dict[str, Any] | None:
    auth_hdr = str(headers.get("Authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        tok = auth_hdr[7:].strip()
        user = verify_session_token(tok, secret=secret)
        if user:
            return user
    cookie_hdr = headers.get("Cookie") or ""
    if cookie_hdr:
        for part in str(cookie_hdr).split(";"):
            k, sep, v = part.strip().partition("=")
            if sep and k.strip() == SESSION_COOKIE_NAME:
                user = verify_session_token(v.strip().strip('"'), secret=secret)
                if user:
                    return user
    return None
