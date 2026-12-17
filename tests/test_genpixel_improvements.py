"""Tests for GenPixel leadgen improvements (India utils, enricher, WhatsApp, scoring, SQLite)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contact_enricher
import india_utils
import lead_store
import scoring_v2
import whatsapp_composer


class TestIndiaUtils(unittest.TestCase):
    def test_normalize_indian_mobile_and_landline(self) -> None:
        m1 = india_utils.normalize_indian_phone("+91 98765 43210")
        self.assertEqual(m1["e164"], "+919876543210")
        self.assertEqual(m1["phone_type"], "mobile")
        self.assertEqual(m1["wa_digits"], "919876543210")

        m2 = india_utils.normalize_indian_phone("09876543210")
        self.assertEqual(m2["e164"], "+919876543210")
        self.assertEqual(m2["phone_type"], "mobile")

        ll = india_utils.normalize_indian_phone("0265-2345678")
        self.assertEqual(ll["phone_type"], "landline")
        self.assertEqual(ll["wa_digits"], "")

        bad = india_utils.normalize_indian_phone("0000000000")
        self.assertEqual(bad["phone_type"], "invalid")

    def test_indian_freemail_and_domain_matching(self) -> None:
        ok_yahoo, _ = india_utils.belongs_to_business_india("clinic@yahoo.co.in", "https://crossroadshospital.in")
        self.assertTrue(ok_yahoo)

        ok_rediff, _ = india_utils.belongs_to_business_india("dr@rediffmail.com", "https://exampleclinic.co.in")
        self.assertTrue(ok_rediff)

        ok_co_in, _ = india_utils.belongs_to_business_india("info@acme.co.in", "https://www.acme.co.in/contact")
        self.assertTrue(ok_co_in)

        bad_gov, _ = india_utils.belongs_to_business_india("contact@vadodara.gov.in", "https://vadodara.gov.in")
        self.assertFalse(bad_gov)

        bad_org, _ = india_utils.belongs_to_business_india("sales@otheragency.com", "https://myclinic.in")
        self.assertFalse(bad_org)


class TestContactEnricher(unittest.TestCase):
    def test_decode_cfemail(self) -> None:
        # XOR key 0x2a: 'a@b.com' -> 2a 4b 6a 48 04 49 45 47
        encoded = "2a4b6a4804494547"
        self.assertEqual(contact_enricher.decode_cfemail(encoded), "a@b.com")

    def test_extract_emails_jsonld_footer_and_obfuscated(self) -> None:
        html_doc = """
        <html>
          <head>
            <script type="application/ld+json">
              {"@type": "Dentist", "email": "appointments@smiledental.in", "telephone": "+91 98250 11223"}
            </script>
          </head>
          <body>
            <img src="logo@2x.png" />
            <p>Do not email noreply@smiledental.in or sentry@sentry.io</p>
            <p>Reach us at hello [at] smiledental [dot] in</p>
            <footer>
              <a href="mailto:info@smiledental.in">Email Us</a>
              <a href="https://wa.me/919825011223">WhatsApp</a>
            </footer>
          </body>
        </html>
        """
        emails = contact_enricher.extract_emails_from_html(html_doc, "https://smiledental.in")
        self.assertEqual(emails[0], "info@smiledental.in")
        self.assertIn("hello@smiledental.in", emails)
        self.assertIn("appointments@smiledental.in", emails)
        self.assertNotIn("noreply@smiledental.in", emails)

        wa = contact_enricher.extract_whatsapp_links(html_doc)
        self.assertEqual(wa, ["919825011223"])

    def test_discover_contact_urls(self) -> None:
        home = '<a href="/contact-us">Contact</a><a href="https://facebook.com/x">FB</a>'
        urls = contact_enricher.discover_contact_urls("https://acme.in", home, max_pages=4)
        self.assertTrue(urls[0].startswith("https://acme.in/contact-us"))
        self.assertTrue(all("facebook.com" not in u for u in urls))


class TestWhatsAppAndScoring(unittest.TestCase):
    def test_whatsapp_composer(self) -> None:
        wa = whatsapp_composer.resolve_whatsapp_contact("+91 9876543210")
        self.assertEqual(wa["whatsapp_status"], "likely_mobile")
        msg = whatsapp_composer.build_whatsapp_message(
            {"business": "Apex Dental", "category": "dentist", "city": "Vadodara", "website": ""}
        )
        url = whatsapp_composer.build_whatsapp_url(wa["whatsapp_number"], msg)
        self.assertTrue(url.startswith("https://wa.me/919876543210?text="))

        ll = whatsapp_composer.resolve_whatsapp_contact("0265-2345678")
        self.assertEqual(ll["whatsapp_status"], "unavailable")

    def test_scoring_v2_does_not_reward_email_alone(self) -> None:
        no_email_clinic = scoring_v2.score_lead_v2(
            {"name": "Care Dental Clinic", "category": "dentist", "website": "http://caredental.in", "phone": "+919876543210", "city": "Vadodara"}
        )
        with_email_clinic = scoring_v2.score_lead_v2(
            {"name": "Care Dental Clinic", "category": "dentist", "website": "http://caredental.in", "phone": "+919876543210", "city": "Vadodara", "email": "info@caredental.in"}
        )
        self.assertEqual(no_email_clinic["quality_score"], with_email_clinic["quality_score"])
        self.assertGreaterEqual(no_email_clinic["quality_score"], 55)

        prio = scoring_v2.compute_outreach_priority(
            quality_score=no_email_clinic["quality_score"],
            contact_status="EMAIL_NOT_FOUND",
            whatsapp_status="likely_mobile",
            phone_e164="+919876543210",
        )
        self.assertEqual(prio, "WHATSAPP_OUTREACH")


class TestLeadStore(unittest.TestCase):
    def test_sqlite_upsert_enrich_filter_and_analytics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "test.db"
            rows = [
                {
                    "Business": "Vadodara Smile Clinic",
                    "Category": "dentist",
                    "City": "Vadodara",
                    "Website": "http://vadodarasmile.in",
                    "Phone": "+91 98250 99887",
                    "Email": "",
                    "Source": "overture",
                },
                {
                    "Business": "Surat Bistro",
                    "Category": "restaurant",
                    "City": "Surat",
                    "Website": "",
                    "Phone": "0261-2233445",
                    "Email": "owner@suratbistro.in",
                    "email_status": "deliverable",
                    "Source": "overture",
                },
            ]
            res = lead_store.upsert_leads_from_rows(rows, source_file="test.xlsx", db_path=db)
            self.assertEqual(res["inserted"], 2)

            wa_only = lead_store.list_leads(contact_filter="has_whatsapp", db_path=db)
            self.assertEqual(len(wa_only["leads"]), 1)
            self.assertEqual(wa_only["leads"][0]["name"], "Vadodara Smile Clinic")

            lid = wa_only["leads"][0]["id"]
            lead_store.apply_enrichment_result(
                lid,
                {
                    "emails": [
                        {
                            "email": "info@vadodarasmile.in",
                            "source_url": "http://vadodarasmile.in/contact",
                            "discovered_at": "2026-12-17T10:00:00+00:00",
                            "verification_status": "verified",
                            "verification_reason": "mx ok",
                            "is_primary": True,
                        }
                    ],
                    "primary_email": "info@vadodarasmile.in",
                    "primary_email_status": "verified",
                    "whatsapp_links": [],
                    "tel_phones": [],
                    "audit_signals": {"reachable": True, "https": False, "mobile_viewport": False},
                    "pages_checked": 2,
                    "contact_status": "EMAIL_VERIFIED",
                },
                db_path=db,
            )
            lead_store.update_outreach_status(lid, "interested", channel="email", db_path=db)
            analytics = lead_store.get_analytics(db_path=db)
            self.assertEqual(analytics["funnel"]["total"], 2)
            self.assertEqual(analytics["funnel"]["with_email"], 2)
            self.assertEqual(analytics["funnel"]["interested"], 1)

    def test_unified_sqlite_migration_and_crud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            db = data_dir / "leadgen.db"
            (data_dir / "sent_log.csv").write_text(
                "timestamp,email,business,category,city,tier,subject,status,source_file,error\n"
                "2026-12-17T10:00:00+00:00,a@test.in,Test Biz,clinic,Vadodara,A,Hi,sent,x.xlsx,\n",
                encoding="utf-8",
            )
            (data_dir / "outreach_queue.json").write_text(
                '[{"id":"q1","status":"queued","scheduled_for_utc":"2026-12-17T11:00:00Z","approved":false}]',
                encoding="utf-8",
            )
            (data_dir / "do_not_email.csv").write_text(
                "email,reason,source,added_at\nstop@test.in,opt_out,reply,2026-12-17T10:00:00Z\n",
                encoding="utf-8",
            )
            (data_dir / "rotation_state.json").write_text(
                '{"slots":{"clinic":{"source_idx":1,"city_idx":0,"vertical_idx":0}},"history":[]}',
                encoding="utf-8",
            )

            migrated = lead_store.migrate_legacy_files(data_dir=data_dir, db_path=db)
            self.assertEqual(migrated["sent_log"], 1)
            self.assertEqual(migrated["outreach_queue"], 1)
            self.assertEqual(migrated["suppression_list"], 1)
            self.assertEqual(migrated["rotation_state"], 1)

            # Idempotent second run
            migrated2 = lead_store.migrate_legacy_files(data_dir=data_dir, db_path=db)
            self.assertEqual(sum(migrated2.values()), 0)

            self.assertIn("a@test.in", lead_store.get_sent_emails_set(db_path=db))
            self.assertEqual(lead_store.delete_sent_log(email="a@test.in", db_path=db), 1)
            self.assertEqual(len(lead_store.list_sent_log(db_path=db)), 0)
            self.assertEqual(len(lead_store.load_queue_db(db_path=db)), 1)
            self.assertIn("stop@test.in", lead_store.load_suppressed_db(db_path=db))
            self.assertEqual(lead_store.load_rotation_state_db(db_path=db)["slots"]["clinic"]["source_idx"], 1)


if __name__ == "__main__":
    unittest.main()
