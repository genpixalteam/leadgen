"""Tests for daily_leads CLI construction, empty-export cleanup, and async generate endpoint."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import unittest
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import daily_leads
import server


class TestDailyLeadsAndGenerate(unittest.TestCase):
    def test_cli_flags_and_cleanup_on_zero_leads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            exports_dir = tmp_path / "exports"
            exports_dir.mkdir(parents=True, exist_ok=True)
            rs_path = tmp_path / "rotation_state.json"
            seen_cmds: list[list[str]] = []

            def fake_run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
                seen_cmds.append(cmd)
                out_idx = cmd.index("--out") + 1
                stem = Path(cmd[out_idx])
                stem.with_suffix(".xlsx").write_text("dummy", encoding="utf-8")
                stem.with_suffix(".json").write_text("[]", encoding="utf-8")
                stem.with_name(f"{stem.name}_crm.csv").write_text("Business\n", encoding="utf-8")
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout="  OSM failed: All Overpass mirrors failed (HTTP 502)\n{\"total\": 0}\n",
                    stderr="",
                )

            with (
                mock.patch.object(daily_leads, "EXPORTS_DIR", exports_dir),
                mock.patch.object(daily_leads, "ROTATION_STATE_PATH", rs_path),
                mock.patch("daily_leads.subprocess.run", side_effect=fake_run),
            ):
                res = daily_leads.run_daily(
                    category_override="restaurant",
                    city_override="Vadodara, Gujarat, India",
                    source_override="osm",
                    limit_override=1,
                    enrich_cap_override=1,
                    exclude_seen=True,
                )

            self.assertFalse(res["ok"])
            self.assertIn("All Overpass mirrors failed", res["error"])
            # Empty 0-lead files must be deleted automatically
            self.assertEqual(list(exports_dir.iterdir()), [])
            cmd = seen_cmds[0]
            cap_idx = cmd.index("--enrich-cap")
            self.assertEqual(cmd[cap_idx + 1], "1")
            self.assertIn("--exclude-seen", cmd)

    def test_single_lead_limit_succeeds_without_min_threshold_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            exports_dir = tmp_path / "exports"
            exports_dir.mkdir(parents=True, exist_ok=True)
            rs_path = tmp_path / "rotation_state.json"

            def fake_run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
                out_idx = cmd.index("--out") + 1
                stem = Path(cmd[out_idx])
                stem.with_suffix(".xlsx").write_text("xlsx-bytes", encoding="utf-8")
                stem.with_suffix(".json").write_text(
                    json.dumps([{"name": "Test Cafe", "email": "cafe@example.com"}]),
                    encoding="utf-8",
                )
                return subprocess.CompletedProcess(cmd, 0, stdout='{"exported": 1}\n', stderr="")

            with (
                mock.patch.object(daily_leads, "EXPORTS_DIR", exports_dir),
                mock.patch.object(daily_leads, "ROTATION_STATE_PATH", rs_path),
                mock.patch("daily_leads.subprocess.run", side_effect=fake_run),
            ):
                res = daily_leads.run_daily(
                    category_override="restaurant",
                    city_override="Vadodara, Gujarat, India",
                    source_override="overture",
                    limit_override=1,
                    enrich_cap_override=1,
                )

            self.assertTrue(res["ok"])
            self.assertEqual(res["lead_count"], 1)
            self.assertTrue(Path(res["xlsx"]).exists())

    def test_filter_export_email_only_drops_no_email_rows(self) -> None:
        import csv
        import openpyxl

        with tempfile.TemporaryDirectory() as tmp:
            stem = Path(tmp) / "batch"
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Leads"
            ws.append(["Tier", "Business", "City"])
            ws.append(["A", "No Email Cafe", "Vadodara"])
            ws.append(["A", "Has Email Cafe", "Vadodara"])
            ws.append(["B", "Also No Email", "Padra"])
            wb.save(stem.with_suffix(".xlsx"))
            wb.close()

            with stem.with_name(f"{stem.name}_crm.csv").open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["Tier", "Business", "City", "Email"])
                w.writeheader()
                w.writerow({"Tier": "A", "Business": "No Email Cafe", "City": "Vadodara", "Email": ""})
                w.writerow({"Tier": "A", "Business": "Has Email Cafe", "City": "Vadodara", "Email": "hi@cafe.in"})
                w.writerow({"Tier": "B", "Business": "Also No Email", "City": "Padra", "Email": ""})

            stem.with_suffix(".json").write_text(
                json.dumps([
                    {"name": "No Email Cafe", "email": ""},
                    {"name": "Has Email Cafe", "email": "hi@cafe.in"},
                    {"name": "Also No Email", "email": ""},
                ]),
                encoding="utf-8",
            )

            kept = daily_leads.filter_export_email_only(stem)
            self.assertEqual(kept, 1)

            wb2 = openpyxl.load_workbook(stem.with_suffix(".xlsx"), read_only=True, data_only=True)
            rows_x = list(wb2.active.iter_rows(values_only=True))
            wb2.close()
            self.assertEqual(len(rows_x), 2)
            self.assertEqual(rows_x[1][1], "Has Email Cafe")

            with stem.with_name(f"{stem.name}_crm.csv").open("r", encoding="utf-8", newline="") as f:
                rows_c = list(csv.DictReader(f))
            self.assertEqual(len(rows_c), 1)
            self.assertEqual(rows_c[0]["Email"], "hi@cafe.in")

            rows_j = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(len(rows_j), 1)
            self.assertEqual(rows_j[0]["email"], "hi@cafe.in")

    def test_async_generate_endpoints(self) -> None:
        httpd = server.LeadgenHTTPServer(("127.0.0.1", 0), server.LeadgenHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()

        def fake_run_daily(**kwargs):
            cb = kwargs.get("progress_cb")
            if cb:
                cb("[Attempt 1/1] restaurant | Vadodara | source=osm")
            time.sleep(0.05)
            return {"ok": True, "lead_count": 1, "xlsx": "vadodara_test.xlsx"}

        try:
            with mock.patch("daily_leads.run_daily", side_effect=fake_run_daily):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/generate",
                    data=json.dumps({"async": True, "limit": 1, "enrich_cap": 1}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    start_data = json.loads(resp.read())
                self.assertTrue(start_data["ok"])
                self.assertTrue(start_data["started"])

                final_status = None
                for _ in range(40):
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/generate/status", timeout=5) as sresp:
                        st = json.loads(sresp.read())
                    if not st["running"] and st["result"] is not None:
                        final_status = st
                        break
                    time.sleep(0.05)

                self.assertIsNotNone(final_status)
                self.assertTrue(final_status["result"]["ok"])
                self.assertEqual(final_status["result"]["lead_count"], 1)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_get_leads_excludes_rows_without_email(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            exports_dir = tmp_path / "exports"
            exports_dir.mkdir(parents=True, exist_ok=True)
            xlsx = exports_dir / "sample.xlsx"
            xlsx.write_text("dummy", encoding="utf-8")

            fake_rows = [
                {
                    "Business": "No Email Shop",
                    "Category": "shop",
                    "City": "Vadodara",
                    "Tier": "A",
                    "Website": "",
                    "Why a lead": "NO WEBSITE",
                    "Email": "",
                },
                {
                    "Business": "Email Shop",
                    "Category": "shop",
                    "City": "Vadodara",
                    "Tier": "A",
                    "Website": "",
                    "Why a lead": "NO WEBSITE",
                    "Email": "owner@shop.example",
                    "email_status": "deliverable",
                },
            ]
            with (
                mock.patch.object(server, "EXPORTS_DIR", exports_dir),
                mock.patch.object(server.mailer, "load_leads", return_value=fake_rows),
                mock.patch.object(server.mailer, "load_sent_emails", return_value=set()),
                mock.patch.object(server.mailer, "load_exclude_brands", return_value=[]),
            ):
                data = server._get_leads("sample.xlsx")

            self.assertEqual(data["counts"]["total"], 1)
            self.assertEqual(len(data["leads"]), 1)
            self.assertEqual(data["leads"][0]["business"], "Email Shop")


if __name__ == "__main__":
    unittest.main()
