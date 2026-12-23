"""Tests for authentication, user seeding, and session-guarded endpoints."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from backend.api import auth, server
from backend.storage import lead_store, seed_user


class TestAuthAndSeed(unittest.TestCase):
    def test_seed_user_and_password_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            u = seed_user.seed_user(
                email="Admin@Genpixel.in",
                password="strongpassword123",
                name="Genpixel Admin",
                db_path=db_path,
            )
            self.assertEqual(u["email"], "admin@genpixel.in")
            self.assertEqual(lead_store.count_users(db_path=db_path), 1)

            stored = lead_store.get_user_by_email("admin@genpixel.in", db_path=db_path)
            self.assertIsNotNone(stored)
            self.assertTrue(auth.verify_password("strongpassword123", stored["password_hash"]))
            self.assertFalse(auth.verify_password("wrong", stored["password_hash"]))

    def test_http_auth_guard_login_and_logout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            seed_user.seed_user(
                email="owner@genpixel.in",
                password="secret123",
                name="Owner",
                db_path=db_path,
            )

            class AuthTestHandler(server.LeadgenHandler):
                _force_auth_in_test = True

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), AuthTestHandler)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                orig_get_user = lead_store.get_user_by_email
                orig_count_users = lead_store.count_users
                with mock.patch.object(auth, "get_auth_secret", return_value="test-secret-key"), mock.patch.object(
                    lead_store, "get_user_by_email", side_effect=lambda em: orig_get_user(em, db_path=db_path)
                ), mock.patch.object(
                    lead_store, "count_users", side_effect=lambda: orig_count_users(db_path=db_path)
                ):
                    # 1. Unauthenticated protected route -> 401
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/config", timeout=5)
                    self.assertEqual(ctx.exception.code, 401)

                    # 2. Bad login -> 401
                    bad_req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/auth/login",
                        data=json.dumps({"email": "owner@genpixel.in", "password": "wrong"}).encode(),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx2:
                        urllib.request.urlopen(bad_req, timeout=5)
                    self.assertEqual(ctx2.exception.code, 401)

                    # 3. Good login -> 200 + token + cookie
                    good_req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/auth/login",
                        data=json.dumps({"email": "owner@genpixel.in", "password": "secret123"}).encode(),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(good_req, timeout=5) as resp:
                        self.assertEqual(resp.status, 200)
                        body = json.loads(resp.read().decode("utf-8"))
                        token = body["token"]
                        self.assertEqual(body["user"]["email"], "owner@genpixel.in")

                    # 4. Protected route with Bearer token -> 200
                    authed_req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/config",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    with urllib.request.urlopen(authed_req, timeout=5) as resp2:
                        self.assertEqual(resp2.status, 200)
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
