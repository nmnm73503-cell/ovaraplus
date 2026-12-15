import http.client
import hashlib
import hmac
import json
import tempfile
import threading
import time
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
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
                CREATE TABLE referrals (
                    referred_id INTEGER PRIMARY KEY,
                    referrer_id INTEGER NOT NULL,
                    rewarded_order_id TEXT UNIQUE,
                    rewarded_at TEXT,
                    CHECK (referred_id != referrer_id)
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

    def test_unconfirmed_event_does_not_block_later_completed_event(self):
        event = {
            "event": "payment.completed", "transaction_id": "txn-pending", "amount": 2999,
            "currency": "TZS", "status": "pending", "metadata": {"order_id": "order-123"},
        }
        with self.assertRaisesRegex(ValueError, "not been confirmed"):
            app.apply_nardopay_event(event)
        event["status"] = "completed"
        self.assertEqual(app.apply_nardopay_event(event), "processed")
        with closing(app.connect_db()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 1)

    def test_currency_mismatch_does_not_activate_subscription(self):
        event = {
            "event": "payment.completed",
            "transaction_id": "txn-wrong-currency",
            "amount": 2999,
            "currency": "USD",
            "status": "completed",
            "metadata": {"order_id": "order-123"},
        }

        with self.assertRaisesRegex(ValueError, "currency does not match"):
            app.apply_nardopay_event(event)
        with closing(app.connect_db()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 0)
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-123'").fetchone()[0],
                "pending",
            )

    def test_signed_webhook_activates_each_duration_once(self):
        test_plans = app.PLANS
        secret = "test-webhook-secret"
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            with mock.patch.object(app, "NARDOPAY_WEBHOOK_SECRET", secret):
                for plan_key, plan in test_plans.items():
                    with self.subTest(plan=plan_key):
                        order_id = f"order-{plan_key}"
                        with closing(app.connect_db()) as db, db:
                            db.execute("DELETE FROM subscriptions")
                            db.execute(
                                """INSERT INTO payment_orders
                                   (id, user_id, plan_key, amount, currency, status, created_at)
                                   VALUES (?, 1, ?, ?, 'TZS', 'pending', ?)""",
                                (order_id, plan_key, plan["checkout_amount"], app.now_iso()),
                            )
                        body = json.dumps({
                            "event": "payment.completed",
                            "transaction_id": f"txn-{plan_key}",
                            "amount": plan["checkout_amount"],
                            "currency": "TZS",
                            "status": "completed",
                            "metadata": {"order_id": order_id},
                        }).encode()
                        signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

                        def post_webhook(header_signature):
                            with closing(http.client.HTTPConnection(
                                "127.0.0.1", server.server_port, timeout=5
                            )) as client:
                                client.request("POST", "/api/webhooks/nardopay", body=body, headers={
                                    "Content-Type": "application/json",
                                    "X-NardoPay-Signature": header_signature,
                                })
                                response = client.getresponse()
                                return response.status, json.loads(response.read())

                        status, _ = post_webhook("0" * 64)
                        self.assertEqual(status, 401)
                        with closing(app.connect_db()) as db:
                            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 0)
                        status, result = post_webhook(signature)
                        self.assertEqual((status, result["outcome"]), (200, "processed"))
                        status, result = post_webhook(signature)
                        self.assertEqual((status, result["outcome"]), (200, "duplicate"))
                        with closing(app.connect_db()) as db:
                            rows = db.execute(
                                "SELECT plan_key, started_at, expires_at, status, seats FROM subscriptions"
                            ).fetchall()
                            self.assertEqual(len(rows), 1)
                            subscription = rows[0]
                            self.assertEqual((subscription["plan_key"], subscription["status"], subscription["seats"]),
                                             (plan_key, "active", 4))
                            started = datetime.fromisoformat(subscription["started_at"])
                            expected = started + timedelta(days=plan["days"]) if "days" in plan else app.add_months(started, plan["months"])
                            self.assertEqual(datetime.fromisoformat(subscription["expires_at"]), expected)
                            self.assertEqual(db.execute(
                                "SELECT status FROM payment_orders WHERE id = ?", (order_id,)
                            ).fetchone()[0], "completed")
        finally:
            server.shutdown()
            server_thread.join(timeout=5)
            server.server_close()

    def test_estimated_prices_use_observed_fee_and_four_devices(self):
        expected = {
            "weekly": (3000, "2564.10", "3000.00", 7, None),
            "monthly": (10000, "8547.01", "10000.00", None, 1),
            "semiannual": (30000, "25641.02", "29999.99", None, 6),
            "yearly": (50000, "42735.04", "50000.00", None, 12),
        }
        self.assertEqual(set(app.PLANS), set(expected))
        for key, (target, base, total, days, months) in expected.items():
            with self.subTest(plan=key):
                plan = app.PLANS[key]
                amount = Decimal(str(plan["checkout_amount"]))
                fee = (amount * Decimal("0.17")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                self.assertEqual(amount, Decimal(base))
                self.assertEqual(amount + fee, Decimal(total))
                self.assertEqual(plan["amount"], target)
                self.assertEqual(plan["seats"], 4)
                self.assertEqual(plan.get("days"), days)
                self.assertEqual(plan.get("months"), months)
                self.assertEqual(plan["currency"], "TZS")
        self.assertEqual(app.pricing.plan_prices("TZ")["plans"]["semiannual"]["display"], "30 000 TZS")
        self.assertTrue(all(row["semiannual"] == "30 000 TZS" and row["semiannual_seats"] == 4
                            for row in app.pricing.all_country_prices()))

    def test_referral_bonus_applies_once_after_first_successful_payment(self):
        for plan_key, bonus_days in app.REFERRAL_BONUS_DAYS.items():
            with self.subTest(plan=plan_key):
                with closing(app.connect_db()) as db, db:
                    db.execute("DELETE FROM referrals")
                    db.execute("DELETE FROM subscriptions")
                    db.execute("DELETE FROM nardopay_events")
                    db.execute("DELETE FROM payment_orders")
                    db.execute("INSERT OR IGNORE INTO users (id, email, role) VALUES (2, 'referrer@example.test', 'subscriber')")
                    db.execute("INSERT INTO referrals (referred_id, referrer_id) VALUES (1, 2)")
                    db.execute(
                        """INSERT INTO payment_orders (id, user_id, plan_key, amount, currency, status, created_at)
                           VALUES ('ref-order', 1, ?, 3000, 'TZS', 'pending', ?)""",
                        (plan_key, app.now_iso()),
                    )
                event = {
                    "event": "payment.completed", "transaction_id": "ref-txn",
                    "amount": 3000, "currency": "TZS", "status": "completed",
                    "metadata": {"order_id": "ref-order"},
                }
                self.assertEqual(app.apply_nardopay_event(event), "processed")
                self.assertEqual(app.apply_nardopay_event(event), "duplicate")
                with closing(app.connect_db()) as db:
                    rows = db.execute("SELECT * FROM subscriptions ORDER BY user_id").fetchall()
                    self.assertEqual(len(rows), 2)
                    referred, referrer = rows
                    start = datetime.fromisoformat(referred["started_at"])
                    plan = app.PLANS[plan_key]
                    paid_until = start + timedelta(days=plan["days"]) if "days" in plan else app.add_months(start, plan["months"])
                    self.assertEqual(datetime.fromisoformat(referred["expires_at"]), paid_until + timedelta(days=bonus_days))
                    self.assertEqual(
                        datetime.fromisoformat(referrer["expires_at"]) - datetime.fromisoformat(referrer["started_at"]),
                        timedelta(days=bonus_days),
                    )
                    self.assertEqual(db.execute("SELECT rewarded_order_id FROM referrals").fetchone()[0], "ref-order")

    def test_referral_extends_active_referrer_only_on_first_paid_order(self):
        expiry = datetime.now(app.timezone.utc).replace(microsecond=0) + timedelta(days=20)
        with closing(app.connect_db()) as db, db:
            db.execute("INSERT INTO users (id, email, role) VALUES (2, 'referrer@example.test', 'subscriber')")
            db.execute("INSERT INTO referrals (referred_id, referrer_id) VALUES (1, 2)")
            db.execute(
                """INSERT INTO subscriptions (user_id, plan_key, started_at, expires_at, status, pairing_code, seats)
                   VALUES (2, 'monthly', ?, ?, 'active', 'TEST12', 4)""",
                (app.now_iso(), expiry.isoformat()),
            )
        event = {
            "event": "payment.completed", "transaction_id": "first-txn",
            "amount": 2999, "currency": "TZS", "status": "completed",
            "metadata": {"order_id": "order-123"},
        }
        self.assertEqual(app.apply_nardopay_event(event), "processed")
        with closing(app.connect_db()) as db, db:
            self.assertEqual(
                datetime.fromisoformat(db.execute("SELECT expires_at FROM subscriptions WHERE user_id = 2").fetchone()[0]),
                expiry + timedelta(days=7),
            )
            db.execute(
                """INSERT INTO payment_orders (id, user_id, plan_key, amount, currency, status, created_at)
                   VALUES ('second', 1, 'yearly', 3000, 'TZS', 'pending', ?)""",
                (app.now_iso(),),
            )
        event.update(transaction_id="second-txn", amount=3000, metadata={"order_id": "second"})
        self.assertEqual(app.apply_nardopay_event(event), "processed")
        with closing(app.connect_db()) as db:
            self.assertEqual(
                datetime.fromisoformat(db.execute("SELECT expires_at FROM subscriptions WHERE user_id = 2").fetchone()[0]),
                expiry + timedelta(days=7),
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
            provider_request = create_link.call_args.args[0]
            self.assertEqual(provider_request.get_header("Authorization"), "Bearer test-api-key")
            provider_payload = json.loads(provider_request.data)
            self.assertEqual(provider_payload["amount"], app.PLANS["weekly"]["checkout_amount"])
            self.assertEqual(provider_payload["currency"], "TZS")
            self.assertEqual(provider_payload["link_type"], "payment")
            self.assertEqual(provider_payload["metadata"]["order_id"], body["order_id"])
            with closing(app.connect_db()) as db, db:
                order = db.execute(
                    "SELECT amount, currency, status, provider_link_id FROM payment_orders WHERE id = ?",
                    (body["order_id"],),
                ).fetchone()
            self.assertEqual(tuple(order), (app.PLANS["weekly"]["checkout_amount"], "TZS", "pending", "nardo-link-123"))
        finally:
            server.server_close()


if __name__ == "__main__":
    unittest.main()
