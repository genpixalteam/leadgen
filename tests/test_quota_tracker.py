"""Tests for Gmail & Google Workspace rolling 24-hour quota tracker."""

from __future__ import annotations

import smtplib
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.outreach import quota_tracker
from backend.storage import lead_store


class TestGmailQuotaTracker(unittest.TestCase):
    def test_account_type_detection(self) -> None:
        g = quota_tracker.detect_account_defaults("user@gmail.com", "smtp.gmail.com")
        self.assertEqual(g["account_type"], "gmail_free")
        self.assertEqual(g["daily_message_limit"], 500)

        ws = quota_tracker.detect_account_defaults("sales@genpixel.in", "smtp.gmail.com")
        self.assertEqual(ws["account_type"], "workspace")
        self.assertEqual(ws["daily_message_limit"], 2000)
        self.assertEqual(ws["daily_recipient_limit"], 3000)

        rel = quota_tracker.detect_account_defaults("bot@genpixel.in", "smtp-relay.gmail.com")
        self.assertEqual(rel["account_type"], "smtp_relay")
        self.assertEqual(rel["daily_message_limit"], 10000)

    def test_rolling_24h_window_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "q.db"
            now = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
            old_ts = now - timedelta(hours=24, minutes=5)
            recent_ts = now - timedelta(hours=23, minutes=50)

            quota_tracker.record_send_result(
                sender_email="test@gmail.com",
                message_id="<old@gmail.com>",
                recipient_count=1,
                accepted=True,
                now_utc=old_ts,
                db_path=db,
            )
            quota_tracker.record_send_result(
                sender_email="test@gmail.com",
                message_id="<recent@gmail.com>",
                recipient_count=5,
                accepted=True,
                now_utc=recent_ts,
                db_path=db,
            )
            # Duplicate message_id must not double-count
            quota_tracker.record_send_result(
                sender_email="test@gmail.com",
                message_id="<recent@gmail.com>",
                recipient_count=5,
                accepted=True,
                now_utc=recent_ts,
                db_path=db,
            )

            st = quota_tracker.get_account_quota_status("test@gmail.com", now_utc=now, db_path=db)
            self.assertEqual(st["messages_sent_24h"], 1)
            self.assertEqual(st["recipients_sent_24h"], 5)
            self.assertEqual(st["total_sent"], 5)
            self.assertEqual(st["remaining"], 495)
            self.assertEqual(st["status"], "NORMAL")

    def test_threshold_warnings_70_90_100(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "q.db"
            now = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
            lead_store.upsert_sending_account(
                "small@gmail.com",
                account_type="gmail_free",
                daily_message_limit=10,
                daily_recipient_limit=10,
                db_path=db,
            )
            for i in range(7):
                quota_tracker.record_send_result(
                    sender_email="small@gmail.com",
                    message_id=f"<m{i}@gmail.com>",
                    accepted=True,
                    now_utc=now - timedelta(minutes=10),
                    db_path=db,
                )
            st70 = quota_tracker.get_account_quota_status("small@gmail.com", now_utc=now, db_path=db)
            self.assertEqual(st70["status"], "APPROACHING")

            for i in range(7, 9):
                quota_tracker.record_send_result(
                    sender_email="small@gmail.com",
                    message_id=f"<m{i}@gmail.com>",
                    accepted=True,
                    now_utc=now - timedelta(minutes=5),
                    db_path=db,
                )
            st90 = quota_tracker.get_account_quota_status("small@gmail.com", now_utc=now, db_path=db)
            self.assertEqual(st90["status"], "CRITICAL")

            quota_tracker.record_send_result(
                sender_email="small@gmail.com",
                message_id="<m9@gmail.com>",
                accepted=True,
                now_utc=now - timedelta(minutes=1),
                db_path=db,
            )
            ok, reason, st100 = quota_tracker.can_send("small@gmail.com", 1, now_utc=now, db_path=db)
            self.assertFalse(ok)
            self.assertEqual(st100["status"], "EXHAUSTED")
            self.assertIn("Eligible again", reason)

    def test_smtp_550_quota_error_locks_only_that_account(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "q.db"
            now = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
            exc = smtplib.SMTPDataError(550, b"5.4.5 Daily user sending limit exceeded")

            st_a = quota_tracker.record_send_result(
                sender_email="acc_a@gmail.com",
                message_id="<fail1@gmail.com>",
                accepted=False,
                exc=exc,
                now_utc=now,
                db_path=db,
            )
            self.assertEqual(st_a["total_sent"], 0)
            self.assertEqual(st_a["status"], "EXHAUSTED")
            self.assertTrue(st_a["is_restricted"])

            ok_a, _, _ = quota_tracker.can_send("acc_a@gmail.com", 1, now_utc=now, db_path=db)
            self.assertFalse(ok_a)

            ok_b, _, st_b = quota_tracker.can_send("acc_b@gmail.com", 1, now_utc=now, db_path=db)
            self.assertTrue(ok_b)
            self.assertEqual(st_b["status"], "NORMAL")


if __name__ == "__main__":
    unittest.main()
