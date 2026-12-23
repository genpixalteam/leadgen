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
import csv
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"
EXPORTS_DIR = DATA_DIR / "exports"
ROTATION_CFG_PATH = ROOT_DIR / "rotation.json"
ROTATION_STATE_PATH = DATA_DIR / "rotation_state.json"


def load_rotation_config(path: Path = ROTATION_CFG_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_rotation_state(path: Path = ROTATION_STATE_PATH) -> dict:
    if Path(path).resolve() == ROTATION_STATE_PATH.resolve():
        import lead_store

        return lead_store.load_rotation_state_db()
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
    if Path(path).resolve() == ROTATION_STATE_PATH.resolve():
        import lead_store

        lead_store.save_rotation_state_db(state)
        return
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


def _cleanup_empty_export(stem: Path) -> None:
    """Remove empty/0-lead export artifacts so data/exports stays clean."""
    for target in (
        stem.with_suffix(".xlsx"),
        stem.with_suffix(".json"),
        stem.with_name(f"{stem.name}_crm.csv"),
    ):
        try:
            if target.exists():
                target.unlink()
        except OSError:
            pass


def _extract_failure_reason(stdout: str, stderr: str, returncode: int) -> str:
    """Extract a concise human-readable failure reason from leadgen stdout/stderr."""
    for text in (stderr, stdout):
        for line in reversed((text or "").splitlines()):
            clean = line.strip()
            if any(tok in clean.lower() for tok in ("error", "failed", "exception", "traceback")):
                return clean
    if returncode != 0:
        return f"leadgen exited with code {returncode}"
    return "0 leads collected from source"


def _has_valid_email(val: object) -> bool:
    em = str(val or "").strip()
    return bool(em and "@" in em)


def filter_export_email_only(stem: Path) -> int:
    """Keep ONLY leads with a non-empty email across _crm.csv, .xlsx, and .json.

    Removes all export files if 0 leads have an email. Returns kept count.
    """
    csv_path = stem.with_name(f"{stem.name}_crm.csv")
    xlsx_path = stem.with_suffix(".xlsx")
    json_path = stem.with_suffix(".json")

    keep_indices: list[int] | None = None
    total_rows = 0

    if csv_path.exists():
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            fieldnames = list(reader.fieldnames or [])
            rows = list(reader)
        total_rows = len(rows)
        keep_indices = [i for i, r in enumerate(rows) if _has_valid_email(r.get("Email") or r.get("email"))]
        if not keep_indices:
            _cleanup_empty_export(stem)
            return 0
        if len(keep_indices) < total_rows and fieldnames:
            with csv_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                for i in keep_indices:
                    writer.writerow(rows[i])

    if json_path.exists():
        try:
            jdata = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            jdata = None
        if isinstance(jdata, list):
            if keep_indices is None:
                total_rows = len(jdata)
                keep_indices = [
                    i for i, r in enumerate(jdata)
                    if isinstance(r, dict) and _has_valid_email(r.get("email") or r.get("Email"))
                ]
            if not keep_indices:
                _cleanup_empty_export(stem)
                return 0
            if len(jdata) == total_rows and len(keep_indices) < len(jdata):
                filtered_json = [jdata[i] for i in keep_indices]
                json_path.write_text(json.dumps(filtered_json, indent=2, ensure_ascii=False), encoding="utf-8")

    if keep_indices is None:
        return 0

    if xlsx_path.exists() and len(keep_indices) < total_rows:
        import openpyxl

        wb = openpyxl.load_workbook(xlsx_path)
        ws = wb.active
        keep_set = set(keep_indices)
        drop_excel_rows = [i + 2 for i in range(total_rows) if i not in keep_set and (i + 2) <= ws.max_row]
        for r_idx in sorted(drop_excel_rows, reverse=True):
            ws.delete_rows(r_idx, 1)
        wb.save(xlsx_path)
        wb.close()

    return len(keep_indices)


def _parse_progress_line(line: str) -> tuple[int, str] | None:
    s = line.strip()
    if s.startswith("Market:"):
        return 8, "Resolving market"
    if "streaming bbox" in s or s.startswith("OSM:") or s.startswith("Overture:"):
        return 20, "Collecting businesses"
    if s.startswith("Collected "):
        return 32, "Deduplicating leads"
    if s.startswith("Enriching "):
        return 40, "Enriching websites & contacts"
    m = re.match(r"^enriched\s+(\d+)\s*/\s*(\d+)", s)
    if m:
        done, total = int(m.group(1)), max(1, int(m.group(2)))
        pct = 40 + int((done / total) * 35)
        return min(75, pct), f"Enriching ({done}/{total})"
    if s.startswith("Verifying "):
        return 80, "Verifying emails (MX)"
    if s.startswith("Scored "):
        return 90, "Scoring & qualifying leads"
    if s.startswith("-> ") and s.endswith(".xlsx"):
        return 96, "Writing Excel & CRM exports"
    return None


def run_daily(
    *,
    category_override: str = "",
    city_override: str = "",
    source_override: str = "",
    vertical_override: str = "",
    limit_override: int | None = None,
    enrich_cap_override: int | None = None,
    exclude_seen: bool = True,
    email_only: bool = False,
    no_qualify: bool = False,
    deep_contacts: bool = True,
    max_attempts: int = 4,
    dry_run: bool = False,
    progress_cb=None,
    keep_export_files: bool = True,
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
    min_leads = 1 if email_only else min(int(cfg.get("min_leads_threshold", 5)), max(1, limit))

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
        if source.lower() in ("multi", "all"):
            sources_list = ["overture", "osm", "foursquare"]
            source_slug = "multi"
        else:
            sources_list = [s.strip() for s in re.split(r"[\s,]+", source) if s.strip()] or ["overture"]
            source_slug = "_".join(sources_list)
        stem = EXPORTS_DIR / f"{city_slug}_{cat_slug}_{vertical}_{source_slug}_{stamp}"

        cmd = [
            sys.executable,
            "-m",
            "leadgen",
            "--vertical",
            vertical,
            "--market",
            city,
        ]
        if category.lower() != "all":
            cmd.extend(["--category", category])
        cmd.extend(
            [
                "--sources",
                *sources_list,
                "--limit",
                str(limit),
                "--enrich-cap",
                str(enrich_cap),
            ]
        )
        if no_qualify:
            cmd.append("--no-qualify")
        if deep_contacts and enrich_cap > 0:
            cmd.append("--deep-contacts")
        if exclude_seen:
            cmd.append("--exclude-seen")
        cmd.extend(
            [
                "--out",
                str(stem),
                "--format",
                "json",
                "--json-summary",
            ]
        )
        msg = f"[Attempt {attempt}/{attempts_limit}] {category} | {city} | source={source} | vertical={vertical}"
        print(msg)
        env = dict(os.environ)
        env.setdefault("LEADGEN_EMAIL_CONTACT_CRAWL", "1")
        if progress_cb:
            progress_cb(
                {
                    "percent": 5,
                    "stage": f"Attempt {attempt}/{attempts_limit}: {category} ({source})",
                    "detail": f"{city} • {vertical}",
                }
            )
            env["PYTHONUNBUFFERED"] = "1"
            proc_p = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            out_lines: list[str] = []
            assert proc_p.stdout is not None
            for line in proc_p.stdout:
                out_lines.append(line)
                print(line, end="")
                parsed_p = _parse_progress_line(line)
                if parsed_p:
                    pct, stage = parsed_p
                    progress_cb({"percent": pct, "stage": stage, "detail": line.strip()})
            proc_p.wait()
            stdout_text = "".join(out_lines)
            stderr_text = ""
            returncode = proc_p.returncode
        else:
            proc_r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
            if proc_r.stdout:
                print(proc_r.stdout)
            if proc_r.stderr:
                print(proc_r.stderr, file=sys.stderr)
            stdout_text = proc_r.stdout or ""
            stderr_text = proc_r.stderr or ""
            returncode = proc_r.returncode

        xlsx_path = stem.with_suffix(".xlsx")
        json_path = stem.with_suffix(".json")
        raw_count = _parse_lead_count(stdout_text, json_path) if returncode == 0 else 0
        lead_count = raw_count
        if returncode == 0 and raw_count > 0 and email_only:
            lead_count = filter_export_email_only(stem)

        if returncode == 0 and lead_count >= min_leads:
            err_msg = ""
        elif returncode == 0 and email_only and raw_count > 0 and lead_count == 0:
            err_msg = f"0 of {raw_count} collected lead(s) had an email address."
        else:
            err_msg = _extract_failure_reason(stdout_text, stderr_text, returncode)

        if lead_count == 0 or returncode != 0:
            _cleanup_empty_export(stem)

        last_result = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "category": category,
            "city": city,
            "source": source,
            "vertical": vertical,
            "lead_count": lead_count,
            "xlsx": str(xlsx_path) if xlsx_path.exists() and lead_count > 0 else "",
            "returncode": returncode,
            "error": err_msg,
        }

        if returncode == 0 and lead_count >= min_leads:
            if xlsx_path.exists():
                try:
                    import lead_store
                    import mailer

                    lead_store.upsert_leads_from_rows(
                        mailer.load_leads(xlsx_path),
                        source_file=xlsx_path.name,
                    )
                except Exception as exc:
                    print(f"[DB SYNC WARN] {exc}", file=sys.stderr)
            if not keep_export_files:
                _cleanup_empty_export(stem)
                last_result["xlsx"] = ""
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
