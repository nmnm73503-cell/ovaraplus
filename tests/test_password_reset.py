import hashlib
import http.client
import json
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import app


class PasswordResetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = mock.patch.object(app, "DATABASE", Path(self.temp.name) / "reset.sqlite")
        self.database.start()
        self.sessions = mock.patch.object(app, "SESSIONS", {"old-session": (1, 9999999999)})
        self.sessions.start()
        with closing(app.connect_db()) as db, db:
            db.executescript("""
                CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, password_hash TEXT);
                CREATE TABLE auth_sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER, expires_at REAL);
                CREATE TABLE password_resets (
                    user_id INTEGER PRIMARY KEY, token_hash TEXT UNIQUE,
                    expires_at REAL NOT NULL, requested_at REAL NOT NULL
                );
                CREATE TABLE password_reset_requests (
                    id INTEGER PRIMARY KEY, email_hash TEXT, requested_at REAL
                );
                INSERT INTO users VALUES (1, 'user@example.test', 'old');
                INSERT INTO auth_sessions VALUES ('persistent-session', 1, 9999999999);
            """)

    def tearDown(self):
        self.sessions.stop()
        self.database.stop()
        self.temp.cleanup()

    def test_reset_expires_revokes_sessions_and_is_single_use(self):
        with mock.patch.object(app, "send_password_reset") as send:
            app.request_password_reset("USER@example.test")
        email, token = send.call_args.args
        self.assertEqual(email, "user@example.test")
        with closing(app.connect_db()) as db:
            stored = db.execute("SELECT token_hash FROM password_resets").fetchone()[0]
        self.assertEqual(stored, hashlib.sha256(token.encode()).hexdigest())
        self.assertNotEqual(stored, token)
        app.complete_password_reset(token, "new secure password")
        with closing(app.connect_db()) as db:
            password = db.execute("SELECT password_hash FROM users WHERE id = 1").fetchone()[0]
            self.assertTrue(app.verify_password("new secure password", password))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0], 0)
        self.assertEqual(app.SESSIONS, {})
        with self.assertRaisesRegex(ValueError, "invalid or expired"):
            app.complete_password_reset(token, "another secure password")

    def test_expired_reset_and_invalid_password_are_rejected(self):
        with mock.patch.object(app, "send_password_reset") as send, mock.patch("app.time.time", return_value=1000):
            app.request_password_reset("user@example.test")
        token = send.call_args.args[1]
        with self.assertRaisesRegex(ValueError, "10 to 1024"):
            app.complete_password_reset(token, "short")
        with mock.patch("app.time.time", return_value=2801):
            with self.assertRaisesRegex(ValueError, "invalid or expired"):
                app.complete_password_reset(token, "new secure password")

    def test_unknown_account_and_request_limit(self):
        with mock.patch.object(app, "send_password_reset") as send:
            app.request_password_reset("unknown@example.test")
            for _ in range(4):
                app.request_password_reset("user@example.test")
        self.assertEqual(send.call_count, 3)
        with closing(app.connect_db()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM password_resets").fetchone()[0], 1)

    def test_smtp_uses_tls_and_link_without_logging_token(self):
        with mock.patch.multiple(app, SMTP_USER="sender@example.test", SMTP_PASSWORD="test-only",
                                 PUBLIC_URL="https://example.test", SMTP_SECURITY="starttls"), \
                mock.patch("app.smtplib.SMTP") as smtp:
            app.send_password_reset("user@example.test", "abc")
            connection = smtp.return_value.__enter__.return_value
            connection.starttls.assert_called_once()
            connection.login.assert_called_once_with("sender@example.test", "test-only")
            message = connection.send_message.call_args.args[0]
            self.assertIn("https://example.test/#reset=abc", message.get_content())
            self.assertEqual(message["To"], "user@example.test")

    def test_smtp_ssl_skips_starttls(self):
        with mock.patch.multiple(app, SMTP_USER="sender@example.test", SMTP_PASSWORD="test-only",
                                 PUBLIC_URL="https://example.test", SMTP_SECURITY="ssl"), \
                mock.patch("app.smtplib.SMTP_SSL") as smtp:
            app.send_password_reset("user@example.test", "abc")
            connection = smtp.return_value.__enter__.return_value
            connection.starttls.assert_not_called()
            connection.login.assert_called_once_with("sender@example.test", "test-only")
            self.assertEqual(connection.send_message.call_args.args[0]["To"], "user@example.test")

    def test_reset_configuration_requires_https_origin(self):
        with mock.patch.multiple(app, SMTP_USER="sender@example.test", SMTP_PASSWORD="test-only",
                                 PUBLIC_URL="https://example.test/path"):
            self.assertFalse(app.reset_email_configured())
        with mock.patch.multiple(app, SMTP_USER="sender@example.test", SMTP_PASSWORD="test-only",
                                 PUBLIC_URL="https://example.test"):
            self.assertTrue(app.reset_email_configured())

    def test_http_request_and_completion(self):
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def post(path, body):
            with closing(http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as client:
                client.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
                response = client.getresponse()
                return response.status, json.loads(response.read())

        try:
            with mock.patch.object(app, "reset_email_configured", return_value=True), \
                    mock.patch.object(app, "send_password_reset") as send:
                status, result = post("/api/auth/password-reset/request", {"email": "user@example.test"})
                self.assertEqual((status, result["ok"]), (200, True))
                token = send.call_args.args[1]
                status, _ = post("/api/auth/password-reset/complete", {
                    "token": token, "password": "valid secure password",
                })
                self.assertEqual(status, 200)
                status, _ = post("/api/auth/password-reset/complete", {
                    "token": token, "password": "valid secure password",
                })
                self.assertEqual(status, 400)
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()


if __name__ == "__main__":
    unittest.main()
