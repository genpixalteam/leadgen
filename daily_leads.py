"""
Exhaustion-aware daily lead rotation runner for D:\\leadgen.

Implements:
1. Daily category variety (weekday -> category mapping in rotation.json).
2. Batched collection (--limit 200 --enrich-cap 50 --exclude-seen).
3. Automatic fallback when a pool is exhausted (< min_leads_threshold):
   source (osm <-> overture) -> next city -> next vertical.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
EXPORTS_DIR = DATA_DIR / "exports"
ROTATION_CFG_PATH = ROOT_DIR / "rotation.json"
ROTATION_STATE_PATH = DATA_DIR / "rotation_state.json"
LEADGEN_EXE = ROOT_DIR / ".venv" / "Scripts" / "leadgen.exe"


def load_rotation_config(path: Path = ROTATION_CFG_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_rotation_state(path: Path = ROTATION_STATE_PATH) -> dict:
    if not path.exists():
        return {"slots": {}, "history": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("slots", {})
            data.setdefault("history", [])
            return data
    except Exception:
        pass
    return {"slots": {}, "history": []}


def save_rotation_state(state: dict, path: Path = ROTATION_STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def get_slot(state: dict, category: str, cfg: dict) -> dict[str, int]:
    slot = state["slots"].get(category) or {"source_idx": 0, "city_idx": 0, "vertical_idx": 0}
    return {
        "source_idx": int(slot.get("source_idx", 0)) % len(cfg["sources"]),
        "city_idx": int(slot.get("city_idx", 0)) % len(cfg["cities"]),
        "vertical_idx": int(slot.get("vertical_idx", 0)) % len(cfg["verticals"]),
    }


def advance_slot(slot: dict[str, int], cfg: dict) -> dict[str, int]:
    """Advance source -> city -> vertical."""
    s = slot["source_idx"] + 1
    c = slot["city_idx"]
    v = slot["vertical_idx"]
    if s >= len(cfg["sources"]):
        s = 0
        c += 1
        if c >= len(cfg["cities"]):
            c = 0
            v = (v + 1) % len(cfg["verticals"])
    return {"source_idx": s, "city_idx": c, "vertical_idx": v}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "leads"


def _parse_lead_count(stdout: str, json_path: Path) -> int:
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                summary = json.loads(line)
                for key in ("exported", "leads", "total", "count", "scored"):
                    if isinstance(summary.get(key), int):
                        return int(summary[key])
            except Exception:
                pass
    if json_path.exists():
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return len(data)
        except Exception:
            pass
    return 0


def run_daily(
    *,
    category_override: str = "",
    city_override: str = "",
    source_override: str = "",
    vertical_override: str = "",
    limit_override: int | None = None,
    enrich_cap_override: int | None = None,
    exclude_seen: bool = True,
    max_attempts: int = 4,
    dry_run: bool = False,
) -> dict:
    cfg = load_rotation_config()
    state = load_rotation_state()

    weekday_key = str(datetime.now().weekday())
    raw_cat = category_override.strip()
    category = raw_cat or cfg["daily_categories"].get(weekday_key, "restaurant")
    limit = limit_override if limit_override is not None else int(cfg.get("limit", 200))
    enrich_cap = (
        enrich_cap_override if enrich_cap_override is not None else int(cfg.get("enrich_cap", 50))
    )
    min_leads = int(cfg.get("min_leads_threshold", 5))

    slot = get_slot(state, category, cfg)
    has_manual_override = any([city_override.strip(), source_override.strip(), vertical_override.strip()])
    attempts_limit = 1 if has_manual_override else max_attempts

    if dry_run:
        city = city_override.strip() or cfg["cities"][slot["city_idx"]]
        source = source_override.strip() or cfg["sources"][slot["source_idx"]]
        vertical = vertical_override.strip() or cfg["verticals"][slot["vertical_idx"]]
        return {
            "ok": True,
            "dry_run": True,
            "category": category,
            "city": city,
            "source": source,
            "vertical": vertical,
            "limit": limit,
            "enrich_cap": enrich_cap,
            "slot": slot,
        }

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    last_result: dict = {}

    for attempt in range(1, attempts_limit + 1):
        city = city_override.strip() or cfg["cities"][slot["city_idx"]]
        source = source_override.strip() or cfg["sources"][slot["source_idx"]]
        vertical = vertical_override.strip() or cfg["verticals"][slot["vertical_idx"]]

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        city_slug = _slug(city.split(",")[0])
        cat_slug = _slug(category)
        stem = EXPORTS_DIR / f"{city_slug}_{cat_slug}_{vertical}_{source}_{stamp}"

        cmd = [
            str(LEADGEN_EXE),
            "--vertical",
            vertical,
            "--market",
            city,
            "--sources",
            source,
            "--limit",
            str(limit),
            "--enrich-cap",
            str(enrich_cap),
            "--out",
            str(stem),
            "--format",
            "json",
            "--json-summary",
        ]
        if category.lower() != "all":
            cmd[5:5] = ["--category", category]
        if exclude_seen:
            cmd.insert(-6, "--exclude-seen")
        print(f"[Attempt {attempt}/{max_attempts}] {category} | {city} | source={source} | vertical={vertical}")
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.stdout:
            print(proc.stdout)
        if proc.stderr:
            print(proc.stderr, file=sys.stderr)

        xlsx_path = stem.with_suffix(".xlsx")
        json_path = stem.with_suffix(".json")
        lead_count = _parse_lead_count(proc.stdout or "", json_path) if proc.returncode == 0 else 0

        last_result = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "category": category,
            "city": city,
            "source": source,
            "vertical": vertical,
            "lead_count": lead_count,
            "xlsx": str(xlsx_path) if xlsx_path.exists() else "",
            "returncode": proc.returncode,
        }

        if proc.returncode == 0 and lead_count >= min_leads:
            state["slots"][category] = slot
            state["history"] = (state.get("history") or [])[-49:] + [last_result]
            save_rotation_state(state)
            last_result["ok"] = True
            return last_result

        print(
            f"  -> Pool exhausted or failed (leads={lead_count}, min={min_leads}). "
            "Advancing source -> city -> vertical..."
        )
        slot = advance_slot(slot, cfg)
        state["slots"][category] = slot
        save_rotation_state(state)

    last_result["ok"] = False
    return last_result


def queue_generated_leads(
    xlsx_path: Path,
    *,
    queue_path: Path | None = None,
    settings: dict | None = None,
    sent_emails: set[str] | None = None,
) -> dict[str, int]:
    """Evaluate, compose, and queue eligible leads as unapproved drafts for UI review."""
    import email_composer
    import mailer
    import scheduler
    import settings_store

    cfg = settings if settings is not None else settings_store.load_settings()
    known_sent = sent_emails if sent_emails is not None else mailer.load_sent_emails()
    extra_brands = mailer.load_exclude_brands()
    rows = mailer.load_leads(xlsx_path)
    target_queue = queue_path if queue_path is not None else scheduler.QUEUE_PATH

    summary = {"total": len(rows), "queued": 0, "skipped": 0, "errors": 0}
    queued_idx = 0

    for row in rows:
        ok, _reason = mailer.evaluate_lead(
            row,
            allowed_tiers={"A", "B"},
            sent_emails=known_sent,
            extra_brands=extra_brands,
        )
        if not ok:
            summary["skipped"] += 1
            continue

        composed = email_composer.compose_email(row, cfg)
        if composed.needs_review or not (composed.subject or "").strip() or not (composed.body or "").strip():
            summary["skipped"] += 1
            continue

        lead_payload = {
            "email": row.get("Email") or row.get("email") or "",
            "business": row.get("Business") or row.get("name") or "",
            "short_name": composed.short_name,
            "category": row.get("Category") or row.get("category") or "",
            "industry": composed.industry,
            "city": row.get("City") or row.get("city") or "",
            "tier": row.get("Tier") or row.get("tier") or "",
            "owner_name": row.get("owner_name") or "",
            "needs_review": composed.needs_review,
        }
        try:
            scheduler.enqueue_initial_email(
                lead_payload,
                subject=composed.subject,
                body=composed.body,
                approved=False,
                allow_unapproved=True,
                settings=cfg,
                source_file=xlsx_path.name,
                path=target_queue,
                slot_offset_minutes=queued_idx * 2,
                sent_emails=known_sent,
            )
            queued_idx += 1
            summary["queued"] += 1
        except ValueError as exc:
            summary["errors"] += 1
            print(f"  -> SKIPPED ({lead_payload['email'] or lead_payload['business']}): {exc}")

    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Exhaustion-aware daily lead rotation runner")
    ap.add_argument("--category", default="", help="Override today's category from rotation.json")
    ap.add_argument("--limit", type=int, default=None, help="Override collection limit (default 200)")
    ap.add_argument("--enrich-cap", type=int, default=None, help="Override enrich cap (default 50)")
    ap.add_argument("--max-attempts", type=int, default=4, help="Max fallback hops per run (default 4)")
    ap.add_argument("--dry-run", action="store_true", help="Print today's planned slot without running")
    ap.add_argument(
        "--mail",
        action="store_true",
        help="Queue eligible generated leads as unapproved drafts for UI review",
    )
    ap.add_argument(
        "--send",
        action="store_true",
        help="Disabled for safety: unattended sending is disabled; drafts stay in queue for UI approval",
    )
    args = ap.parse_args(argv)

    if args.send:
        print(
            "WARNING: Unattended --send is disabled for safety; "
            "eligible drafts are queued unapproved for UI review.",
            file=sys.stderr,
        )

    res = run_daily(
        category_override=args.category,
        limit_override=args.limit,
        enrich_cap_override=args.enrich_cap,
        max_attempts=args.max_attempts,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, indent=2))

    if args.mail and not args.dry_run and res.get("xlsx"):
        summary = queue_generated_leads(Path(res["xlsx"]))
        print(
            f"Queued {summary['queued']} draft(s) for UI approval "
            f"(skipped={summary['skipped']}, duplicates/suppressed={summary['errors']})."
        )
        return 0

    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
