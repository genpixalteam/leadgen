"""Automated tests for the cold email composer, renderer, reply parser, and scheduler.

Never connects to real SMTP or IMAP.
"""

from __future__ import annotations

import csv
import email
import html
import imaplib
import io
import json
import smtplib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import daily_leads
import email_composer
import industry_profiles
import mailer
import reply_parser
import scheduler
import server
import settings_store
import signature
import suppression


class TestEmailComposerAndVisuals(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = {
            **settings_store.DEFAULT_SETTINGS,
            "sender_name": "Alex Rivera",
            "company": "Northstar Web Studio",
            "sender_email": "alex@northstar.example",
            "whatsapp_number": "+91 98765 43210",
            "portfolio_link": "https://northstar.example/work",
        }

    def test_five_industries_and_previews(self) -> None:
        samples = [
            {
                "Business": "SPICE GARDEN PRIVATE LIMITED",
                "Category": "restaurant",
                "City": "Vadodara",
                "owner_name": "rohan patel",
                "Website": "",
                "Why a lead": "NO WEBSITE; phone listed",
            },
            {
                "Business": "CarePlus Dental Clinic",
                "Category": "dental_clinic",
                "City": "Pune",
                "owner_name": "",
                "Website": "http://careplus.example",
                "Why a lead": "No HTTPS / SSL",
                "has_https": "no",
            },
            {
                "Business": "GLOW STUDIO HAIR & SPA",
                "Category": "beauty_salon",
                "City": "Surat",
                "owner_name": "Meera",
                "Website": "https://glow.example",
                "Why a lead": "Not mobile friendly",
                "mobile_friendly": "no",
            },
            {
                "Business": "IronFit Gym & Fitness",
                "Category": "gym",
                "City": "Ahmedabad",
                "owner_name": "",
                "Website": "",
                "qualify_reason": "NO WEBSITE",
            },
            {
                "Business": "CRAFT LOOM BOUTIQUE",
                "Category": "fashion_and_apparel_store",
                "City": "Jaipur",
                "owner_name": "Ananya",
                "Website": "https://craftloom.example",
                "Why a lead": "Slow load 5200ms",
                "load_ms": "5200",
            },
        ]

        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp) / "previews"
            preview_dir.mkdir(parents=True, exist_ok=True)

            for row in samples:
                composed = email_composer.compose_email(row, self.settings)
                self.assertFalse(composed.needs_review, f"Unexpected needs_review for {row['Business']}: {composed.review_reason}")
                self.assertLess(len(composed.subject), 45)
                self.assertLess(composed.word_count, 80)
                self.assertEqual(composed.warnings, [])
                self.assertIn(composed.short_name.lower(), composed.subject.lower())

                html_doc = signature.build_email_html(composed.body, self.settings, logo_src="cid:genpixel-mark")
                plain_doc = signature.build_email_plain(composed.body, self.settings)

                self.assertIn("max-width:560px", html_doc)
                self.assertIn("font-size:15px", html_doc)
                self.assertIn("font-size:13px", html_doc)
                self.assertIn("Arial, Helvetica, sans-serif", html_doc)
                self.assertIn("#1F2937", html_doc)
                self.assertIn("#4B5563", html_doc)
                self.assertIn("#047857", html_doc)
                self.assertIn("font-weight:700", html_doc)
                self.assertIn('Not for you? Reply "no" and I won\'t email again.', plain_doc)

                out_file = preview_dir / f"sample_{composed.industry}.html"
                out_file.write_text(html_doc, encoding="utf-8")
                self.assertTrue(out_file.exists())

    def test_no_invented_observations_marks_needs_review(self) -> None:
        unverified_no_site = {
            "Business": "Mystery Cafe",
            "Category": "cafe",
            "Website": "",
            "Why a lead": "",
        }
        res1 = email_composer.compose_email(unverified_no_site, self.settings)
        self.assertTrue(res1.needs_review)
        self.assertEqual(res1.body, "")

        site_with_no_issue = {
            "Business": "Healthy Clinic",
            "Category": "clinic",
            "Website": "https://healthy.example",
            "Why a lead": "",
        }
        res2 = email_composer.compose_email(site_with_no_issue, self.settings)
        self.assertTrue(res2.needs_review)
        self.assertEqual(res2.body, "")

    def test_unknown_industry_and_missing_owner_fallback(self) -> None:
        row = {
            "Business": "XYZ ENTERPRISES",
            "Category": "miscellaneous_craft",
            "Website": "",
            "Why a lead": "NO WEBSITE",
            "owner_name": "",
        }
        res = email_composer.compose_email(row, self.settings)
        self.assertFalse(res.needs_review)
        self.assertEqual(res.industry, "default")
        self.assertTrue(res.body.startswith("Hi Xyz Enterprises team,"))


class TestReplyParserAndSuppression(unittest.TestCase):
    def test_yes_reply_quoting_opt_out_line_is_not_suppressed(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sup_path = tmp_path / "do_not_email.csv"
            q_path = tmp_path / "queue.json"

            # Seed a queued follow-up
            scheduler.save_queue(
                [
                    {
                        "id": "fu1",
                        "stage": "followup",
                        "email": "owner@spicegarden.example",
                        "status": "queued",
                        "approved": False,
                    }
                ],
                q_path,
            )

            incoming_body = (
                "Yes, please send a sample over!\n\n"
                "On Tue, Dec 16, 2026 at 11:00 AM Alex <alex@northstar.example> wrote:\n"
                "> Can I make a sample for Spice Garden and send it over?\n"
                '> Not for you? Reply "no" and I won\'t email again.\n'
            )
            classified = reply_parser.classify_reply(
                subject="Re: Quick idea for Spice Garden",
                body=incoming_body,
                from_email="owner@spicegarden.example",
            )
            self.assertEqual(classified.kind, "reply")

            summary = scheduler.apply_reply_events(
                [
                    {
                        "from_email": "owner@spicegarden.example",
                        "kind": classified.kind,
                        "new_text": classified.new_text,
                        "reason": classified.reason,
                    }
                ],
                suppression_path=sup_path,
                path=q_path,
            )
            self.assertEqual(summary["replied"], 1)
            self.assertEqual(summary["opt_out"], 0)
            self.assertFalse(suppression.is_suppressed("owner@spicegarden.example", sup_path))

            items = scheduler.load_queue(q_path)
            self.assertEqual(items[0]["status"], "replied")

    def test_exact_opt_out_and_ambiguous_and_bounce_and_ooo(self) -> None:
        self.assertEqual(
            reply_parser.classify_reply(body="no.", from_email="a@b.com").kind,
            "opt_out",
        )
        self.assertEqual(
            reply_parser.classify_reply(body="Unsubscribe", from_email="a@b.com").kind,
            "opt_out",
        )
        self.assertEqual(
            reply_parser.classify_reply(body="No, maybe next quarter", from_email="a@b.com").kind,
            "ambiguous",
        )
        self.assertEqual(
            reply_parser.classify_reply(
                subject="Undeliverable: Quick idea",
                body="550 5.1.1 User unknown",
                from_email="MAILER-DAEMON@googlemail.com",
            ).kind,
            "bounce",
        )
        self.assertEqual(
            reply_parser.classify_reply(
                subject="Automatic reply: Out of Office",
                body="I am away from the office until Monday.",
                from_email="a@b.com",
            ).kind,
            "ooo",
        )


class TestSchedulerSafeguards(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = {
            **settings_store.DEFAULT_SETTINGS,
            "timezone": "Asia/Kolkata",
            "send_days": [0, 1, 2, 3, 4, 5],  # Mon-Sat
            "send_start_hour": 10,
            "send_end_hour": 18,
            "daily_cap": 20,
            "live_sending_enabled": True,
        }

    def test_restart_with_overdue_emails_does_not_burst_send(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            q_path = tmp_path / "queue.json"
            sup_path = tmp_path / "do_not_email.csv"

            past = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
            scheduler.save_queue(
                [
                    {
                        "id": "old1",
                        "idempotency_key": "a@b.com::initial::f.xlsx",
                        "stage": "initial",
                        "email": "a@b.com",
                        "subject": "Quick idea for Test",
                        "body": "Hi Test team,\n\nTest?",
                        "approved": True,
                        "status": "queued",
                        "scheduled_at": past,
                    }
                ],
                q_path,
            )

            counts = scheduler.reconcile_on_startup(q_path)
            self.assertEqual(counts["overdue"], 1)

            sent_calls: list[dict] = []
            dispatched = scheduler.process_due_items(
                settings=self.settings,
                send_fn=lambda it: sent_calls.append(it) or "<id>",
                suppression_path=sup_path,
                path=q_path,
            )
            self.assertEqual(len(dispatched), 0)
            self.assertEqual(len(sent_calls), 0)
            self.assertEqual(scheduler.load_queue(q_path)[0]["status"], "overdue")

    def test_duplicate_send_prevention_and_crash_recovery(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            q_path = tmp_path / "queue.json"
            sup_path = tmp_path / "do_not_email.csv"
            now = datetime(2026, 12, 16, 5, 0, tzinfo=timezone.utc)  # 10:30 IST Wed

            # Simulate item left in 'sending' state after a crash
            scheduler.save_queue(
                [
                    {
                        "id": "crashed1",
                        "idempotency_key": "dup@b.com::initial::f.xlsx",
                        "stage": "initial",
                        "email": "dup@b.com",
                        "subject": "Quick idea for Dup",
                        "body": "Hi Dup team,\n\nCan I send a sample?",
                        "approved": True,
                        "status": "sending",
                        "scheduled_at": (now - timedelta(minutes=5)).isoformat(),
                    }
                ],
                q_path,
            )

            counts = scheduler.reconcile_on_startup(q_path, now_utc=now)
            self.assertEqual(counts["interrupted"], 1)
            self.assertEqual(scheduler.load_queue(q_path)[0]["status"], "interrupted")

            sent_calls: list[dict] = []
            scheduler.process_due_items(
                settings=self.settings,
                send_fn=lambda it: sent_calls.append(it) or "<msg-1>",
                suppression_path=sup_path,
                path=q_path,
                now_utc=now,
            )
            self.assertEqual(len(sent_calls), 0)

    def test_editing_approved_email_resets_approval_and_blocks_send(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            q_path = tmp_path / "queue.json"
            sup_path = tmp_path / "do_not_email.csv"
            now = datetime(2026, 12, 16, 5, 0, tzinfo=timezone.utc)  # 10:30 IST

            item = scheduler.enqueue_initial_email(
                {
                    "email": "lead@salon.example",
                    "business": "Glow Salon",
                    "short_name": "Glow Salon",
                    "industry": "salon",
                    "needs_review": False,
                },
                subject="Quick idea for Glow Salon",
                body="Hi Glow Salon team,\n\nCan I send a sample?",
                approved=True,
                settings=self.settings,
                path=q_path,
                now_utc=now,
            )
            self.assertTrue(item["approved"])

            edited = scheduler.update_item_copy(
                item["id"],
                subject="Quick idea for Glow Salon",
                body="Hi Glow Salon team,\n\nEdited text. Can I send a sample?",
                path=q_path,
            )
            self.assertFalse(edited["approved"])

            sent_calls: list[dict] = []
            scheduler.process_due_items(
                settings=self.settings,
                send_fn=lambda it: sent_calls.append(it) or "<msg-2>",
                suppression_path=sup_path,
                path=q_path,
                now_utc=now + timedelta(minutes=1),
            )
            self.assertEqual(len(sent_calls), 0)

            scheduler.set_item_approval(item["id"], approved=True, path=q_path)
            dispatched = scheduler.process_due_items(
                settings=self.settings,
                send_fn=lambda it: sent_calls.append(it) or "<msg-2>",
                suppression_path=sup_path,
                path=q_path,
                now_utc=now + timedelta(minutes=1),
            )
            self.assertEqual(len(dispatched), 1)
            # Follow-up created automatically MUST start unapproved
            all_items = scheduler.load_queue(q_path)
            followups = [it for it in all_items if it["stage"] == "followup"]
            self.assertEqual(len(followups), 1)
            self.assertFalse(followups[0]["approved"])

    def test_send_window_avoids_sunday_and_industry_busy_hours(self) -> None:
        tz = scheduler._resolve_tz("Asia/Kolkata")
        # Sunday 11:00 IST -> must move to Monday 10:00 IST
        sunday_ist = datetime(2026, 12, 20, 11, 0, tzinfo=tz).astimezone(timezone.utc)
        slot = scheduler.next_valid_send_time(sunday_ist, industry="restaurant", settings=self.settings)
        local_slot = slot.astimezone(tz)
        self.assertEqual(local_slot.weekday(), 0)  # Monday
        self.assertEqual(local_slot.hour, 10)

        # Restaurant during lunch rush (12:30 IST) -> must skip to 14:30 IST
        lunch_ist = datetime(2026, 12, 16, 12, 30, tzinfo=tz).astimezone(timezone.utc)
        slot2 = scheduler.next_valid_send_time(lunch_ist, industry="restaurant", settings=self.settings)
        local_slot2 = slot2.astimezone(tz)
        self.assertEqual((local_slot2.hour, local_slot2.minute), (14, 30))

    def test_dry_run_mode_blocks_live_dispatch(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            q_path = tmp_path / "queue.json"
            sup_path = tmp_path / "do_not_email.csv"
            now = datetime(2026, 12, 16, 5, 0, tzinfo=timezone.utc)

            dry_settings = {**self.settings, "live_sending_enabled": False}
            scheduler.enqueue_initial_email(
                {
                    "email": "dry@shop.example",
                    "business": "Craft Shop",
                    "short_name": "Craft Shop",
                    "industry": "shop",
                    "needs_review": False,
                },
                subject="Quick idea for Craft Shop",
                body="Hi Craft Shop team,\n\nCan I send a sample?",
                approved=True,
                settings=dry_settings,
                path=q_path,
                now_utc=now,
            )
            sent_calls: list[dict] = []
            dispatched = scheduler.process_due_items(
                settings=dry_settings,
                send_fn=lambda it: sent_calls.append(it) or "<never>",
                suppression_path=sup_path,
                path=q_path,
                now_utc=now + timedelta(minutes=1),
            )
            self.assertEqual(len(dispatched), 0)
            self.assertEqual(len(sent_calls), 0)


class TestSignatureRegression(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = {
            **settings_store.DEFAULT_SETTINGS,
            "sender_name": "Alex Rivera",
            "company": "Northstar",
            "sender_email": "alex@northstar.example",
            "show_logo": True,
        }

    def test_resolve_logo_src_modes(self) -> None:
        self.assertEqual(
            signature.resolve_logo_src({**self.cfg, "show_logo": False, "logo_mode": "cid"}),
            (None, None),
        )
        with mock.patch.object(signature, "load_env_values", return_value={}):
            self.assertEqual(
                signature.resolve_logo_src({**self.cfg, "logo_mode": "none"}),
                (None, None),
            )
            self.assertEqual(
                signature.resolve_logo_src({**self.cfg, "logo_mode": "url", "logo_url": ""}),
                (None, None),
            )
            self.assertEqual(
                signature.resolve_logo_src({**self.cfg, "logo_mode": "url", "logo_url": "https://cdn.example/mark.png"}),
                ("https://cdn.example/mark.png", None),
            )

        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            fake_png = Path(tmp) / "mark.png"
            fake_png.write_bytes(b"\x89PNG\r\n\x1a\nfake")
            with mock.patch.object(signature, "DEFAULT_LOGO_PNG", fake_png), mock.patch.object(
                signature, "load_env_values", return_value={}
            ):
                prev_src, prev_path = signature.resolve_logo_src(
                    {**self.cfg, "logo_mode": "cid"}, preview=True
                )
                self.assertTrue(prev_src and prev_src.startswith("data:image/png;base64,"))
                self.assertIsNone(prev_path)

                live_src, live_path = signature.resolve_logo_src(
                    {**self.cfg, "logo_mode": "cid"}, preview=False
                )
                self.assertEqual(live_src, "cid:genpixel-mark")
                self.assertEqual(live_path, fake_png)

    def test_borderless_signature_opt_out_dedup_and_title_escape(self) -> None:
        sig_html = signature.render_signature_html(self.cfg, logo_src="cid:genpixel-mark")
        self.assertIn("border-top:1px solid #E5E7EB", sig_html)
        self.assertIn('width="40" height="40"', sig_html)
        self.assertNotIn("#FAFAFA", sig_html)
        self.assertNotIn("border-radius:10px", sig_html)

        body_with_opt_out = f"Hi team,\n\nQuick question?\n\n{signature.OPT_OUT_LINE}"
        html_doc = signature.build_email_html(
            body_with_opt_out,
            self.cfg,
            subject='Quick idea <script>&"test"',
        )
        self.assertEqual(html_doc.count(html.escape(signature.OPT_OUT_LINE)), 1)
        self.assertIn("<title>Quick idea &lt;script&gt;&amp;&quot;test&quot;</title>", html_doc)


class TestComposerAndProfilesRegression(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = {
            **settings_store.DEFAULT_SETTINGS,
            "sender_name": "Alex Rivera",
            "company": "Northstar",
            "sender_email": "alex@northstar.example",
        }

    def test_copy_dedup_normalization_and_possessive(self) -> None:
        self.assertEqual(email_composer.normalize_business_name("The_best_beer_bar"), "The Best Beer Bar")
        self.assertEqual(email_composer._possessive("Consol Flexibles"), "Consol Flexibles'")
        self.assertEqual(email_composer._possessive("Swiss Pac"), "Swiss Pac's")

        row = {
            "Business": "Shree Flour Mill",
            "Category": "food_and_beverage_store",
            "Website": "",
            "Why a lead": "NO WEBSITE",
        }
        cfg = {
            **self.settings,
            "service_offered": "a clean, mobile-friendly website for more customer inquiries",
        }
        composed = email_composer.compose_email(row, cfg)
        self.assertFalse(composed.needs_review)
        self.assertEqual(composed.body.lower().count("for more customer inquiries"), 1)

    def test_provisional_and_needs_render_gating(self) -> None:
        base_row = {
            "Business": "Provisional Cafe",
            "Category": "cafe",
            "Website": "https://provcafe.example",
            "Why a lead": "Slow load 5200ms; Not mobile friendly",
            "load_ms": "5200",
            "mobile_friendly": "no",
        }
        for flag in ({"Confidence": "provisional"}, {"Needs render": "yes"}):
            with self.subTest(flag=flag):
                res = email_composer.compose_email({**base_row, **flag}, self.settings)
                self.assertTrue(res.needs_review)
                self.assertEqual(res.body, "")

        # Deterministic unreachable / no-https signals still allowed even if provisional
        for override, snippet in (
            ({"site_reachable": "no"}, "didn't load properly"),
            ({"has_https": "no"}, "Not Secure"),
        ):
            with self.subTest(override=override):
                res = email_composer.compose_email(
                    {**base_row, "Confidence": "provisional", **override}, self.settings
                )
                self.assertFalse(res.needs_review)
                self.assertIn(snippet, res.body)

    def test_compose_followup_subject_fallbacks(self) -> None:
        cases = [
            "",
            "Re: Re:   ",
            "Very long original subject exceeding forty five characters easily",
        ]
        for orig in cases:
            with self.subTest(orig=orig):
                subj, body = email_composer.compose_followup(
                    short_name="CarePlus", owner_name="Meera", original_subject=orig
                )
                self.assertEqual(
                    email_composer.validate_email_copy(subj, body, short_name="CarePlus"),
                    [],
                )

    def test_rewrite_with_gemini_non_dict_json_and_service_offered(self) -> None:
        row = {
            "Business": "Aroma Kitchen",
            "Category": "restaurant",
            "Website": "",
            "Why a lead": "NO WEBSITE",
        }
        fake_resp = mock.MagicMock()
        fake_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": '["not", "a", "dict"]'}]}}]
        }
        with mock.patch("requests.post", return_value=fake_resp) as post_mock:
            composed, used, err = email_composer.rewrite_with_gemini(
                row,
                {**self.settings, "service_offered": "custom landing pages"},
                api_key="fake-key",
            )
            self.assertFalse(used)
            self.assertIn("not a JSON object", err)
            self.assertTrue(composed.body)
            sent_prompt = post_mock.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"]
            self.assertIn("custom landing pages", sent_prompt)

    def test_resolve_industry_word_boundaries(self) -> None:
        cases = [
            ("food_and_beverage_store", "Shree Flour Mill", "shop"),
            ("teacher", "Bright Teacher Academy", "default"),
            ("coworking_space", "Open Space Hub", "default"),
            ("social_media", "Facebook Marketing Co", "default"),
            ("restaurants", "The_best_beer_bar", "restaurant"),
        ]
        for cat, biz, expected in cases:
            with self.subTest(cat=cat, biz=biz):
                self.assertEqual(industry_profiles.resolve_industry(cat, biz).key, expected)


class TestSettingsRegression(unittest.TestCase):
    def test_repo_settings_safe_defaults(self) -> None:
        raw = json.loads((ROOT_DIR / "data" / "settings.json").read_text(encoding="utf-8"))
        self.assertFalse(raw["live_sending_enabled"])
        self.assertFalse(raw["show_logo"])
        self.assertFalse(raw["include_links_in_signature"])
        self.assertEqual(raw["daily_cap"], 15)

    def test_load_settings_env_alignment_and_override(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env_path = tmp_path / ".env"
            settings_path = tmp_path / "settings.json"
            env_path.write_text(
                "GMAIL_USER=real.sender@example.com\nREPLY_TO=replies@example.com\n",
                encoding="utf-8",
            )
            settings_path.write_text(
                json.dumps({"sender_email": "stale@old.example"}), encoding="utf-8"
            )
            with mock.patch.dict("os.environ", {}, clear=False):
                cfg = settings_store.load_settings(settings_path=settings_path, env_path=env_path)
                self.assertEqual(cfg["sender_email"], "replies@example.com")

                settings_path.write_text(
                    json.dumps({"sender_email": "custom@other.example", "allow_reply_to_override": True}),
                    encoding="utf-8",
                )
                cfg2 = settings_store.load_settings(settings_path=settings_path, env_path=env_path)
                self.assertEqual(cfg2["sender_email"], "custom@other.example")


class TestMailerRegression(unittest.TestCase):
    def test_load_leads_xlsx_crm_merge_preserves_audit_fields(self) -> None:
        import openpyxl

        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            xlsx_path = tmp_path / "leads.xlsx"
            crm_path = tmp_path / "leads_crm.csv"

            wb = openpyxl.Workbook()
            ws = wb.active
            ws.append(["Business", "City", "Phone", "Category", "Tier", "Website"])
            ws.append(["CarePlus Dental", "Pune", "999999", "dental_clinic", "A", "https://care.example"])
            wb.save(xlsx_path)

            with crm_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(
                    f,
                    fieldnames=[
                        "Business",
                        "City",
                        "Phone",
                        "Email",
                        "email_status",
                        "qualify_reason",
                        "load_ms",
                        "a11y_top_issues",
                        "Confidence",
                        "Needs render",
                    ],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "Business": "CarePlus Dental",
                        "City": "Pune",
                        "Phone": "999999",
                        "Email": "info@care.example",
                        "email_status": "deliverable",
                        "qualify_reason": "Slow load",
                        "load_ms": "4800",
                        "a11y_top_issues": "missing-alt",
                        "Confidence": "high",
                        "Needs render": "no",
                    }
                )

            rows = mailer.load_leads(xlsx_path)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["Email"], "info@care.example")
            self.assertEqual(rows[0]["qualify_reason"], "Slow load")
            self.assertEqual(rows[0]["load_ms"], "4800")
            self.assertEqual(rows[0]["a11y_top_issues"], "missing-alt")

    def test_evaluate_lead_rejects_blank_status_blank_tier_and_noncommercial(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            sup_path = Path(tmp) / "do_not_email.csv"
            with mock.patch.object(
                mailer.suppression, "is_suppressed", side_effect=lambda em: suppression.is_suppressed(em, sup_path)
            ):
                cases = [
                    ({"Email": "a@b.com", "email_status": "", "Tier": "A", "Category": "shop"}, "email_blank"),
                    ({"Email": "a@b.com", "email_status": "deliverable", "Tier": "", "Category": "shop"}, "tier_blank"),
                    (
                        {
                            "Email": "a@b.com",
                            "email_status": "deliverable",
                            "Tier": "A",
                            "Category": "social_or_community_service",
                        },
                        "non_commercial",
                    ),
                    (
                        {
                            "Email": "a@b.com",
                            "email_status": "deliverable",
                            "Tier": "A",
                            "Category": "charity_foundation",
                        },
                        "non_commercial",
                    ),
                ]
                for row, expected in cases:
                    with self.subTest(expected=expected):
                        ok, reason = mailer.evaluate_lead(
                            row, allowed_tiers={"A", "B"}, sent_emails=set(), extra_brands=[]
                        )
                        self.assertFalse(ok)
                        self.assertEqual(reason, expected)

    def test_send_via_gmail_validation_ssl_default_formataddr_and_cid(self) -> None:
        with self.assertRaises(ValueError):
            mailer.send_via_gmail(
                gmail_user="me@example.com",
                gmail_app_password="secret",
                to_email="you@example.com",
                subject="",
                body="Hello?",
                dry_run=True,
            )
        with self.assertRaises(ValueError):
            mailer.send_via_gmail(
                gmail_user="me@example.com",
                gmail_app_password="secret",
                to_email="you@example.com",
                subject="Hi",
                body="   ",
                dry_run=True,
            )

        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            fake_png = Path(tmp) / "genpixel-mark.png"
            fake_png.write_bytes(b"\x89PNG\r\n\x1a\nfake")
            captured: list[EmailMessage] = []
            smtp_inst = mock.MagicMock()
            smtp_inst.send_message.side_effect = lambda m: captured.append(m)
            smtp_cm = mock.MagicMock()
            smtp_cm.__enter__.return_value = smtp_inst

            with mock.patch.object(signature, "DEFAULT_LOGO_PNG", fake_png), mock.patch.object(
                signature, "load_env_values", return_value={}
            ), mock.patch.object(
                mailer, "load_signature_config", return_value={**settings_store.DEFAULT_SETTINGS}
            ), mock.patch("smtplib.SMTP_SSL", return_value=smtp_cm) as ssl_mock:
                mailer.send_via_gmail(
                    gmail_user="me@example.com",
                    gmail_app_password="app-password",
                    to_email="you@example.com",
                    subject="Quick idea",
                    body="Hi team,\n\nCan I send a sample?",
                    sender_name="Alex Rivera",
                    settings={"show_logo": True, "logo_mode": "cid"},
                    dry_run=False,
                )
                ssl_mock.assert_called_once_with("smtp.gmail.com", 465, timeout=30)
                self.assertEqual(len(captured), 1)
                msg = captured[0]
                self.assertEqual(msg["From"], "Alex Rivera <me@example.com>")
                cids = [p.get("Content-ID") for p in msg.walk() if p.get("Content-ID")]
                self.assertIn("<genpixel-mark>", cids)

    def test_mailer_main_dedup_needs_review_and_mid_batch_sent_tracking(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_path = tmp_path / "batch.csv"
            sent_log = tmp_path / "sent_log.csv"
            sup_path = tmp_path / "do_not_email.csv"

            with csv_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(
                    f,
                    fieldnames=["Business", "Category", "City", "Tier", "Email", "email_status", "Website", "Why a lead"],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "Business": "Alpha Shop",
                        "Category": "shop",
                        "City": "Vadodara",
                        "Tier": "A",
                        "Email": "dup@shop.example",
                        "email_status": "deliverable",
                        "Website": "",
                        "Why a lead": "NO WEBSITE",
                    }
                )
                writer.writerow(
                    {
                        "Business": "Alpha Shop Duplicate",
                        "Category": "shop",
                        "City": "Vadodara",
                        "Tier": "A",
                        "Email": "DUP@shop.example",
                        "email_status": "deliverable",
                        "Website": "",
                        "Why a lead": "NO WEBSITE",
                    }
                )
                writer.writerow(
                    {
                        "Business": "Blank Review Cafe",
                        "Category": "cafe",
                        "City": "Vadodara",
                        "Tier": "A",
                        "Email": "review@cafe.example",
                        "email_status": "deliverable",
                        "Website": "https://cafe.example",
                        "Why a lead": "",
                    }
                )

            sent_calls: list[str] = []
            orig_load_sent = mailer.load_sent_emails
            orig_append_sent = mailer.append_sent_log
            orig_is_sup = suppression.is_suppressed
            with sent_log.open("w", encoding="utf-8", newline="") as f:
                csv.DictWriter(f, fieldnames=mailer.SENT_LOG_FIELDS).writeheader()

            with mock.patch.object(
                mailer, "load_env", return_value={"GMAIL_USER": "me@example.com", "GMAIL_APP_PASSWORD": "pass"}
            ), mock.patch.object(
                mailer, "load_settings", return_value=settings_store.DEFAULT_SETTINGS
            ), mock.patch.object(
                mailer, "load_sent_emails", side_effect=lambda p=None: orig_load_sent(sent_log)
            ), mock.patch.object(
                mailer, "append_sent_log", side_effect=lambda entry, p=None: orig_append_sent(entry, sent_log)
            ), mock.patch.object(
                mailer, "load_exclude_brands", return_value=[]
            ), mock.patch.object(
                suppression, "is_suppressed", side_effect=lambda em, p=None, lp=None: orig_is_sup(em, sup_path)
            ), mock.patch.object(
                mailer, "send_via_gmail", side_effect=lambda **kw: sent_calls.append(kw["to_email"]) or "<id>"
            ):
                with redirect_stdout(io.StringIO()):
                    rc = mailer.main(["--input", str(csv_path), "--send", "--delay", "0"])
                self.assertEqual(rc, 0)
                self.assertEqual(sent_calls, ["dup@shop.example"])
                with sent_log.open("r", encoding="utf-8", newline="") as f:
                    rows = list(csv.DictReader(f))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["email"], "dup@shop.example")

    def test_mailer_test_to_validation_rejects_blank_and_malformed(self) -> None:
        for bad_val in ("   ", "bad"):
            with self.subTest(test_to=bad_val):
                stderr_buf = io.StringIO()
                with mock.patch.object(mailer, "load_leads") as load_mock, mock.patch.object(
                    mailer, "send_via_gmail"
                ) as send_mock, mock.patch.object(mailer, "append_sent_log") as log_mock:
                    with redirect_stderr(stderr_buf):
                        rc = mailer.main(["--input", "unused.xlsx", "--test-to", bad_val])
                self.assertEqual(rc, 2)
                self.assertIn("--test-to", stderr_buf.getvalue())
                load_mock.assert_not_called()
                send_mock.assert_not_called()
                log_mock.assert_not_called()

    def test_mailer_test_to_skips_needs_review_before_limit_and_never_logs(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_path = tmp_path / "batch.csv"
            sent_log = tmp_path / "sent_log.csv"
            sup_path = tmp_path / "do_not_email.csv"

            with csv_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(
                    f,
                    fieldnames=["Business", "Category", "City", "Tier", "Email", "email_status", "Website", "Why a lead"],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "Business": "Needs Review Cafe",
                        "Category": "cafe",
                        "City": "Vadodara",
                        "Tier": "A",
                        "Email": "review@cafe.example",
                        "email_status": "deliverable",
                        "Website": "https://cafe.example",
                        "Why a lead": "",
                    }
                )
                writer.writerow(
                    {
                        "Business": "Valid Bistro",
                        "Category": "restaurant",
                        "City": "Vadodara",
                        "Tier": "A",
                        "Email": "owner@validbistro.example",
                        "email_status": "deliverable",
                        "Website": "",
                        "Why a lead": "NO WEBSITE",
                    }
                )

            with sent_log.open("w", encoding="utf-8", newline="") as f:
                csv.DictWriter(f, fieldnames=mailer.SENT_LOG_FIELDS).writeheader()

            cfg = {
                **settings_store.DEFAULT_SETTINGS,
                "live_sending_enabled": False,
                "sender_name": "Settings Sender",
                "sender_email": "reply@settings.example",
            }
            orig_load_sent = mailer.load_sent_emails
            orig_append_sent = mailer.append_sent_log
            orig_is_sup = suppression.is_suppressed

            def _read_sent_log() -> list[dict[str, str]]:
                with sent_log.open("r", encoding="utf-8", newline="") as f:
                    return list(csv.DictReader(f))

            with mock.patch.object(
                mailer, "load_env", return_value={"GMAIL_USER": "me@example.com", "GMAIL_APP_PASSWORD": "pass"}
            ), mock.patch.object(
                mailer, "load_settings", return_value=cfg
            ), mock.patch.object(
                mailer, "load_sent_emails", side_effect=lambda p=None: orig_load_sent(sent_log)
            ), mock.patch.object(
                mailer, "append_sent_log", side_effect=lambda entry, p=None: orig_append_sent(entry, sent_log)
            ), mock.patch.object(
                mailer, "load_exclude_brands", return_value=[]
            ), mock.patch.object(
                suppression, "is_suppressed", side_effect=lambda em, p=None, lp=None: orig_is_sup(em, sup_path)
            ):
                # 1) Dry-run selects row 2 and writes nothing to sent_log.csv
                dry_out = io.StringIO()
                with mock.patch.object(mailer, "send_via_gmail") as send_mock:
                    with redirect_stdout(dry_out):
                        rc_dry = mailer.main(
                            ["--input", str(csv_path), "--limit", "1", "--test-to", "test@example.com"]
                        )
                self.assertEqual(rc_dry, 0)
                send_mock.assert_not_called()
                self.assertIn("Valid Bistro", dry_out.getvalue())
                self.assertNotIn("Needs Review Cafe", dry_out.getvalue())
                self.assertIn("-> test@example.com", dry_out.getvalue())
                self.assertEqual(_read_sent_log(), [])

                # 2) Mocked --send uses settings["sender_name"] even when live_sending_enabled=False, and does not log
                captured_sends: list[dict] = []
                with redirect_stdout(io.StringIO()):
                    with mock.patch.object(
                        mailer, "send_via_gmail", side_effect=lambda **kw: captured_sends.append(kw) or "<msg-test>"
                    ):
                        rc_send = mailer.main(
                            ["--input", str(csv_path), "--send", "--limit", "1", "--test-to", "test@example.com"]
                        )
                self.assertEqual(rc_send, 0)
                self.assertEqual(len(captured_sends), 1)
                self.assertEqual(captured_sends[0]["to_email"], "test@example.com")
                self.assertEqual(captured_sends[0]["sender_name"], "Settings Sender")
                self.assertEqual(captured_sends[0]["reply_to"], "reply@settings.example")
                self.assertIn("Valid Bistro", captured_sends[0]["subject"])
                self.assertEqual(_read_sent_log(), [])

                # 3) Mocked --send raising SMTPException returns 1 and does NOT write failed entry to sent_log.csv
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with mock.patch.object(
                        mailer, "send_via_gmail", side_effect=smtplib.SMTPException("simulated failure")
                    ):
                        rc_fail = mailer.main(
                            ["--input", str(csv_path), "--send", "--limit", "1", "--test-to", "test@example.com"]
                        )
                self.assertEqual(rc_fail, 1)
                self.assertEqual(_read_sent_log(), [])


class TestReplyParserAndSuppressionRegression(unittest.TestCase):
    def test_extract_bounce_recipients_all_sources_and_exclusions(self) -> None:
        outer = EmailMessage()
        outer["From"] = "MAILER-DAEMON@googlemail.com"
        outer["To"] = "me@sender.example"
        outer["X-Failed-Recipients"] = "xfailed@bounced.example, me@sender.example"
        outer.set_content("Your message to body-only@bounced.example could not be delivered.")
        outer.make_mixed()

        dsn = EmailMessage()
        dsn.add_header("Content-Type", "message/delivery-status")
        dsn.set_payload(
            "Reporting-MTA: dns; mail.example\n"
            "Final-Recipient: rfc822; final@bounced.example\n"
            "Original-Recipient: rfc822; orig@bounced.example\n"
        )
        outer.attach(dsn)

        embedded = EmailMessage()
        embedded["From"] = "me@sender.example"
        embedded["To"] = "inner-to@bounced.example"
        embedded_part = EmailMessage()
        embedded_part.add_header("Content-Type", "message/rfc822")
        embedded_part.set_payload([embedded])
        outer.attach(embedded_part)

        recipients = reply_parser.extract_bounce_recipients(
            outer, body="postmaster@isp.example me@sender.example", own_addr="me@sender.example"
        )
        self.assertIn("xfailed@bounced.example", recipients)
        self.assertIn("final@bounced.example", recipients)
        self.assertIn("orig@bounced.example", recipients)
        self.assertIn("inner-to@bounced.example", recipients)
        self.assertNotIn("me@sender.example", recipients)
        self.assertNotIn("mailer-daemon@googlemail.com", recipients)

    def test_wrapped_quote_outlook_yahoo_opt_outs_and_html_only(self) -> None:
        wrapped = (
            "Please unsubscribe\n\n"
            "On Tue, Dec 16, 2026 at 11:00 AM\n"
            "Alex Rivera <alex@northstar.example>\n"
            "wrote:\n"
            "> Can I send a sample?\n"
        )
        self.assertEqual(reply_parser.strip_quoted_and_signature(wrapped), "Please unsubscribe")
        self.assertEqual(
            reply_parser.classify_reply(body=wrapped, from_email="a@b.com").kind, "opt_out"
        )

        for sig_line in ("Get Outlook for Android", "Get Outlook for iOS", "Sent from Yahoo Mail on Android"):
            with self.subTest(sig_line=sig_line):
                txt = f"No thanks\n\n{sig_line}\nSent from mobile"
                self.assertEqual(reply_parser.strip_quoted_and_signature(txt), "No thanks")
                self.assertEqual(reply_parser.classify_reply(body=txt, from_email="a@b.com").kind, "opt_out")

        for phrase in ("no thank you", "remove me", "stop emailing me", "do not email"):
            with self.subTest(phrase=phrase):
                self.assertEqual(
                    reply_parser.classify_reply(body=phrase, from_email="a@b.com").kind, "opt_out"
                )

        html_msg = EmailMessage()
        html_msg.set_content("<html><body><p>Stop emailing me</p></body></html>", subtype="html")
        self.assertEqual(reply_parser._extract_plain_body(html_msg), "Stop emailing me")

    def test_fetch_recent_replies_spam_and_since_fallback(self) -> None:
        bounce_msg = EmailMessage()
        bounce_msg["From"] = "mailer-daemon@googlemail.com"
        bounce_msg["Subject"] = "Delivery Status Notification (Failure)"
        bounce_msg["X-Failed-Recipients"] = "dead@client.example"
        bounce_msg.set_content("550 5.1.1 User unknown")

        opt_html_msg = EmailMessage()
        opt_html_msg["From"] = "Client <optout@client.example>"
        opt_html_msg["Subject"] = "Re: Quick idea"
        opt_html_msg.set_content("<div>No thanks</div>", subtype="html")

        class FakeIMAP:
            def __init__(self) -> None:
                self.selected: list[str] = []
                self.current = ""

            def select(self, mailbox: str, readonly: bool = True) -> tuple[str, list[bytes]]:
                self.selected.append(mailbox)
                self.current = mailbox
                if mailbox == '"[Gmail]/Spam"':
                    return "OK", [b"1"]
                if mailbox == "INBOX":
                    return "OK", [b"1"]
                raise imaplib.IMAP4.error("No such folder")

            def search(self, _charset, *criteria: str):
                if criteria[0] == "SINCE":
                    return "NO", []
                return "OK", [b"1"]

            def fetch(self, mid: bytes, _spec: str):
                raw = opt_html_msg.as_bytes() if self.current == '"[Gmail]/Spam"' else bounce_msg.as_bytes()
                return "OK", [(b"1 (RFC822)", raw)]

        fake = FakeIMAP()
        events = reply_parser.fetch_recent_replies(
            gmail_user="me@sender.example",
            gmail_app_password="pass",
            imap_client=fake,
            folders=("INBOX", "[Gmail]/Spam", "[Gmail]/Missing"),
        )
        self.assertIn('"[Gmail]/Spam"', fake.selected)
        kinds = {e["kind"]: e for e in events}
        self.assertEqual(kinds["bounce"]["target_emails"], ["dead@client.example"])
        self.assertEqual(kinds["opt_out"]["from_email"], "optout@client.example")
        self.assertEqual(kinds["opt_out"]["new_text"], "No thanks")

    def test_fetch_recent_replies_uid_size_bounded_and_text_before_header_order(self) -> None:
        normal_msg = EmailMessage()
        normal_msg["From"] = "Small <small@client.example>"
        normal_msg["Subject"] = "Re: Normal message"
        normal_msg.set_content("Yes, please send a sample.")

        class FakeUIDIMAP:
            def __init__(self) -> None:
                self.uid_calls: list[tuple[str, tuple]] = []

            def select(self, mailbox: str, readonly: bool = True) -> tuple[str, list[bytes]]:
                return "OK", [b"2"]

            def uid(self, cmd: str, *args):
                self.uid_calls.append((cmd, args))
                if cmd == "SEARCH":
                    return "OK", [b"10 11"]
                if cmd == "FETCH":
                    target, spec = args[0], args[1]
                    if spec == "(RFC822.SIZE)":
                        # Mixed attribute ordering: RFC822.SIZE before UID on UID 10, UID before RFC822.SIZE on UID 11
                        return "OK", [
                            b"1 (RFC822.SIZE 512 UID 10)",
                            b"2 (UID 11 RFC822.SIZE 2097152)",
                        ]
                    if target == b"11" and "HEADER" in spec:
                        # Server returns BODY[TEXT] before BODY[HEADER]
                        return "OK", [
                            (b"2 (UID 11 BODY[TEXT]<0> {11}", b"No thanks.\n"),
                            (b" BODY[HEADER] {55}", b"From: Big <big@client.example>\r\nSubject: Re: Oversized"),
                            b")",
                        ]
                    if target == b"10" and spec == "(BODY.PEEK[])":
                        return "OK", [(b"1 (UID 10 BODY[] {100})", normal_msg.as_bytes())]
                return "NO", []

        fake = FakeUIDIMAP()
        events = reply_parser.fetch_recent_replies(
            gmail_user="me@sender.example",
            gmail_app_password="pass",
            imap_client=fake,
            folders=("INBOX",),
            max_message_bytes=1024,
        )

        self.assertEqual(fake.uid_calls[0][0], "SEARCH")
        self.assertEqual(fake.uid_calls[0][1][1], "SINCE")
        self.assertIn(("FETCH", (b"10,11", "(RFC822.SIZE)")), fake.uid_calls)
        self.assertIn(
            ("FETCH", (b"11", "(BODY.PEEK[HEADER] BODY.PEEK[TEXT]<0.16384>)")),
            fake.uid_calls,
        )
        self.assertIn(("FETCH", (b"10", "(BODY.PEEK[])")), fake.uid_calls)

        by_email = {e["from_email"]: e for e in events}
        self.assertEqual(by_email["big@client.example"]["kind"], "opt_out")
        self.assertEqual(by_email["big@client.example"]["subject"], "Re: Oversized")
        self.assertEqual(by_email["big@client.example"]["new_text"], "No thanks.")
        self.assertEqual(by_email["small@client.example"]["kind"], "reply")

    def test_fetch_recent_replies_per_message_timeout_preserves_inbox_and_reconnects(self) -> None:
        inbox_msg = EmailMessage()
        inbox_msg["From"] = "Lead One <one@client.example>"
        inbox_msg["Subject"] = "Re: Quick idea"
        inbox_msg.set_content("Yes, send details.")

        spam_msg = EmailMessage()
        spam_msg["From"] = "Lead Two <two@client.example>"
        spam_msg["Subject"] = "Re: Quick idea"
        spam_msg.set_content("No thanks.")

        class TimeoutSecondMsgClient:
            def __init__(self, idx: int) -> None:
                self.idx = idx
                self.folder = ""
                self.logged_out = False
                self.shutdown_called = False

            def login(self, user: str, pw: str):
                return "OK", [b"Logged in"]

            def select(self, mailbox: str, readonly: bool = True):
                self.folder = mailbox
                return "OK", [b"2"]

            def uid(self, cmd: str, *args):
                if cmd == "SEARCH":
                    return ("OK", [b"1 2"]) if self.folder == "INBOX" else ("OK", [b"3"])
                if cmd == "FETCH":
                    target, spec = args[0], args[1]
                    if spec == "(RFC822.SIZE)":
                        return "OK", []
                    if self.folder == "INBOX" and target == b"2":
                        return "OK", [(b"2 (BODY[] {50})", inbox_msg.as_bytes())]
                    if self.folder == "INBOX" and target == b"1":
                        raise TimeoutError("The read operation timed out")
                    if self.folder == '"[Gmail]/Spam"' and target == b"3":
                        return "OK", [(b"1 (BODY[] {50})", spam_msg.as_bytes())]
                return "NO", []

            def shutdown(self) -> None:
                self.shutdown_called = True

            def logout(self):
                self.logged_out = True
                return "BYE", []

        clients = [TimeoutSecondMsgClient(1), TimeoutSecondMsgClient(2)]
        with mock.patch("imaplib.IMAP4_SSL", side_effect=clients) as ssl_mock:
            events = reply_parser.fetch_recent_replies(
                gmail_user="me@sender.example",
                gmail_app_password="pass",
                folders=("INBOX", "[Gmail]/Spam"),
            )

        self.assertEqual(ssl_mock.call_count, 2)
        self.assertFalse(clients[0].logged_out)
        self.assertTrue(clients[0].shutdown_called)
        self.assertTrue(clients[1].logged_out)
        self.assertEqual(
            {e["from_email"] for e in events},
            {"one@client.example", "two@client.example"},
        )

    def test_fetch_recent_replies_select_and_search_timeout_no_all_and_no_close_injected(self) -> None:
        spam_msg = EmailMessage()
        spam_msg["From"] = "Spam Lead <spam@client.example>"
        spam_msg["Subject"] = "Re: Quick idea"
        spam_msg.set_content("Yes, send over.")

        class InjectedTimeoutClient:
            def __init__(self, fail_on: str) -> None:
                self.fail_on = fail_on
                self.folder = ""
                self.search_criteria: list[tuple] = []
                self.closed = False

            def select(self, mailbox: str, readonly: bool = True):
                self.folder = mailbox
                if mailbox == "INBOX" and self.fail_on == "select":
                    raise TimeoutError("select timed out")
                return "OK", [b"1"]

            def uid(self, cmd: str, *args):
                if cmd == "SEARCH":
                    self.search_criteria.append((self.folder, args))
                    if self.folder == "INBOX" and self.fail_on == "search_since":
                        raise TimeoutError("search SINCE timed out")
                    return "OK", [b"9"]
                if cmd == "FETCH":
                    if args[1] == "(RFC822.SIZE)":
                        return "OK", []
                    return "OK", [(b"1 (BODY[] {50})", spam_msg.as_bytes())]
                return "NO", []

            def logout(self):
                self.closed = True
                return "BYE", []

            def shutdown(self) -> None:
                self.closed = True

        for fail_mode in ("select", "search_since"):
            with self.subTest(fail_mode=fail_mode):
                client = InjectedTimeoutClient(fail_mode)
                events = reply_parser.fetch_recent_replies(
                    gmail_user="me@sender.example",
                    gmail_app_password="pass",
                    imap_client=client,
                    folders=("INBOX", "[Gmail]/Spam"),
                )
                self.assertFalse(client.closed)
                self.assertFalse(
                    any(fld == "INBOX" and "ALL" in args for fld, args in client.search_criteria)
                )
                self.assertEqual([e["from_email"] for e in events], ["spam@client.example"])

    def test_fetch_recent_replies_empty_inbox_plus_spam_timeout_and_total_outage(self) -> None:
        class EmptyInboxThenTimeoutClient:
            def __init__(self, fail_all: bool) -> None:
                self.fail_all = fail_all
                self.folder = ""
                self.logged_out = False
                self.shutdown_called = False

            def login(self, user: str, pw: str):
                return "OK", [b"ok"]

            def select(self, mailbox: str, readonly: bool = True):
                self.folder = mailbox
                if self.fail_all or mailbox == '"[Gmail]/Spam"':
                    raise TimeoutError("folder timed out")
                return "OK", [b"0"]

            def uid(self, cmd: str, *args):
                if cmd == "SEARCH":
                    return "OK", [b""]
                return "NO", []

            def shutdown(self) -> None:
                self.shutdown_called = True

            def logout(self):
                self.logged_out = True
                return "BYE", []

        # Empty INBOX (SEARCH OK b"") + timed-out [Gmail]/Spam returns [] cleanly
        c_partial = [EmptyInboxThenTimeoutClient(False)]
        with mock.patch("imaplib.IMAP4_SSL", side_effect=c_partial):
            events = reply_parser.fetch_recent_replies(
                gmail_user="me@sender.example",
                gmail_app_password="pass",
                folders=("INBOX", "[Gmail]/Spam"),
            )
        self.assertEqual(events, [])
        self.assertFalse(c_partial[0].logged_out)
        self.assertTrue(c_partial[0].shutdown_called)

        # Total outage across all folders raises TimeoutError
        c_total = [EmptyInboxThenTimeoutClient(True), EmptyInboxThenTimeoutClient(True)]
        with mock.patch("imaplib.IMAP4_SSL", side_effect=c_total):
            with self.assertRaises(TimeoutError):
                reply_parser.fetch_recent_replies(
                    gmail_user="me@sender.example",
                    gmail_app_password="pass",
                    folders=("INBOX", "[Gmail]/Spam"),
                )
        self.assertTrue(all(not c.logged_out and c.shutdown_called for c in c_total))

    def test_fetch_recent_replies_unknown_charset_and_parse_error_isolation(self) -> None:
        unknown_charset_raw = (
            b"From: Charset Lead <weird@client.example>\r\n"
            b"Subject: =?unknown-8bit?Q?Delivery_failed?=\r\n"
            b"MIME-Version: 1.0\r\n"
            b"Content-Type: text/plain; charset=unknown-8bit\r\n"
            b"\r\n"
            b"No thanks\r\n"
        )
        normal_msg = EmailMessage()
        normal_msg["From"] = "Normal Lead <normal@client.example>"
        normal_msg["Subject"] = "Re: Quick idea"
        normal_msg.set_content("Yes, send a sample.")

        spam_msg = EmailMessage()
        spam_msg["From"] = "Spam Lead <spam@client.example>"
        spam_msg["Subject"] = "Re: Quick idea"
        spam_msg.set_content("Stop")

        class CharsetAndParseFakeIMAP:
            def __init__(self, payloads: dict[tuple[str, bytes], bytes]) -> None:
                self.payloads = payloads
                self.folder = ""

            def select(self, mailbox: str, readonly: bool = True):
                self.folder = mailbox
                return "OK", [b"2"]

            def uid(self, cmd: str, *args):
                if cmd == "SEARCH":
                    ids = sorted(uid for fld, uid in self.payloads if fld == self.folder)
                    return "OK", [b" ".join(ids)]
                if cmd == "FETCH":
                    target, spec = args[0], args[1]
                    if spec == "(RFC822.SIZE)":
                        return "OK", []
                    raw = self.payloads[(self.folder, target)]
                    return "OK", [(b"1 (BODY[] {100})", raw)]
                return "NO", []

        # 1) Unknown MIME charset ('unknown-8bit') decodes safely without LookupError
        fake_charset = CharsetAndParseFakeIMAP(
            {
                ("INBOX", b"1"): unknown_charset_raw,
                ("INBOX", b"2"): normal_msg.as_bytes(),
            }
        )
        events = reply_parser.fetch_recent_replies(
            gmail_user="me@sender.example",
            gmail_app_password="pass",
            imap_client=fake_charset,
            folders=("INBOX",),
        )
        by_email = {e["from_email"]: e for e in events}
        self.assertEqual(by_email["weird@client.example"]["subject"], "Delivery failed")
        self.assertEqual(by_email["weird@client.example"]["kind"], "opt_out")
        self.assertEqual(by_email["normal@client.example"]["kind"], "reply")

        # 2) Per-message parse/classify exception logs [IMAP WARN] and continues subsequent messages/folders
        fake_parse_err = CharsetAndParseFakeIMAP(
            {
                ("INBOX", b"1"): normal_msg.as_bytes(),
                ("INBOX", b"2"): unknown_charset_raw,
                ('"[Gmail]/Spam"', b"3"): spam_msg.as_bytes(),
            }
        )
        orig_classify = reply_parser.classify_reply
        calls = {"n": 0}

        def flaky_classify(**kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ValueError("malformed MIME payload")
            return orig_classify(**kwargs)

        stderr_buf = io.StringIO()
        with mock.patch.object(reply_parser, "classify_reply", side_effect=flaky_classify):
            with redirect_stderr(stderr_buf):
                recovered = reply_parser.fetch_recent_replies(
                    gmail_user="me@sender.example",
                    gmail_app_password="pass",
                    imap_client=fake_parse_err,
                    folders=("INBOX", "[Gmail]/Spam"),
                )
        self.assertIn("[IMAP WARN]", stderr_buf.getvalue())
        self.assertEqual(
            {e["from_email"] for e in recovered},
            {"normal@client.example", "spam@client.example"},
        )

    def test_suppression_thread_safety_and_isolated_ledger_sync(self) -> None:
        from leadgen.ledger import Ledger

        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sup_path = tmp_path / "do_not_email.csv"
            ledger_path = tmp_path / "ledger.sqlite"

            # Record a 'seen' entry first; it must survive remove_suppressed
            lg = Ledger(ledger_path)
            lg.record_seen([{"email": "user1@example.com", "name": "Biz One"}], note="export")
            self.assertTrue(lg.seen({"email": "user1@example.com"}))

            errors: list[Exception] = []

            def worker(idx: int) -> None:
                try:
                    suppression.add_suppressed(
                        f"user{idx}@example.com",
                        reason="opt_out" if idx % 2 else "bounce",
                        source="test",
                        path=sup_path,
                        ledger_path=ledger_path,
                    )
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(errors, [])
            self.assertEqual(len(suppression.load_suppressed(sup_path)), 12)
            self.assertTrue(suppression.is_suppressed("user1@example.com", sup_path, ledger_path=ledger_path))
            self.assertTrue(lg.blocked({"email": "user1@example.com"}))

            self.assertTrue(suppression.remove_suppressed("user1@example.com", sup_path, ledger_path=ledger_path))
            self.assertFalse(suppression.is_suppressed("user1@example.com", sup_path, ledger_path=ledger_path))
            self.assertFalse(lg.blocked({"email": "user1@example.com"}))
            self.assertTrue(lg.seen({"email": "user1@example.com"}))


class TestSchedulerExtendedRegression(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = {
            **settings_store.DEFAULT_SETTINGS,
            "timezone": "Asia/Kolkata",
            "send_days": [0, 1, 2, 3, 4, 5],
            "send_start_hour": 10,
            "send_end_hour": 18,
            "daily_cap": 15,
            "live_sending_enabled": True,
        }

    def test_cross_file_idempotency_allow_unapproved_and_sent_log_check(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            q_path = tmp_path / "queue.json"
            sup_path = tmp_path / "do_not_email.csv"
            now = datetime(2026, 12, 16, 5, 0, tzinfo=timezone.utc)
            lead = {"email": "owner@biz.example", "business": "Biz", "short_name": "Biz", "industry": "shop"}

            orig_is_sup = suppression.is_suppressed
            with mock.patch.object(
                suppression, "is_suppressed", side_effect=lambda em, p=None, lp=None: orig_is_sup(em, sup_path)
            ):
                with self.assertRaises(ValueError):
                    scheduler.enqueue_initial_email(
                        lead, subject="Quick idea", body="Hi?", approved=False, settings=self.settings, path=q_path
                    )
                with self.assertRaises(ValueError):
                    scheduler.enqueue_initial_email(
                        lead, subject="", body="Hi?", approved=True, settings=self.settings, path=q_path
                    )
                with self.assertRaises(ValueError):
                    scheduler.enqueue_initial_email(
                        lead,
                        subject="Quick idea",
                        body="Hi?",
                        approved=True,
                        settings=self.settings,
                        path=q_path,
                        sent_emails={"owner@biz.example"},
                    )

                item = scheduler.enqueue_initial_email(
                    lead,
                    subject="Quick idea for Biz",
                    body="Hi Biz team,\n\nCan I send a sample?",
                    approved=False,
                    allow_unapproved=True,
                    settings=self.settings,
                    source_file="day1.xlsx",
                    path=q_path,
                    now_utc=now,
                )
                self.assertEqual(item["idempotency_key"], "owner@biz.example::initial")
                self.assertFalse(item["approved"])

                with self.assertRaises(ValueError):
                    scheduler.enqueue_initial_email(
                        lead,
                        subject="Quick idea for Biz",
                        body="Hi Biz team,\n\nCan I send a sample?",
                        approved=True,
                        settings=self.settings,
                        source_file="day2.xlsx",
                        path=q_path,
                        now_utc=now,
                    )

    def test_staggered_slots_window_check_and_naive_reschedule(self) -> None:
        tz = scheduler._resolve_tz("Asia/Kolkata")
        sunday_utc = datetime(2026, 12, 20, 11, 0, tzinfo=tz).astimezone(timezone.utc)
        s0 = scheduler.next_valid_send_time(sunday_utc, industry="shop", settings=self.settings, slot_offset_minutes=0)
        s1 = scheduler.next_valid_send_time(sunday_utc, industry="shop", settings=self.settings, slot_offset_minutes=5)
        self.assertEqual((s1 - s0).total_seconds(), 300)
        self.assertTrue(scheduler.is_in_send_window(s0, industry="shop", settings=self.settings))
        self.assertFalse(scheduler.is_in_send_window(sunday_utc, industry="shop", settings=self.settings))

        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            q_path = Path(tmp) / "queue.json"
            scheduler.save_queue(
                [{"id": "r1", "status": "overdue", "industry": "shop", "scheduled_at": "2026-12-16T05:00:00"}],
                q_path,
            )
            res = scheduler.reschedule_item(
                "r1", settings=self.settings, scheduled_at="2026-12-16T10:30:00", path=q_path
            )
            self.assertEqual(res["status"], "queued")
            self.assertEqual(res["scheduled_at"], "2026-12-16T05:00:00+00:00")

    def test_process_due_items_rate_limit_window_recheck_and_count_sent_today(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            q_path = tmp_path / "queue.json"
            sup_path = tmp_path / "do_not_email.csv"
            sent_log = tmp_path / "sent_log.csv"
            tz = scheduler._resolve_tz("Asia/Kolkata")

            open_utc = datetime(2026, 12, 16, 10, 30, tzinfo=tz).astimezone(timezone.utc)
            closed_utc = datetime(2026, 12, 16, 12, 30, tzinfo=tz).astimezone(timezone.utc)  # restaurant lunch rush

            with sent_log.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=mailer.SENT_LOG_FIELDS)
                w.writeheader()
                w.writerow(
                    {
                        "timestamp": (open_utc - timedelta(minutes=10)).isoformat(),
                        "email": "already@sent.example",
                        "status": "sent",
                    }
                )
                w.writerow(
                    {
                        "timestamp": (open_utc - timedelta(seconds=30)).isoformat(),
                        "email": "qmatch@sent.example",
                        "status": "sent",
                    }
                )

            scheduler.save_queue(
                [
                    {
                        "id": "qmatch",
                        "idempotency_key": "qmatch@sent.example::initial",
                        "stage": "initial",
                        "email": "qmatch@sent.example",
                        "status": "sent",
                        "sent_at": open_utc.isoformat(),
                    },
                    {
                        "id": "dup_log",
                        "idempotency_key": "already@sent.example::initial",
                        "stage": "initial",
                        "email": "already@sent.example",
                        "industry": "shop",
                        "subject": "Hi",
                        "body": "Body?",
                        "approved": True,
                        "status": "queued",
                        "scheduled_at": open_utc.isoformat(),
                    },
                    {
                        "id": "due1",
                        "idempotency_key": "one@shop.example::initial",
                        "stage": "initial",
                        "email": "one@shop.example",
                        "business": "One Shop",
                        "short_name": "One Shop",
                        "category": "shop",
                        "industry": "shop",
                        "city": "Vadodara",
                        "tier": "A",
                        "owner_name": "",
                        "source_file": "test.xlsx",
                        "subject": "Quick idea for One Shop",
                        "body": "Hi One Shop team,\n\nCan I send a sample?",
                        "approved": True,
                        "status": "queued",
                        "scheduled_at": open_utc.isoformat(),
                    },
                    {
                        "id": "due2",
                        "idempotency_key": "two@shop.example::initial",
                        "stage": "initial",
                        "email": "two@shop.example",
                        "business": "Two Shop",
                        "short_name": "Two Shop",
                        "category": "shop",
                        "industry": "shop",
                        "city": "Vadodara",
                        "tier": "A",
                        "owner_name": "",
                        "source_file": "test.xlsx",
                        "subject": "Quick idea for Two Shop",
                        "body": "Hi Two Shop team,\n\nCan I send a sample?",
                        "approved": True,
                        "status": "queued",
                        "scheduled_at": open_utc.isoformat(),
                    },
                ],
                q_path,
            )

            # Combined count without double-counting qmatch@sent.example
            items = scheduler.load_queue(q_path)
            self.assertEqual(
                scheduler.count_sent_today(items, self.settings, open_utc, sent_log_path=sent_log), 2
            )

            sent_calls: list[str] = []
            dispatched = scheduler.process_due_items(
                settings=self.settings,
                send_fn=lambda it: sent_calls.append(it["email"]) or "<m1>",
                suppression_path=sup_path,
                path=q_path,
                now_utc=open_utc,
                max_per_tick=1,
                sent_log_path=sent_log,
            )
            self.assertEqual(len(dispatched), 1)
            self.assertEqual(sent_calls, ["one@shop.example"])
            items_after = {it["id"]: it for it in scheduler.load_queue(q_path)}
            self.assertEqual(items_after["dup_log"]["status"], "cancelled")
            self.assertEqual(items_after["due2"]["status"], "queued")

            # Busy-window re-check reschedules instead of sending
            scheduler.save_queue(
                [
                    {
                        "id": "rest1",
                        "idempotency_key": "rest@food.example::initial",
                        "stage": "initial",
                        "email": "rest@food.example",
                        "industry": "restaurant",
                        "subject": "Quick idea",
                        "body": "Body?",
                        "approved": True,
                        "status": "queued",
                        "scheduled_at": (closed_utc - timedelta(minutes=5)).isoformat(),
                    }
                ],
                q_path,
            )
            dispatched_busy = scheduler.process_due_items(
                settings=self.settings,
                send_fn=lambda it: "<never>",
                suppression_path=sup_path,
                path=q_path,
                now_utc=closed_utc,
                sent_log_path=sent_log,
            )
            self.assertEqual(dispatched_busy, [])
            re_item = scheduler.load_queue(q_path)[0]
            self.assertEqual(re_item["status"], "queued")
            self.assertGreater(
                scheduler._parse_iso_utc(re_item["scheduled_at"]), closed_utc
            )

    def test_apply_reply_events_suppresses_dsn_bounces_and_sent_log_only(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sup_path = tmp_path / "do_not_email.csv"
            q_path = tmp_path / "queue.json"
            scheduler.save_queue(
                [
                    {
                        "id": "fu_bounce",
                        "stage": "followup",
                        "email": "queued-bounce@example.com",
                        "status": "queued",
                        "approved": False,
                    }
                ],
                q_path,
            )
            summary = scheduler.apply_reply_events(
                [
                    {
                        "from_email": "mailer-daemon@googlemail.com",
                        "target_emails": ["queued-bounce@example.com", "sentonly-bounce@example.com"],
                        "kind": "bounce",
                        "reason": "550 5.1.1",
                    },
                    {
                        "from_email": "sentonly-optout@example.com",
                        "target_emails": [],
                        "kind": "opt_out",
                        "reason": "no thanks",
                    },
                    {
                        "from_email": "stranger@unrelated.example",
                        "target_emails": [],
                        "kind": "opt_out",
                        "reason": "stop",
                    },
                ],
                suppression_path=sup_path,
                path=q_path,
                sent_emails={"sentonly-bounce@example.com", "sentonly-optout@example.com"},
            )
            self.assertEqual(summary["bounce"], 2)
            self.assertEqual(summary["opt_out"], 1)
            self.assertTrue(suppression.is_suppressed("queued-bounce@example.com", sup_path))
            self.assertTrue(suppression.is_suppressed("sentonly-bounce@example.com", sup_path))
            self.assertTrue(suppression.is_suppressed("sentonly-optout@example.com", sup_path))
            self.assertFalse(suppression.is_suppressed("stranger@unrelated.example", sup_path))
            self.assertEqual(scheduler.load_queue(q_path)[0]["status"], "bounced")


class TestServerAndDailyLeadsRegression(unittest.TestCase):
    def _post_json(self, port: int, path: str, payload: dict) -> tuple[int, dict]:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def _get_json(self, port: int, path: str) -> tuple[int, dict]:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_api_send_guards_logging_and_queue_count(self) -> None:
        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sent_log = tmp_path / "sent_log.csv"
            q_path = tmp_path / "queue.json"
            sup_path = tmp_path / "do_not_email.csv"

            with sent_log.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=mailer.SENT_LOG_FIELDS)
                w.writeheader()
                w.writerow(
                    {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "email": "prior@sent.example",
                        "status": "sent",
                    }
                )
            scheduler.save_queue([], q_path)

            cfg = {
                **settings_store.DEFAULT_SETTINGS,
                "live_sending_enabled": True,
                "daily_cap": 2,
                "timezone": "Asia/Kolkata",
                "send_days": [0, 1, 2, 3, 4, 5, 6],
                "send_start_hour": 0,
                "send_end_hour": 24,
                "industry_busy_hours": {},
            }
            env = {"GMAIL_USER": "me@example.com", "GMAIL_APP_PASSWORD": "secret"}

            def fake_send(**kw) -> str:
                if kw["to_email"] == "fail@smtp.example":
                    raise smtplib.SMTPException("simulated SMTP failure")
                return "<msg-ok>"

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.LeadgenHandler)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                orig_load_sent = mailer.load_sent_emails
                orig_append_sent = mailer.append_sent_log
                orig_load_q = scheduler.load_queue
                orig_is_sup = suppression.is_suppressed

                with mock.patch.object(
                    server.quota_tracker, "can_send", return_value=(True, "", {})
                ), mock.patch.object(
                    mailer, "load_env", return_value=env
                ), mock.patch.object(
                    settings_store, "load_settings", return_value=cfg
                ), mock.patch.object(
                    mailer, "SENT_LOG_PATH", sent_log
                ), mock.patch.object(
                    mailer, "load_sent_emails", side_effect=lambda p=None: orig_load_sent(sent_log)
                ), mock.patch.object(
                    mailer, "append_sent_log", side_effect=lambda e, p=None: orig_append_sent(e, sent_log)
                ), mock.patch.object(
                    scheduler, "load_queue", side_effect=lambda p=None: orig_load_q(q_path)
                ), mock.patch.object(
                    suppression, "is_suppressed", side_effect=lambda em, p=None, lp=None: orig_is_sup(em, sup_path)
                ), mock.patch.object(
                    mailer, "send_via_gmail", side_effect=fake_send
                ):
                    st_q, data_q = self._get_json(port, "/api/queue")
                    self.assertEqual(st_q, 200)
                    self.assertEqual(data_q["sent_today"], 1)

                    good_body = "Hi Biz team,\n\nI noticed Biz doesn't have a website listed online yet.\n\nCan I make a sample for Biz and send it over?"
                    payload = {
                        "delay": 0,
                        "source_file": "test.xlsx",
                        "leads": [
                            {"email": "blank@x.example", "business": "Blank", "subject": "Hi", "body": "", "approved": True},
                            {"email": "badcopy@x.example", "business": "Bad", "subject": "Too short", "body": "No question here.", "approved": True},
                            {"email": "ok@shop.example", "business": "Biz", "short_name": "Biz", "category": "shop", "subject": "Quick idea for Biz", "body": good_body, "approved": True},
                            {"email": "ok@shop.example", "business": "Biz", "short_name": "Biz", "category": "shop", "subject": "Quick idea for Biz", "body": good_body, "approved": True},
                            {"email": "fail@smtp.example", "business": "Biz", "short_name": "Biz", "category": "shop", "subject": "Quick idea for Biz", "body": good_body, "approved": True},
                        ],
                    }
                    # Force daily_cap hit on the last one by raising cap? With cap=2 and prior=1, ok@shop hits cap=2, fail@smtp hits daily cap!
                    st, res = self._post_json(port, "/api/send", payload)
                    self.assertEqual(st, 200)
                    results = res["results"]
                    self.assertEqual(results[0]["error"], "Empty subject or body")
                    self.assertEqual(results[1]["status"], "failed")
                    self.assertEqual(results[2]["status"], "sent")
                    self.assertIn("Duplicate recipient", results[3]["error"])
                    self.assertIn("Daily cap reached", results[4]["error"])

                    # Raise cap and verify SMTP failure logging + send window enforcement
                    cfg["daily_cap"] = 10
                    st2, res2 = self._post_json(
                        port,
                        "/api/send",
                        {
                            "delay": 0,
                            "leads": [
                                {"email": "fail@smtp.example", "business": "Biz", "short_name": "Biz", "category": "shop", "subject": "Quick idea for Biz", "body": good_body, "approved": True}
                            ],
                        },
                    )
                    self.assertEqual(st2, 200)
                    self.assertEqual(res2["results"][0]["status"], "failed")
                    with sent_log.open("r", encoding="utf-8", newline="") as f:
                        log_rows = list(csv.DictReader(f))
                    self.assertEqual(log_rows[-1]["status"], "failed")
                    self.assertIn("SMTPException", log_rows[-1]["error"])

                    cfg["send_days"] = []
                    st3, res3 = self._post_json(
                        port,
                        "/api/send",
                        {
                            "delay": 0,
                            "leads": [
                                {"email": "closed@shop.example", "business": "Biz", "short_name": "Biz", "category": "shop", "subject": "Quick idea for Biz", "body": good_body, "approved": True}
                            ],
                        },
                    )
                    self.assertEqual(st3, 200)
                    self.assertIn("Outside configured send window", res3["results"][0]["error"])
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_daily_leads_queue_generated_leads_unapproved_only(self) -> None:
        import openpyxl

        from backend.storage import lead_store
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            xlsx_path = tmp_path / "daily.xlsx"
            crm_path = tmp_path / "daily_crm.csv"
            q_path = tmp_path / "queue.json"
            sup_path = tmp_path / "do_not_email.csv"

            wb = openpyxl.Workbook()
            ws = wb.active
            ws.append(["Business", "City", "Phone", "Category", "Tier", "Website", "Why a lead"])
            ws.append(["Aroma Bistro", "Vadodara", "111111", "restaurant", "A", "", "NO WEBSITE"])
            ws.append(["Provisional Store", "Vadodara", "222222", "shop", "A", "https://p.example", "Slow"])
            wb.save(xlsx_path)

            with crm_path.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(
                    f, fieldnames=["Business", "City", "Phone", "Email", "email_status", "Confidence", "Needs render"]
                )
                w.writeheader()
                w.writerow(
                    {
                        "Business": "Aroma Bistro",
                        "City": "Vadodara",
                        "Phone": "111111",
                        "Email": "owner@aroma.example",
                        "email_status": "deliverable",
                        "Confidence": "high",
                        "Needs render": "no",
                    }
                )
                w.writerow(
                    {
                        "Business": "Provisional Store",
                        "City": "Vadodara",
                        "Phone": "222222",
                        "Email": "owner@prov.example",
                        "email_status": "deliverable",
                        "Confidence": "provisional",
                        "Needs render": "yes",
                    }
                )

            cfg = {**settings_store.DEFAULT_SETTINGS, "live_sending_enabled": False}
            orig_is_sup = suppression.is_suppressed
            with mock.patch.object(
                suppression, "is_suppressed", side_effect=lambda em, p=None, lp=None: orig_is_sup(em, sup_path)
            ), mock.patch.object(
                mailer, "load_exclude_brands", return_value=[]
            ):
                summary = daily_leads.queue_generated_leads(
                    xlsx_path, queue_path=q_path, settings=cfg, sent_emails=set()
                )
            self.assertEqual(summary["queued"], 1)
            self.assertEqual(summary["skipped"], 1)
            q_items = scheduler.load_queue(q_path)
            self.assertEqual(len(q_items), 1)
            self.assertFalse(q_items[0]["approved"])
            self.assertEqual(q_items[0]["email"], "owner@aroma.example")


class TestLeadgenPackageSection13Regression(unittest.TestCase):
    def test_reg_domain_and_belongs_to_business_country_tlds(self) -> None:
        from leadgen import email_rules

        self.assertEqual(email_rules.reg_domain("www.swisspack.co.in"), "swisspack.co.in")
        self.assertFalse(
            email_rules.belongs_to_business("other@agency.co.in", "https://swisspack.co.in")
        )
        self.assertTrue(
            email_rules.belongs_to_business("info@swisspack.co.in", "https://swisspack.co.in")
        )

    def test_consumer_verdict_is_mx_only_unverified(self) -> None:
        from leadgen import deliverability

        with mock.patch.object(deliverability, "mx_hosts", return_value=["gmail-smtp-in.l.google.com"]):
            verdict = deliverability.verify_email("owner@gmail.com", do_smtp=False)
            self.assertEqual(verdict.status, "deliverable")
            self.assertEqual(verdict.source, "mx-only")
            self.assertTrue(verdict.unverified)


if __name__ == "__main__":
    unittest.main()
