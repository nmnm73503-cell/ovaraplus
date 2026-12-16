import http.client
import hashlib
import hmac
import json
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import app


class EntryAuthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = mock.patch.object(app, "DATABASE", Path(self.temp.name) / "entry.sqlite")
        self.database.start()
        self.sessions = mock.patch.object(app, "SESSIONS", {})
        self.sessions.start()
        with closing(app.connect_db()) as db, db:
            db.executescript("""
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, username TEXT UNIQUE,
                    password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'subscriber', created_at TEXT NOT NULL
                );
                CREATE TABLE auth_sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER, expires_at REAL);
                CREATE TABLE pending_registrations (
                    email TEXT PRIMARY KEY, password_hash TEXT NOT NULL, code_hash TEXT NOT NULL,
                    expires_at REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE registration_requests (id INTEGER PRIMARY KEY, email_hash TEXT, requested_at REAL);
                CREATE TABLE login_attempts (id INTEGER PRIMARY KEY, identity_hash TEXT, attempted_at REAL);
                CREATE TABLE referral_codes (user_id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE);
                CREATE TABLE pending_referrals (email TEXT PRIMARY KEY, referrer_id INTEGER NOT NULL);
                CREATE TABLE referrals (referred_id INTEGER PRIMARY KEY, referrer_id INTEGER NOT NULL,
                                        rewarded_order_id TEXT, rewarded_at TEXT);
                CREATE TABLE subscriptions (
                    id INTEGER PRIMARY KEY, user_id INTEGER, plan_key TEXT, started_at TEXT, expires_at TEXT,
                    status TEXT, pairing_code TEXT, seats INTEGER
                );
                CREATE TABLE payment_orders (
                    id TEXT PRIMARY KEY, user_id INTEGER, plan_key TEXT, amount REAL, currency TEXT, status TEXT,
                    provider TEXT NOT NULL DEFAULT 'nowpayments', provider_transaction_id TEXT, paid_at TEXT
                );
                CREATE TABLE nowpayments_events (
                    payment_id TEXT, status TEXT, order_id TEXT, received_at TEXT,
                    PRIMARY KEY (payment_id, status)
                );
            """)
        self.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()
        self.sessions.stop()
        self.database.stop()
        self.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        with closing(http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)) as client:
            client.request(method, path, json.dumps(body) if body is not None else None, headers or {})
            response = client.getresponse()
            return response.status, dict(response.getheaders()), response.read()

    def test_registration_verification_is_single_use_and_limited(self):
        with mock.patch.object(app, "reset_email_configured", return_value=True), \
                mock.patch.object(app, "send_verification_code") as send:
            status, _, _ = self.request("POST", "/api/auth/register", {
                "email": "User@example.test", "password": "a secure password",
            })
        self.assertEqual(status, 200)
        email, code = send.call_args.args
        self.assertEqual(email, "user@example.test")
        self.assertRegex(code, r"^[0-9]{6}$")
        with closing(app.connect_db()) as db:
            pending = db.execute("SELECT * FROM pending_registrations").fetchone()
            self.assertNotEqual(pending["code_hash"], code)
            self.assertNotEqual(pending["password_hash"], "a secure password")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0], 0)
        wrong = "000000" if code != "000000" else "000001"
        for _ in range(5):
            status, _, _ = self.request("POST", "/api/auth/register/verify", {"email": email, "code": wrong})
            self.assertEqual(status, 400)
        status, _, _ = self.request("POST", "/api/auth/register/verify", {"email": email, "code": code})
        self.assertEqual(status, 400)
        with mock.patch.object(app, "send_verification_code") as send:
            app.begin_registration(email, "another secure password")
        code = send.call_args.args[1]
        status, headers, payload = self.request("POST", "/api/auth/register/verify", {"email": email, "code": code})
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertEqual(json.loads(payload)["user"]["role"], "subscriber")
        status, _, _ = self.request("POST", "/api/auth/register/verify", {"email": email, "code": code})
        self.assertEqual(status, 400)

    def test_verification_expiry_and_email_failure(self):
        with mock.patch.object(app, "send_verification_code") as send, mock.patch("app.time.time", return_value=1000):
            app.begin_registration("user@example.test", "a secure password")
        code = send.call_args.args[1]
        with mock.patch("app.time.time", return_value=1601):
            with self.assertRaisesRegex(ValueError, "expired"):
                app.finish_registration("user@example.test", code)
        with mock.patch.object(app, "send_verification_code", side_effect=OSError("test")):
            with self.assertRaisesRegex(RuntimeError, "Could not send"):
                app.begin_registration("other@example.test", "a secure password")
        with closing(app.connect_db()) as db:
            self.assertIsNone(db.execute(
                "SELECT 1 FROM pending_registrations WHERE email = ?", ("other@example.test",)
            ).fetchone())

    def test_registration_resend_limit(self):
        with mock.patch.object(app, "send_verification_code") as send:
            for _ in range(3):
                app.begin_registration("user@example.test", "a secure password")
            with self.assertRaisesRegex(ValueError, "Too many"):
                app.begin_registration("user@example.test", "a secure password")
        self.assertEqual(send.call_count, 3)

    def test_referral_is_linked_only_after_email_verification(self):
        with closing(app.connect_db()) as db, db:
            db.execute("INSERT INTO users (id, email, password_hash, role, created_at) "
                       "VALUES (10, 'referrer@example.test', ?, 'subscriber', ?)",
                       (app.password_hash("correct password"), app.now_iso()))
            code = app.referral_code_for_user(db, 10)
            self.assertEqual(app.referral_code_for_user(db, 10), code)
        with mock.patch.object(app, "reset_email_configured", return_value=True), \
                mock.patch.object(app, "send_verification_code") as send:
            status, _, _ = self.request("POST", "/api/auth/register", {
                "email": "new@example.test", "password": "a secure password", "referral_code": code,
            })
            self.assertEqual(status, 200)
            verification = send.call_args.args[1]
        with closing(app.connect_db()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM referrals").fetchone()[0], 0)
        status, _, _ = self.request("POST", "/api/auth/register/verify",
                                     {"email": "new@example.test", "code": verification})
        self.assertEqual(status, 200)
        with closing(app.connect_db()) as db:
            self.assertEqual(db.execute("SELECT referrer_id FROM referrals").fetchone()[0], 10)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pending_referrals").fetchone()[0], 0)
        with self.assertRaisesRegex(ValueError, "Referral code"):
            app.begin_registration("other@example.test", "a secure password", "invalid_code____")

    def test_registered_referral_and_signed_payment_activate_once(self):
        with closing(app.connect_db()) as db, db:
            db.execute("INSERT INTO users (id,email,password_hash,role,created_at) VALUES "
                       "(10,'referrer@example.test',?,'subscriber',?)",
                       (app.password_hash("correct password"), app.now_iso()))
            referral_code = app.referral_code_for_user(db, 10)
        with mock.patch.object(app, "send_verification_code") as send:
            app.begin_registration("paid@example.test", "a secure password", referral_code)
        user = app.finish_registration("paid@example.test", send.call_args.args[1])
        with closing(app.connect_db()) as db, db:
            db.execute("INSERT INTO payment_orders (id,user_id,plan_key,amount,currency,status) "
                       "VALUES ('order-ref',?,'weekly',2.0,'USD','pending')", (user["id"],))
        event = {"payment_id": 77, "payment_status": "finished", "price_amount": 2.0,
                 "price_currency": "usd", "order_id": "order-ref"}
        body = json.dumps(event)
        secret = "local-webhook-test"
        canonical = json.dumps(event, sort_keys=True, separators=(",", ":"))
        signature = hmac.new(secret.encode(), canonical.encode(), hashlib.sha512).hexdigest()
        with mock.patch.object(app, "NOWPAYMENTS_IPN_SECRET", secret):
            status, _, _ = self.request("POST", "/api/webhooks/nowpayments", event,
                                        {"x-nowpayments-sig": "invalid"})
            self.assertEqual(status, 401)
            for expected in ("processed", "duplicate"):
                status, _, payload = self.request("POST", "/api/webhooks/nowpayments", event,
                                                  {"x-nowpayments-sig": signature})
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(payload)["outcome"], expected)
        with closing(app.connect_db()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT status FROM payment_orders").fetchone()[0], "completed")
            self.assertEqual(db.execute("SELECT rewarded_order_id FROM referrals").fetchone()[0], "order-ref")

    def test_signin_uses_server_role_and_admin_api_rejects_subscriber(self):
        with closing(app.connect_db()) as db, db:
            for email, role in (("admin@example.test", "admin"), ("user@example.test", "subscriber")):
                db.execute("INSERT INTO users (email, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
                           (email, app.password_hash("correct password"), role, app.now_iso()))
        for email, role in (("admin@example.test", "admin"), ("user@example.test", "subscriber")):
            status, headers, payload = self.request(
                "POST", "/api/auth/login", {"identity": email, "password": "correct password"},
                {"X-Forwarded-Proto": "https"},
            )
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(payload)["user"]["role"], role)
            self.assertIn("Secure", headers["Set-Cookie"])
            if role == "subscriber":
                status, _, _ = self.request("GET", "/api/admin/subscribers", headers={
                    "Cookie": headers["Set-Cookie"].split(";", 1)[0],
                })
                self.assertEqual(status, 403)

    def test_login_limit_and_device_bypass_disabled(self):
        with closing(app.connect_db()) as db, db:
            db.execute("INSERT INTO users (email, password_hash, role, created_at) VALUES (?, ?, 'admin', ?)",
                       ("admin@example.test", app.password_hash("correct password"), app.now_iso()))
        for _ in range(10):
            status, _, _ = self.request("POST", "/api/auth/login", {
                "identity": "admin@example.test", "password": "wrong password",
            })
            self.assertEqual(status, 401)
        status, _, _ = self.request("POST", "/api/auth/login", {
            "identity": "admin@example.test", "password": "correct password",
        })
        self.assertEqual(status, 429)
        for endpoint in ("/api/device/claim", "/api/device/pair"):
            status, _, _ = self.request("POST", endpoint, {})
            self.assertEqual(status, 410)

    def test_admin_alias_requires_admin_role_and_shares_login_limit(self):
        with closing(app.connect_db()) as db, db:
            db.execute("INSERT INTO users (email, username, password_hash, role, created_at) VALUES (?, 'admin', ?, 'admin', ?)",
                       ("admin@example.test", app.password_hash("correct password"), app.now_iso()))
        status, _, payload = self.request("POST", "/api/auth/login", {
            "identity": "ADMIN", "password": "correct password",
        })
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)["user"]["role"], "admin")
        for index in range(10):
            status, _, _ = self.request("POST", "/api/auth/login", {
                "identity": "admin" if index % 2 else "admin@example.test", "password": "wrong password",
            })
            self.assertEqual(status, 401)
        status, _, _ = self.request("POST", "/api/auth/login", {
            "identity": "admin", "password": "correct password",
        })
        self.assertEqual(status, 429)
        with closing(app.connect_db()) as db, db:
            db.execute("UPDATE users SET role = 'subscriber'")
            db.execute("DELETE FROM login_attempts")
        status, _, _ = self.request("POST", "/api/auth/login", {
            "identity": "admin", "password": "correct password",
        })
        self.assertEqual(status, 401)

    def test_static_allowlist_and_admin_authorization(self):
        for path in ("/.env", "/app.py", "/NP.env", "/tests/test_entry_auth.py", "/assets/../app.py"):
            status, _, _ = self.request("GET", path)
            self.assertEqual(status, 404, path)
        for path in ("/", "/home", "/admin", "/app.js", "/assets/ovara-plus-mark.svg"):
            status, _, _ = self.request("GET", path)
            self.assertEqual(status, 200, path)
        status, _, _ = self.request("GET", "/api/admin/subscribers")
        self.assertEqual(status, 401)

    def test_existing_device_session_cannot_access_account(self):
        with closing(app.connect_db()) as db, db:
            db.execute("INSERT INTO users (email, password_hash, role, created_at) VALUES (?, ?, 'subscriber', ?)",
                       ("device-test@ovara.device", app.password_hash("unusable password"), app.now_iso()))
        app.SESSIONS["device-session"] = (1, app.time.time() + 60)
        status, _, _ = self.request("GET", "/api/account", headers={"Cookie": "ovara_session=device-session"})
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
