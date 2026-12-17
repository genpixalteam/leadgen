"""Exact-email Do-Not-Email suppression list for D:\\leadgen.

Stores suppressed email addresses in data/do_not_email.csv.
Never auto-blocks an entire domain.
"""

from __future__ import annotations

import csv
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
DO_NOT_EMAIL_PATH = ROOT_DIR / "data" / "do_not_email.csv"

FIELDS = ["email", "reason", "source", "added_at"]

_SUPPRESSION_LOCK = threading.Lock()


def _norm_email(email: str) -> str:
    return (email or "").strip().lower()


def _resolve_ledger_path(path: Path, ledger_path: Path | None) -> Path | None:
    if ledger_path is not None:
        return ledger_path
    try:
        if path.resolve() == DO_NOT_EMAIL_PATH.resolve():
            from leadgen.appdata import data_dir

            return data_dir() / "ledger.sqlite"
    except Exception:
        return None
    return None


def _map_ledger_reason(reason: str) -> str:
    low = (reason or "").strip().lower()
    if any(tok in low for tok in ("opt_out", "opt-out", "unsubscrib")):
        return "unsubscribed"
    if "bounc" in low:
        return "bounced"
    if "complain" in low or "spam" in low:
        return "complained"
    if "do_not_call" in low or "dnc" in low:
        return "do_not_call"
    return "blocked"


def _is_default_suppression(path: Path | None) -> bool:
    return path is None or Path(path).resolve() == DO_NOT_EMAIL_PATH.resolve()


def load_suppressed(path: Path = DO_NOT_EMAIL_PATH) -> dict[str, dict[str, str]]:
    """Return mapping of lowercased exact email -> suppression record."""
    if _is_default_suppression(path):
        import lead_store

        return lead_store.load_suppressed_db()
    if not path.exists():
        return {}
    out: dict[str, dict[str, str]] = {}
    with path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            em = _norm_email(row.get("email") or "")
            if em and "@" in em:
                out[em] = {
                    "email": em,
                    "reason": (row.get("reason") or "opt_out").strip(),
                    "source": (row.get("source") or "manual").strip(),
                    "added_at": (row.get("added_at") or "").strip(),
                }
    return out


def is_suppressed(
    email: str,
    path: Path = DO_NOT_EMAIL_PATH,
    ledger_path: Path | None = None,
) -> bool:
    """Check exact email address against the do-not-email list (and synced ledger when applicable)."""
    em = _norm_email(email)
    if not em:
        return False
    if em in load_suppressed(path):
        return True
    lp = _resolve_ledger_path(path, ledger_path)
    if lp is not None and lp.exists():
        try:
            from leadgen.ledger import Ledger

            if Ledger(lp).blocked({"email": em}):
                return True
        except Exception:
            pass
    return False


def add_suppressed(
    email: str,
    *,
    reason: str = "opt_out",
    source: str = "manual",
    path: Path = DO_NOT_EMAIL_PATH,
    ledger_path: Path | None = None,
) -> bool:
    """Add an exact email address to the suppression list. Returns True if newly added."""
    em = _norm_email(email)
    if not em or "@" not in em:
        return False

    clean_reason = reason.strip() or "opt_out"
    clean_source = source.strip() or "manual"
    added = False
    if _is_default_suppression(path):
        import lead_store

        added = lead_store.add_suppression_db(em, reason=clean_reason, source=clean_source)
    else:
        with _SUPPRESSION_LOCK:
            existing = load_suppressed(path)
            if em not in existing:
                existing[em] = {
                    "email": em,
                    "reason": clean_reason,
                    "source": clean_source,
                    "added_at": datetime.now(timezone.utc).isoformat(),
                }
                _write_all_unlocked(existing, path)
                added = True

    lp = _resolve_ledger_path(path, ledger_path)
    if lp is not None:
        try:
            if ledger_path is None:
                from leadgen.appdata import ensure_dirs

                ensure_dirs()
            else:
                lp.parent.mkdir(parents=True, exist_ok=True)
            from leadgen.ledger import Ledger

            Ledger(lp).block(
                emails=(em,),
                reason=_map_ledger_reason(clean_reason),
                note=clean_source,
            )
        except Exception:
            pass

    return added


def remove_suppressed(
    email: str,
    path: Path = DO_NOT_EMAIL_PATH,
    ledger_path: Path | None = None,
) -> bool:
    """Remove an exact email address from the suppression list (and synced ledger block entries)."""
    em = _norm_email(email)
    if not em:
        return False

    removed_csv = False
    if _is_default_suppression(path):
        import lead_store

        removed_csv = lead_store.remove_suppression_db(em)
    else:
        with _SUPPRESSION_LOCK:
            existing = load_suppressed(path)
            if em in existing:
                del existing[em]
                _write_all_unlocked(existing, path)
                removed_csv = True

    removed_ledger = False
    lp = _resolve_ledger_path(path, ledger_path)
    if lp is not None and lp.exists():
        try:
            from leadgen.ledger import BLOCK_REASONS, Ledger

            lg = Ledger(lp)
            con = lg._connect()
            try:
                placeholders = ",".join("?" for _ in BLOCK_REASONS)
                cur = con.execute(
                    f"DELETE FROM entries WHERE kind = 'email' AND key = ? AND reason IN ({placeholders})",
                    (em, *sorted(BLOCK_REASONS)),
                )
                con.commit()
                removed_ledger = cur.rowcount > 0
            finally:
                con.close()
        except Exception:
            pass

    return removed_csv or removed_ledger


def list_suppressed(path: Path = DO_NOT_EMAIL_PATH) -> list[dict[str, str]]:
    """Return suppression records sorted newest first."""
    if _is_default_suppression(path):
        import lead_store

        return lead_store.list_suppressed_db()
    records = list(load_suppressed(path).values())
    records.sort(key=lambda r: r.get("added_at", ""), reverse=True)
    return records


def _write_all_unlocked(records: dict[str, dict[str, str]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            for rec in records.values():
                writer.writerow({k: rec.get(k, "") for k in FIELDS})
        os.replace(tmp, path)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def _write_all(records: dict[str, dict[str, str]], path: Path) -> None:
    with _SUPPRESSION_LOCK:
        _write_all_unlocked(records, path)
