import http.client
import hashlib
import hmac
import json
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import app


class NardoPayTests(unittest.TestCase):
    def test_signature_verification_uses_exact_raw_body(self):
        body = b'{"event":"payment.completed"}'
        secret = "test-webhook-secret"
        signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

        self.assertTrue(app.verify_nardopay_signature(body, signature, secret))
        self.assertFalse(app.verify_nardopay_signature(body + b" ", signature, secret))
        self.assertFalse(app.verify_nardopay_signature(body, "invalid", secret))

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "payments.sqlite3"
        self.database_patch = mock.patch.object(app, "DATABASE", self.database_path)
        self.database_patch.start()
        with closing(app.connect_db()) as db, db:
            db.executescript(
                """
                CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL, role TEXT NOT NULL);
                CREATE TABLE subscriptions (
                    id INTEGER PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    plan_key TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    pairing_code TEXT,
                    seats INTEGER
                );
                CREATE TABLE payment_orders (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    plan_key TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    currency TEXT NOT NULL,
                    status TEXT NOT NULL,
                    provider_link_id TEXT,
                    checkout_url TEXT,
                    provider_transaction_id TEXT,
                    created_at TEXT NOT NULL,
                    paid_at TEXT
                );
                CREATE TABLE nardopay_events (
                    transaction_id TEXT NOT NULL,
                    event TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    PRIMARY KEY (transaction_id, event)
                );
                INSERT INTO users (id, email, role) VALUES (1, 'subscriber@example.test', 'subscriber');
                INSERT INTO payment_orders
                    (id, user_id, plan_key, amount, currency, status, created_at)
                    VALUES ('order-123', 1, 'weekly', 2999, 'TZS', 'pending', '2025-01-01T00:00:00+00:00');
                """
            )

    def tearDown(self):
        self.database_patch.stop()
        self.temp_dir.cleanup()

    def test_completed_payment_activates_once(self):
        event = {
            "event": "payment.completed",
            "transaction_id": "txn-123",
            "amount": 2999,
            "currency": "TZS",
            "status": "completed",
            "metadata": {"order_id": "order-123"},
        }

        self.assertEqual(app.apply_nardopay_event(event), "processed")
        self.assertEqual(app.apply_nardopay_event(event), "duplicate")
        with closing(app.connect_db()) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 1)
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-123'").fetchone()[0],
                "completed",
            )

    def test_amount_mismatch_does_not_activate_subscription(self):
        event = {
            "event": "payment.completed",
            "transaction_id": "txn-wrong-amount",
            "amount": 2998,
            "currency": "TZS",
            "status": "completed",
            "metadata": {"order_id": "order-123"},
        }

        with self.assertRaisesRegex(ValueError, "amount does not match"):
            app.apply_nardopay_event(event)
        with closing(app.connect_db()) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 0)
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-123'").fetchone()[0],
                "pending",
            )

    def test_checkout_creates_pending_order_and_redirect_url(self):
        response_body = json.dumps({
            "success": True,
            "link_id": "nardo-link-123",
            "url": "https://nardopay.com/p/checkout-code?pay=1",
        }).encode()
        provider_response = mock.MagicMock()
        provider_response.__enter__.return_value = provider_response
        provider_response.read.return_value = response_body
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        server.timeout = 5
        server_thread = threading.Thread(target=server.handle_request, daemon=True)
        server_thread.start()
        api_settings = {
            "NARDOPAY_API_KEY": "test-api-key",
            "NARDOPAY_WEBHOOK_SECRET": "test-signing-secret",
            "NARDOPAY_WEBHOOK_URL": "https://billing.example.test/api/webhooks/nardopay",
            "NARDOPAY_CREATE_PAYMENT_LINK_URL": (
                "https://mczqwqsvumfsneoknlep.supabase.co/functions/v1/create-payment-link-api"
            ),
        }
        try:
            with mock.patch.multiple(app, **api_settings), \
                    mock.patch.object(app, "SESSIONS", {"test-session": (1, time.time() + 60)}), \
                    mock.patch("app.urllib.request.urlopen", return_value=provider_response) as create_link:
                client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                client.request(
                    "POST",
                    "/api/payments/nardopay/checkout",
                    body=json.dumps({"plan": "weekly"}),
                    headers={"Cookie": "ovara_session=test-session", "Content-Type": "application/json"},
                )
                response = client.getresponse()
                body = json.loads(response.read())
                client.close()
                server_thread.join(timeout=5)

            self.assertEqual(response.status, 200)
            self.assertEqual(body["checkout_url"], "https://nardopay.com/p/checkout-code?pay=1")
            provider_payload = json.loads(create_link.call_args.args[0].data)
            self.assertEqual(provider_payload["amount"], 2999)
            self.assertEqual(provider_payload["link_type"], "payment")
            self.assertEqual(provider_payload["metadata"]["order_id"], body["order_id"])
            with closing(app.connect_db()) as db, db:
                order = db.execute(
                    "SELECT amount, currency, status, provider_link_id FROM payment_orders WHERE id = ?",
                    (body["order_id"],),
                ).fetchone()
            self.assertEqual(tuple(order), (2999, "TZS", "pending", "nardo-link-123"))
        finally:
            server.server_close()


if __name__ == "__main__":
    unittest.main()
