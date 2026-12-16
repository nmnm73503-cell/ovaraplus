import hashlib
import hmac
import http.client
import json
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import app


class BTCPayTests(unittest.TestCase):
    def test_signature_verification_requires_sha256_prefix(self):
        body = b'{"type":"InvoiceSettled"}'
        secret = "test-webhook-secret"
        digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

        self.assertTrue(app.verify_btcpay_signature(body, f"sha256={digest}", secret))
        self.assertTrue(app.verify_btcpay_signature(body, f"SHA256={digest.upper()}", secret))
        self.assertFalse(app.verify_btcpay_signature(body, digest, secret))
        self.assertFalse(app.verify_btcpay_signature(body, f"sha1={digest}", secret))
        self.assertFalse(app.verify_btcpay_signature(body + b" ", f"sha256={digest}", secret))
        self.assertFalse(app.verify_btcpay_signature(body, "sha256=invalid", secret))
        self.assertFalse(app.verify_btcpay_signature(body, f"sha256={digest}", ""))

    def test_configured_requires_public_https_url(self):
        with mock.patch.multiple(
            app,
            BTCPAY_URL="https://pay.example.test",
            BTCPAY_STORE_ID="store",
            BTCPAY_API_KEY="key",
            BTCPAY_WEBHOOK_SECRET="secret",
        ):
            self.assertTrue(app.btcpay_configured())
        with mock.patch.multiple(
            app,
            BTCPAY_URL="http://127.0.0.1:49392",
            BTCPAY_STORE_ID="store",
            BTCPAY_API_KEY="key",
            BTCPAY_WEBHOOK_SECRET="secret",
        ):
            self.assertFalse(app.btcpay_configured())
        with mock.patch.multiple(
            app,
            BTCPAY_URL="https://pay.example.test",
            BTCPAY_STORE_ID="",
            BTCPAY_API_KEY="key",
            BTCPAY_WEBHOOK_SECRET="secret",
        ):
            self.assertFalse(app.btcpay_configured())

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
                    provider TEXT NOT NULL DEFAULT 'nowpayments',
                    provider_link_id TEXT,
                    checkout_url TEXT,
                    provider_transaction_id TEXT,
                    created_at TEXT NOT NULL,
                    paid_at TEXT
                );
                CREATE TABLE btcpay_events (
                    invoice_id TEXT NOT NULL,
                    event TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    PRIMARY KEY (invoice_id, event)
                );
                CREATE TABLE referrals (
                    referred_id INTEGER PRIMARY KEY,
                    referrer_id INTEGER NOT NULL,
                    rewarded_order_id TEXT UNIQUE,
                    rewarded_at TEXT,
                    CHECK (referred_id != referrer_id)
                );
                INSERT INTO users (id, email, role) VALUES (1, 'subscriber@example.test', 'subscriber');
                INSERT INTO payment_orders
                    (id, user_id, plan_key, amount, currency, status, provider, provider_link_id, created_at)
                    VALUES ('order-btc', 1, 'weekly', 2564.10, 'TZS', 'pending', 'btcpay', 'inv-1', '2025-01-01T00:00:00+00:00');
                """
            )

    def tearDown(self):
        self.database_patch.stop()
        self.temp_dir.cleanup()

    def test_settled_invoice_activates_once(self):
        event = {"type": "InvoiceSettled", "invoiceId": "inv-1"}

        self.assertEqual(app.apply_btcpay_event(event), "processed")
        self.assertEqual(app.apply_btcpay_event(event), "duplicate")
        with closing(app.connect_db()) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 1)
            order = db.execute(
                "SELECT status, provider_transaction_id FROM payment_orders WHERE id = 'order-btc'"
            ).fetchone()
            self.assertEqual(order["status"], "completed")
            self.assertEqual(order["provider_transaction_id"], "inv-1")

    def test_processing_then_settled_activates_once(self):
        self.assertEqual(app.apply_btcpay_event({"type": "InvoiceProcessing", "invoiceId": "inv-1"}), "recorded")
        with closing(app.connect_db()) as db:
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-btc'").fetchone()[0],
                "processing",
            )
        self.assertEqual(app.apply_btcpay_event({"type": "InvoiceSettled", "invoiceId": "inv-1"}), "processed")
        with closing(app.connect_db()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 1)

    def test_expired_invoice_marks_order_failed(self):
        self.assertEqual(app.apply_btcpay_event({"type": "InvoiceExpired", "invoiceId": "inv-1"}), "recorded")
        with closing(app.connect_db()) as db:
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-btc'").fetchone()[0],
                "failed",
            )
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 0)

    def test_expired_after_settled_keeps_completed_order(self):
        app.apply_btcpay_event({"type": "InvoiceSettled", "invoiceId": "inv-1"})
        app.apply_btcpay_event({"type": "InvoiceExpired", "invoiceId": "inv-1"})
        with closing(app.connect_db()) as db:
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-btc'").fetchone()[0],
                "completed",
            )

    def test_unknown_invoice_and_event(self):
        self.assertEqual(app.apply_btcpay_event({"type": "InvoiceCreated", "invoiceId": "inv-1"}), "ignored")
        with self.assertRaisesRegex(ValueError, "unknown payment order"):
            app.apply_btcpay_event({"type": "InvoiceSettled", "invoiceId": "inv-missing"})
        with self.assertRaisesRegex(ValueError, "missing an invoice id"):
            app.apply_btcpay_event({"type": "InvoiceSettled"})

    def test_card_order_is_not_matched_by_btcpay_webhook(self):
        with closing(app.connect_db()) as db, db:
            db.execute("UPDATE payment_orders SET provider = 'nowpayments' WHERE id = 'order-btc'")
        with self.assertRaisesRegex(ValueError, "unknown payment order"):
            app.apply_btcpay_event({"type": "InvoiceSettled", "invoiceId": "inv-1"})

    def test_signed_webhook_activates_and_rejects_bad_signature(self):
        secret = "test-webhook-secret"
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            with mock.patch.object(app, "BTCPAY_WEBHOOK_SECRET", secret):
                body = json.dumps({"type": "InvoiceSettled", "invoiceId": "inv-1"}).encode()
                signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

                def post_webhook(header_signature):
                    with closing(http.client.HTTPConnection(
                        "127.0.0.1", server.server_port, timeout=5
                    )) as client:
                        client.request("POST", "/api/webhooks/btcpay", body=body, headers={
                            "Content-Type": "application/json",
                            "BTCPay-Sig": header_signature,
                        })
                        response = client.getresponse()
                        return response.status, json.loads(response.read())

                status, _ = post_webhook("sha256=" + "0" * 64)
                self.assertEqual(status, 401)
                with closing(app.connect_db()) as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 0)
                status, result = post_webhook(f"sha256={signature}")
                self.assertEqual((status, result["outcome"]), (200, "processed"))
                status, result = post_webhook(f"sha256={signature}")
                self.assertEqual((status, result["outcome"]), (200, "duplicate"))
                with closing(app.connect_db()) as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 1)
        finally:
            server.shutdown()
            server_thread.join(timeout=5)
            server.server_close()

    def test_checkout_creates_pending_order_and_redirect_url(self):
        response_body = json.dumps({
            "id": "inv-abc123",
            "checkoutLink": "https://pay.example.test/i/inv-abc123",
        }).encode()
        provider_response = mock.MagicMock()
        provider_response.__enter__.return_value = provider_response
        provider_response.read.return_value = response_body
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        server.timeout = 5
        server_thread = threading.Thread(target=server.handle_request, daemon=True)
        server_thread.start()
        api_settings = {
            "BTCPAY_URL": "https://pay.example.test",
            "BTCPAY_STORE_ID": "test-store",
            "BTCPAY_API_KEY": "test-api-key",
            "BTCPAY_WEBHOOK_SECRET": "test-signing-secret",
            "PUBLIC_URL": "https://ovaraplus.com",
        }
        try:
            with mock.patch.multiple(app, **api_settings), \
                    mock.patch.object(app, "SESSIONS", {"test-session": (1, time.time() + 60)}), \
                    mock.patch("app.urllib.request.urlopen", return_value=provider_response) as create_invoice:
                client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                client.request(
                    "POST",
                    "/api/payments/btcpay/checkout",
                    body=json.dumps({"plan": "weekly"}),
                    headers={"Cookie": "ovara_session=test-session", "Content-Type": "application/json"},
                )
                response = client.getresponse()
                body = json.loads(response.read())
                client.close()
                server_thread.join(timeout=5)

            self.assertEqual(response.status, 200)
            self.assertEqual(body["checkout_url"], "https://pay.example.test/i/inv-abc123")
            provider_request = create_invoice.call_args.args[0]
            self.assertEqual(provider_request.get_header("Authorization"), "token test-api-key")
            self.assertEqual(
                provider_request.full_url,
                "https://pay.example.test/api/v1/stores/test-store/invoices",
            )
            provider_payload = json.loads(provider_request.data)
            self.assertEqual(provider_payload["amount"], str(app.PLANS["weekly"]["checkout_amount"]))
            self.assertEqual(provider_payload["currency"], "TZS")
            self.assertEqual(provider_payload["metadata"]["order_id"], body["order_id"])
            self.assertEqual(provider_payload["checkout"]["redirectURL"], "https://ovaraplus.com/?paid=1")
            with closing(app.connect_db()) as db, db:
                order = db.execute(
                    "SELECT amount, currency, status, provider, provider_link_id FROM payment_orders WHERE id = ?",
                    (body["order_id"],),
                ).fetchone()
            self.assertEqual(
                tuple(order),
                (app.PLANS["weekly"]["checkout_amount"], "TZS", "pending", "btcpay", "inv-abc123"),
            )
        finally:
            server.server_close()

    def test_checkout_unconfigured_returns_503(self):
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        server.timeout = 5
        server_thread = threading.Thread(target=server.handle_request, daemon=True)
        server_thread.start()
        try:
            with mock.patch.object(app, "BTCPAY_URL", ""), \
                    mock.patch.object(app, "SESSIONS", {"test-session": (1, time.time() + 60)}):
                client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                client.request(
                    "POST",
                    "/api/payments/btcpay/checkout",
                    body=json.dumps({"plan": "weekly"}),
                    headers={"Cookie": "ovara_session=test-session", "Content-Type": "application/json"},
                )
                response = client.getresponse()
                body = json.loads(response.read())
                client.close()
                server_thread.join(timeout=5)
            self.assertEqual(response.status, 503)
            self.assertIn("not configured", body["error"])
        finally:
            server.server_close()

    def test_disabled_rail_is_rejected_even_when_configured(self):
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        server.timeout = 5
        server_thread = threading.Thread(target=server.handle_request, daemon=True)
        server_thread.start()
        try:
            with mock.patch.multiple(
                app,
                BTCPAY_URL="https://pay.example.test",
                BTCPAY_STORE_ID="test-store",
                BTCPAY_API_KEY="test-api-key",
                BTCPAY_WEBHOOK_SECRET="test-signing-secret",
                PAYMENT_RAILS=["nowpayments"],
            ), mock.patch.object(app, "SESSIONS", {"test-session": (1, time.time() + 60)}):
                client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                client.request(
                    "POST",
                    "/api/payments/btcpay/checkout",
                    body=json.dumps({"plan": "weekly"}),
                    headers={"Cookie": "ovara_session=test-session", "Content-Type": "application/json"},
                )
                response = client.getresponse()
                response.read()
                client.close()
                server_thread.join(timeout=5)
            self.assertEqual(response.status, 503)
        finally:
            server.server_close()

    def test_enabled_payment_rails_filters_unconfigured(self):
        with mock.patch.multiple(
            app,
            BTCPAY_URL="https://pay.example.test",
            BTCPAY_STORE_ID="store",
            BTCPAY_API_KEY="key",
            BTCPAY_WEBHOOK_SECRET="secret",
            NOWPAYMENTS_API_KEY="YOUR_API_KEY_HERE",
            NOWPAYMENTS_IPN_SECRET="YOUR_IPN_SECRET_HERE",
            PAYMENT_RAILS=["btcpay", "nowpayments"],
        ):
            self.assertEqual(app.enabled_payment_rails(), ["btcpay"])
        with mock.patch.multiple(
            app,
            BTCPAY_URL="",
            NOWPAYMENTS_API_KEY="key",
            NOWPAYMENTS_IPN_SECRET="secret",
            NOWPAYMENTS_PAYOUT_ADDRESS="bc1qlx8kvra7ynh9zf98xe8lvzp930lzglsmvhrk22",
            PAYMENT_RAILS=["btcpay", "nowpayments"],
        ):
            self.assertEqual(app.enabled_payment_rails(), ["nowpayments"])

    def test_webhook_from_other_store_is_rejected(self):
        with mock.patch.object(app, "BTCPAY_STORE_ID", "our-store"):
            with self.assertRaisesRegex(ValueError, "different BTCPay store"):
                app.apply_btcpay_event({"type": "InvoiceSettled", "invoiceId": "inv-1", "storeId": "other-store"})
            self.assertEqual(
                app.apply_btcpay_event({"type": "InvoiceSettled", "invoiceId": "inv-1", "storeId": "our-store"}),
                "processed",
            )

    def test_webhook_unconfigured_returns_503(self):
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            with mock.patch.object(app, "BTCPAY_WEBHOOK_SECRET", ""):
                with closing(http.client.HTTPConnection(
                    "127.0.0.1", server.server_port, timeout=5
                )) as client:
                    client.request("POST", "/api/webhooks/btcpay", body=b"{}", headers={
                        "Content-Type": "application/json",
                    })
                    self.assertEqual(client.getresponse().status, 503)
        finally:
            server.shutdown()
            server_thread.join(timeout=5)
            server.server_close()


if __name__ == "__main__":
    unittest.main()
