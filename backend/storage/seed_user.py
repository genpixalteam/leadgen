"""Seed an admin/login user into PostgreSQL (or SQLite fallback).

Usage:
    python -m backend.storage.seed_user --email admin@genpixel.in --password YourPassword --name "Genpixel Admin"
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.api import auth  # noqa: E402
from backend.storage import lead_store, pg_adapter  # noqa: E402


def seed_user(
    *,
    email: str,
    password: str,
    name: str = "Admin",
    role: str = "admin",
    db_path: Path = lead_store.DB_PATH,
) -> dict:
    pw_hash = auth.hash_password(password)
    return lead_store.upsert_user(
        email=email,
        password_hash=pw_hash,
        name=name,
        role=role,
        is_active=True,
        db_path=db_path,
    )


def main(argv: list[str] | None = None) -> int:
    env = pg_adapter._read_env()
    ap = argparse.ArgumentParser(description="Seed an admin user for Leadgen Studio")
    ap.add_argument("--email", default=env.get("SEED_USER_EMAIL") or "", help="User email")
    ap.add_argument("--password", default=env.get("SEED_USER_PASSWORD") or "", help="User password (min 4 chars)")
    ap.add_argument("--name", default=env.get("SEED_USER_NAME") or "Admin", help="Display name")
    ap.add_argument("--role", default="admin", help="User role (default: admin)")
    args = ap.parse_args(argv)

    email = (args.email or "").strip()
    if not email:
        email = input("Admin Email: ").strip()
    password = args.password or ""
    if not password:
        password = getpass.getpass("Admin Password (min 4 chars): ")

    user = seed_user(email=email, password=password, name=args.name, role=args.role)
    target = "PostgreSQL" if pg_adapter.is_postgres_configured() else f"SQLite ({lead_store.DB_PATH.name})"
    print(f"[SEED] User ready in {target}: {user['email']} (role={user['role']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
