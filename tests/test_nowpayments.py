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


def sign(body, secret):
    """Reproduce the NOWPayments IPN signature: HMAC-SHA512 over sorted-key JSON."""
    canonical = json.dumps(json.loads(body), sort_keys=True, separators=(",", ":"))
    return hmac.new(secret.encode(), canonical.encode(), hashlib.sha512).hexdigest()


class NowPaymentsTests(unittest.TestCase):
    def test_signature_verification_uses_sorted_key_canonical_json(self):
        secret = "test-ipn-secret"
        body = b'{"payment_status":"finished","order_id":"order-123","payment_id":42}'
        signature = sign(body, secret)

        self.assertTrue(app.verify_nowpayments_signature(body, signature, secret))
        # Key order in the raw body must not matter.
        reordered = b'{"order_id":"order-123","payment_id":42,"payment_status":"finished"}'
        self.assertTrue(app.verify_nowpayments_signature(reordered, signature, secret))
        self.assertFalse(app.verify_nowpayments_signature(body, "invalid", secret))
        self.assertFalse(app.verify_nowpayments_signature(body, signature, "wrong-secret"))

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
                CREATE TABLE nowpayments_events (
                    payment_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    PRIMARY KEY (payment_id, status)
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
                    VALUES ('order-123', 1, 'weekly', 2.0, 'USD', 'pending', '2025-01-01T00:00:00+00:00');
                """
            )

    def tearDown(self):
        self.database_patch.stop()
        self.temp_dir.cleanup()

    def test_finished_payment_activates_once(self):
        event = {
            "payment_id": 42,
            "payment_status": "finished",
            "price_amount": 2.0,
            "price_currency": "usd",
            "order_id": "order-123",
        }

        self.assertEqual(app.apply_nowpayments_event(event), "processed")
        self.assertEqual(app.apply_nowpayments_event(event), "duplicate")
        with closing(app.connect_db()) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 1)
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-123'").fetchone()[0],
                "completed",
            )

    def test_amount_mismatch_does_not_activate_subscription(self):
        event = {
            "payment_id": 43,
            "payment_status": "finished",
            "price_amount": 1.5,
            "price_currency": "usd",
            "order_id": "order-123",
        }

        with self.assertRaisesRegex(ValueError, "amount does not match"):
            app.apply_nowpayments_event(event)
        with closing(app.connect_db()) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 0)
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-123'").fetchone()[0],
                "pending",
            )

    def test_currency_mismatch_does_not_activate_subscription(self):
        event = {
            "payment_id": 44,
            "payment_status": "finished",
            "price_amount": 2.0,
            "price_currency": "tzs",
            "order_id": "order-123",
        }

        with self.assertRaisesRegex(ValueError, "currency does not match"):
            app.apply_nowpayments_event(event)
        with closing(app.connect_db()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 0)

    def test_waiting_status_marks_processing_then_finished_grants(self):
        waiting = {
            "payment_id": 45,
            "payment_status": "waiting",
            "price_amount": 2.0,
            "price_currency": "usd",
            "order_id": "order-123",
        }
        self.assertEqual(app.apply_nowpayments_event(waiting), "recorded")
        with closing(app.connect_db()) as db:
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-123'").fetchone()[0],
                "processing",
            )
        finished = dict(waiting, payment_status="finished")
        self.assertEqual(app.apply_nowpayments_event(finished), "processed")
        with closing(app.connect_db()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 1)

    def test_failed_status_marks_order_failed(self):
        event = {
            "payment_id": 46,
            "payment_status": "expired",
            "price_amount": 2.0,
            "price_currency": "usd",
            "order_id": "order-123",
        }
        self.assertEqual(app.apply_nowpayments_event(event), "recorded")
        with closing(app.connect_db()) as db:
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-123'").fetchone()[0],
                "failed",
            )

    def test_unknown_order_is_rejected(self):
        event = {
            "payment_id": 47,
            "payment_status": "finished",
            "price_amount": 2.0,
            "price_currency": "usd",
            "order_id": "nope",
        }
        with self.assertRaisesRegex(ValueError, "unknown payment order"):
            app.apply_nowpayments_event(event)

    def test_signed_webhook_activates_each_duration_once(self):
        secret = "test-ipn-secret"
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            with mock.patch.object(app, "NOWPAYMENTS_IPN_SECRET", secret):
                for index, (plan_key, plan) in enumerate(app.PLANS.items()):
                    with self.subTest(plan=plan_key):
                        order_id = f"order-{plan_key}"
                        with closing(app.connect_db()) as db, db:
                            db.execute("DELETE FROM subscriptions")
                            db.execute(
                                """INSERT INTO payment_orders
                                   (id, user_id, plan_key, amount, currency, status, created_at)
                                   VALUES (?, 1, ?, ?, 'USD', 'pending', ?)""",
                                (order_id, plan_key, plan["usd_amount"], app.now_iso()),
                            )
                        body = json.dumps({
                            "payment_id": 900 + index,
                            "payment_status": "finished",
                            "price_amount": plan["usd_amount"],
                            "price_currency": "usd",
                            "order_id": order_id,
                        }).encode()
                        signature = sign(body, secret)

                        def post_webhook(header_signature):
                            with closing(http.client.HTTPConnection(
                                "127.0.0.1", server.server_port, timeout=5
                            )) as client:
                                client.request("POST", "/api/webhooks/nowpayments", body=body, headers={
                                    "Content-Type": "application/json",
                                    "x-nowpayments-sig": header_signature,
                                })
                                response = client.getresponse()
                                return response.status, json.loads(response.read())

                        status, _ = post_webhook("0" * 128)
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
            "yearly": (60000, "51282.05", "60000.00", None, 12),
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
                self.assertGreater(plan["usd_amount"], 0)
        self.assertEqual(app.pricing.plan_prices("TZ")["plans"]["semiannual"]["display"], "30 000 TZS")
        self.assertTrue(all(row["semiannual"] == "30 000 TZS" and row["semiannual_seats"] == 4
                            for row in app.pricing.all_country_prices()))

    def test_referral_bonus_applies_once_after_first_successful_payment(self):
        for plan_key, bonus_days in app.REFERRAL_BONUS_DAYS.items():
            with self.subTest(plan=plan_key):
                with closing(app.connect_db()) as db, db:
                    db.execute("DELETE FROM referrals")
                    db.execute("DELETE FROM subscriptions")
                    db.execute("DELETE FROM nowpayments_events")
                    db.execute("DELETE FROM payment_orders")
                    db.execute("INSERT OR IGNORE INTO users (id, email, role) VALUES (2, 'referrer@example.test', 'subscriber')")
                    db.execute("INSERT INTO referrals (referred_id, referrer_id) VALUES (1, 2)")
                    db.execute(
                        """INSERT INTO payment_orders (id, user_id, plan_key, amount, currency, status, created_at)
                           VALUES ('ref-order', 1, ?, 2.0, 'USD', 'pending', ?)""",
                        (plan_key, app.now_iso()),
                    )
                event = {
                    "payment_id": 500, "payment_status": "finished",
                    "price_amount": 2.0, "price_currency": "usd",
                    "order_id": "ref-order",
                }
                self.assertEqual(app.apply_nowpayments_event(event), "processed")
                self.assertEqual(app.apply_nowpayments_event(event), "duplicate")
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
            "payment_id": 600, "payment_status": "finished",
            "price_amount": 2.0, "price_currency": "usd",
            "order_id": "order-123",
        }
        self.assertEqual(app.apply_nowpayments_event(event), "processed")
        with closing(app.connect_db()) as db, db:
            self.assertEqual(
                datetime.fromisoformat(db.execute("SELECT expires_at FROM subscriptions WHERE user_id = 2").fetchone()[0]),
                expiry + timedelta(days=7),
            )
            db.execute(
                """INSERT INTO payment_orders (id, user_id, plan_key, amount, currency, status, created_at)
                   VALUES ('second', 1, 'yearly', 2.0, 'USD', 'pending', ?)""",
                (app.now_iso(),),
            )
        event.update(payment_id=601, order_id="second")
        self.assertEqual(app.apply_nowpayments_event(event), "processed")
        with closing(app.connect_db()) as db:
            self.assertEqual(
                datetime.fromisoformat(db.execute("SELECT expires_at FROM subscriptions WHERE user_id = 2").fetchone()[0]),
                expiry + timedelta(days=7),
            )

    def test_checkout_creates_pending_order_and_redirect_url(self):
        response_body = json.dumps({
            "id": "4522625843",
            "invoice_url": "https://nowpayments.io/payment/?iid=4522625843",
        }).encode()
        provider_response = mock.MagicMock()
        provider_response.__enter__.return_value = provider_response
        provider_response.read.return_value = response_body
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        server.timeout = 5
        server_thread = threading.Thread(target=server.handle_request, daemon=True)
        server_thread.start()
        api_settings = {
            "NOWPAYMENTS_API_KEY": "test-api-key",
            "NOWPAYMENTS_IPN_SECRET": "test-ipn-secret",
            "NOWPAYMENTS_API_URL": "https://api.nowpayments.io/v1",
            "NOWPAYMENTS_INVOICE_CURRENCY": "USD",
            "NOWPAYMENTS_PAYOUT_ADDRESS": "bc1qlx8kvra7ynh9zf98xe8lvzp930lzglsmvhrk22",
            "NOWPAYMENTS_PAYOUT_CURRENCY": "btc",
            "PAYMENT_RAILS": ["btcpay", "nowpayments"],
            "PUBLIC_URL": "https://billing.example.test",
        }
        try:
            with mock.patch.multiple(app, **api_settings), \
                    mock.patch.object(app, "SESSIONS", {"test-session": (1, time.time() + 60)}), \
                    mock.patch("app.urllib.request.urlopen", return_value=provider_response) as create_invoice:
                client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                client.request(
                    "POST",
                    "/api/payments/nowpayments/checkout",
                    body=json.dumps({"plan": "weekly"}),
                    headers={"Cookie": "ovara_session=test-session", "Content-Type": "application/json"},
                )
                response = client.getresponse()
                body = json.loads(response.read())
                client.close()
                server_thread.join(timeout=5)

            self.assertEqual(response.status, 200)
            self.assertEqual(body["checkout_url"], "https://nowpayments.io/payment/?iid=4522625843")
            provider_request = create_invoice.call_args.args[0]
            self.assertEqual(provider_request.get_header("X-api-key"), "test-api-key")
            self.assertEqual(provider_request.full_url, "https://api.nowpayments.io/v1/invoice")
            provider_payload = json.loads(provider_request.data)
            self.assertEqual(provider_payload["price_amount"], app.PLANS["weekly"]["usd_amount"])
            self.assertEqual(provider_payload["price_currency"], "usd")
            self.assertEqual(provider_payload["order_id"], body["order_id"])
            # The invoice must settle to our own wallet, not a NOWPayments balance.
            self.assertEqual(provider_payload["payout_address"], "bc1qlx8kvra7ynh9zf98xe8lvzp930lzglsmvhrk22")
            self.assertEqual(provider_payload["payout_currency"], "btc")
            self.assertEqual(
                provider_payload["ipn_callback_url"],
                "https://billing.example.test/api/webhooks/nowpayments",
            )
            with closing(app.connect_db()) as db, db:
                order = db.execute(
                    "SELECT amount, currency, status, provider, provider_link_id FROM payment_orders WHERE id = ?",
                    (body["order_id"],),
                ).fetchone()
            self.assertEqual(
                tuple(order),
                (app.PLANS["weekly"]["usd_amount"], "USD", "pending", "nowpayments", "4522625843"),
            )
        finally:
            server.server_close()

    def test_payout_address_validation(self):
        self.assertEqual(
            app.valid_btc_address("bc1qlx8kvra7ynh9zf98xe8lvzp930lzglsmvhrk22"),
            "bc1qlx8kvra7ynh9zf98xe8lvzp930lzglsmvhrk22",
        )
        # bech32 is case-insensitive; normalise to lower case.
        self.assertEqual(
            app.valid_btc_address("BC1QLX8KVRA7YNH9ZF98XE8LVZP930LZGLSMVHRK22"),
            "bc1qlx8kvra7ynh9zf98xe8lvzp930lzglsmvhrk22",
        )
        self.assertEqual(
            app.valid_btc_address("1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2"),
            "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2",
        )
        for bad in ("", "   ", "not-an-address", "bc1", "0BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2"):
            self.assertEqual(app.valid_btc_address(bad), "", bad)

    def test_rail_is_hidden_without_a_payout_address(self):
        settings = {
            "NOWPAYMENTS_API_KEY": "test-api-key",
            "NOWPAYMENTS_IPN_SECRET": "test-ipn-secret",
            "NOWPAYMENTS_API_URL": "https://api.nowpayments.io/v1",
            "NOWPAYMENTS_PAYOUT_ADDRESS": "",
            "PAYMENT_RAILS": ["nowpayments"],
        }
        with mock.patch.multiple(app, **settings):
            self.assertFalse(app.nowpayments_configured())
            self.assertEqual(app.enabled_payment_rails(), [])
        with mock.patch.multiple(app, **{**settings, "NOWPAYMENTS_PAYOUT_ADDRESS": "bc1qlx8kvra7ynh9zf98xe8lvzp930lzglsmvhrk22"}):
            self.assertTrue(app.nowpayments_configured())
            self.assertEqual(app.enabled_payment_rails(), ["nowpayments"])


if __name__ == "__main__":
    unittest.main()
