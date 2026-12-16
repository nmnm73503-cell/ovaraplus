import base64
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

# A throwaway 2048-bit RSA key used only by these tests.
TEST_PUBLIC_PEM = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAoSJHESRGWfke87HHTe9F
KtcYtQ69Zrj0X8wkfPPz3dAUw3uRBo0w1p8t07t3RNcPks6Wl7nKRGUPJe5x3H6O
rBv4HRZaLgn+EIJMQNpt7cCx2Qz8SyAkdSaydybCKg2eE1pWUdwwCda2S8AqKlKu
3cnAku4fImTd9X+khqYmruxu49yGEP+sKTgogePKzzrOgdlxMGS/ZolemoT4w/td
MI02RQWbsOmpHVGWSsZ/Gp6GpPl4HGfXLXI2a1fe117497nvyKXWSczFx1/6e0bF
F74B3F/d6lRE9rggEGZsxXC4QAHDrZwWzx2tvG2wbApmw5CYqjZd2PZh3pkeUZwE
2wIDAQAB
-----END PUBLIC KEY-----"""
TEST_MODULUS = 20341270016694918887940634515557380172990938514271956625054785908278771992203602628127103838111915803519260307695677156271278933606402393923644531865917186718988348136087839817374697734643877535042554367698098952779149863987109477299564964231111282509583500777601409317480527347429305370022925826510336507621205181317235509806758277894904126726543779206810015642193333329808693981451007046955021594702805823454308557250491611930577490254887966421202049172469222111348181335214857135573200117540471281437522243693461320575739321237774440027999114310329003804053742122753802926811037539738281315736960937429458898126043
TEST_PRIVATE_EXPONENT = 663278667404321858851170117029252505144904948426067279670141713627290473279812912039117153700126097809186555343480203289008088272531271126460295170628271480514489524494861127145425165310190675380104958783142918688512493085439567770712274418448888577795442897321119546385337854058874003627553786277256955868988597630713137360513973494014360475792755762576365185727930117538278211643992998058803211836340099258603284094815673322029189897402917265792665257677445878334299732884258554497457432553850007034996582331784682981940334967487478581751600472371282692691158637790622603101659127740486301850438886892807029987561


def _der(tag, payload):
    length = len(payload)
    if length < 0x80:
        return bytes([tag, length]) + payload
    encoded = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(encoded)]) + encoded + payload


def _der_int(value):
    raw = value.to_bytes((value.bit_length() + 7) // 8 or 1, "big")
    if raw[0] & 0x80:
        raw = b"\x00" + raw
    return _der(0x02, raw)


def build_public_pem(modulus, exponent):
    rsa_key = _der(0x30, _der_int(modulus) + _der_int(exponent))
    algorithm = _der(0x30, bytes.fromhex("06092a864886f70d010101") + b"\x05\x00")
    spki = _der(0x30, algorithm + _der(0x03, b"\x00" + rsa_key))
    body = base64.b64encode(spki).decode()
    lines = [body[index:index + 64] for index in range(0, len(body), 64)]
    return "-----BEGIN PUBLIC KEY-----\n" + "\n".join(lines) + "\n-----END PUBLIC KEY-----\n"


def sign_url(signed, modulus, private_exponent):
    size = (modulus.bit_length() + 7) // 8
    digest = hashlib.sha256(signed.encode()).digest()
    prefix = bytes.fromhex("3031300d060960864801650304020105000420")
    padding = b"\xff" * (size - len(digest) - len(prefix) - 3)
    encoded = b"\x00\x01" + padding + b"\x00" + prefix + digest
    signature = pow(int.from_bytes(encoded, "big"), private_exponent, modulus)
    return base64.b64encode(signature.to_bytes(size, "big")).decode()


class PayGateSignatureTests(unittest.TestCase):
    """RSA-2048/SHA-256 PKCS#1 v1.5 verification, implemented without dependencies."""

    @classmethod
    def setUpClass(cls):
        cls.n = TEST_MODULUS
        cls.d = TEST_PRIVATE_EXPONENT
        cls.pem = TEST_PUBLIC_PEM

    def test_valid_signature_verifies(self):
        signed = "https://ovaraplus.com/api/webhooks/paygate?order=abc&value_coin=2.0"
        self.assertTrue(app.verify_paygate_signature(signed, sign_url(signed, self.n, self.d), self.pem))

    def test_tampered_url_fails(self):
        signed = "https://ovaraplus.com/api/webhooks/paygate?order=abc&value_coin=2.0"
        signature = sign_url(signed, self.n, self.d)
        tampered = signed.replace("value_coin=2.0", "value_coin=20.0")
        self.assertFalse(app.verify_paygate_signature(tampered, signature, self.pem))

    def test_garbage_inputs_fail_closed(self):
        signed = "https://ovaraplus.com/api/webhooks/paygate?order=abc"
        self.assertFalse(app.verify_paygate_signature(signed, "", self.pem))
        self.assertFalse(app.verify_paygate_signature(signed, "not-base64!!", self.pem))
        self.assertFalse(app.verify_paygate_signature(signed, "AAAA", self.pem))
        self.assertFalse(app.verify_paygate_signature(signed, sign_url(signed, self.n, self.d), ""))
        self.assertFalse(app.verify_paygate_signature(signed, sign_url(signed, self.n, self.d), "not a pem"))


class PayGateEventTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "paygate.sqlite3"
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
                    provider TEXT NOT NULL DEFAULT 'paygate',
                    provider_link_id TEXT,
                    checkout_url TEXT,
                    provider_transaction_id TEXT,
                    created_at TEXT NOT NULL,
                    paid_at TEXT
                );
                CREATE TABLE paygate_events (
                    txid_in TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    coin TEXT NOT NULL,
                    received_at TEXT NOT NULL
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
                    VALUES ('order-123', 1, 'yearly', 24.0, 'USD', 'pending', '2025-01-01T00:00:00+00:00');
                """
            )

    def tearDown(self):
        self.database_patch.stop()
        self.temp_dir.cleanup()

    def callback(self, **overrides):
        params = {
            "order": "order-123",
            "txid_in": "0xabc123",
            "coin": "polygon_usdc",
            "value_coin": "23.10",
        }
        params.update(overrides)
        return params

    def test_settled_callback_activates_once(self):
        self.assertEqual(app.apply_paygate_event(self.callback()), "processed")
        self.assertEqual(app.apply_paygate_event(self.callback()), "duplicate")
        with closing(app.connect_db()) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 1)
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-123'").fetchone()[0],
                "completed",
            )

    def test_repeated_callback_with_new_txid_does_not_double_grant(self):
        self.assertEqual(app.apply_paygate_event(self.callback()), "processed")
        self.assertEqual(app.apply_paygate_event(self.callback(txid_in="0xdef456")), "duplicate")
        with closing(app.connect_db()) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 1)

    def test_underpayment_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "settlement floor"):
            app.apply_paygate_event(self.callback(value_coin="10.00"))
        with closing(app.connect_db()) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 0)
            self.assertEqual(
                db.execute("SELECT status FROM payment_orders WHERE id = 'order-123'").fetchone()[0],
                "pending",
            )

    def test_fee_shortfall_within_tolerance_still_grants(self):
        # 5% provider plus 1% platform is the worst case on the provider list.
        self.assertEqual(app.apply_paygate_event(self.callback(value_coin="22.56")), "processed")

    def test_unexpected_coin_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unexpected coin"):
            app.apply_paygate_event(self.callback(coin="btc"))

    def test_missing_references_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "missing its order"):
            app.apply_paygate_event(self.callback(order=""))
        with self.assertRaisesRegex(ValueError, "missing its order"):
            app.apply_paygate_event(self.callback(txid_in=""))

    def test_unknown_order_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown payment order"):
            app.apply_paygate_event(self.callback(order="nope"))

    def test_order_from_another_provider_is_rejected(self):
        with closing(app.connect_db()) as db, db:
            db.execute("UPDATE payment_orders SET provider = 'nowpayments' WHERE id = 'order-123'")
        with self.assertRaisesRegex(ValueError, "unknown payment order"):
            app.apply_paygate_event(self.callback())

    def test_invalid_amount_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "amount is invalid"):
            app.apply_paygate_event(self.callback(value_coin="abc"))
        with self.assertRaisesRegex(ValueError, "amount is invalid"):
            app.apply_paygate_event(self.callback(value_coin="0"))


class PayGateCallbackRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "route.sqlite3"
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
                    provider TEXT NOT NULL DEFAULT 'paygate',
                    provider_link_id TEXT,
                    checkout_url TEXT,
                    provider_transaction_id TEXT,
                    created_at TEXT NOT NULL,
                    paid_at TEXT
                );
                CREATE TABLE paygate_events (
                    txid_in TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    coin TEXT NOT NULL,
                    received_at TEXT NOT NULL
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
                    VALUES ('order-123', 1, 'yearly', 24.0, 'USD', 'pending', '2025-01-01T00:00:00+00:00');
                """
            )
        self.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.database_patch.stop()
        self.temp_dir.cleanup()

    def get(self, query, signature=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        headers = {"X-PayGate-Signature": signature} if signature is not None else {}
        connection.request("GET", f"/api/webhooks/paygate?{query}", headers=headers)
        response = connection.getresponse()
        body = response.read().decode()
        connection.close()
        return response.status, body

    def test_unsigned_callback_is_rejected(self):
        with mock.patch.object(app, "PAYGATE_CALLBACK_PUBLIC_KEY", "pem"):
            self.assertEqual(self.get("order=order-123&txid_in=0xabc")[0], 403)

    def test_unconfigured_key_returns_503(self):
        with mock.patch.object(app, "PAYGATE_CALLBACK_PUBLIC_KEY", ""):
            self.assertEqual(self.get("order=order-123&txid_in=0xabc")[0], 503)

    def test_signed_callback_answers_ok_and_grants(self):
        query = "order=order-123&txid_in=0xabc&coin=polygon_usdc&value_coin=23.10"
        signed = f"{app.PAYGATE_CALLBACK_BASE}?{query}"
        with mock.patch.object(app, "PAYGATE_CALLBACK_PUBLIC_KEY", TEST_PUBLIC_PEM):
            signature = sign_url(signed, TEST_MODULUS, TEST_PRIVATE_EXPONENT)
            status, body = self.get(query, signature)
        self.assertEqual((status, body), (200, "ok"))
        with closing(app.connect_db()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 1)

    def test_bad_signature_does_not_grant(self):
        query = "order=order-123&txid_in=0xabc&coin=polygon_usdc&value_coin=23.10"
        with mock.patch.object(app, "PAYGATE_CALLBACK_PUBLIC_KEY", TEST_PUBLIC_PEM):
            status, _ = self.get(query, "AAAA")
        self.assertEqual(status, 403)
        with closing(app.connect_db()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0], 0)


class PayGateConfigTests(unittest.TestCase):
    def test_rail_hidden_until_fully_configured(self):
        with mock.patch.multiple(
            app,
            PAYGATE_API_URL="https://api-x.paygate.to",
            PAYGATE_CHECKOUT_DOMAIN="pay.ovaraplus.com",
            PAYGATE_PAYOUT_ADDRESS="0xbb032ec32920593FBeD3d6D9C102d09f049830C4",
            PAYGATE_CALLBACK_BASE="https://ovaraplus.com/api/webhooks/paygate",
            PAYGATE_CALLBACK_PUBLIC_KEY="pem",
        ):
            self.assertTrue(app.paygate_configured())
            for field, value in (
                ("PAYGATE_API_URL", ""),
                ("PAYGATE_CHECKOUT_DOMAIN", "https://pay.ovaraplus.com/path"),
                ("PAYGATE_PAYOUT_ADDRESS", "bc1qlx8kvra7ynh9zf98xe8lvzp930lzglsmvhrk22"),
                ("PAYGATE_CALLBACK_BASE", ""),
                ("PAYGATE_CALLBACK_PUBLIC_KEY", ""),
            ):
                with self.subTest(field=field), mock.patch.object(app, field, value):
                    self.assertFalse(app.paygate_configured())

    def test_checkout_url_carries_domain_and_raw_address(self):
        plan = {"usd_amount": 24}
        wallet = {"address_in": "enc%2Faddr%3D%3D"}
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = json.dumps(wallet).encode()
        with mock.patch.multiple(
            app,
            PAYGATE_API_URL="https://api-x.paygate.to",
            PAYGATE_CHECKOUT_DOMAIN="pay.ovaraplus.com",
            PAYGATE_PAYOUT_ADDRESS="0xbb032ec32920593FBeD3d6D9C102d09f049830C4",
            PAYGATE_CALLBACK_BASE="https://ovaraplus.com/api/webhooks/paygate",
        ), mock.patch.object(app.urllib.request, "urlopen", return_value=response) as urlopen:
            address_in, checkout = app.create_paygate_checkout("order-123", plan, "a@b.test")
        requested = urlopen.call_args[0][0]
        self.assertIn("callback=https%3A%2F%2Fovaraplus.com%2Fapi%2Fwebhooks%2Fpaygate%3Forder%3Dorder-123", requested.full_url)
        self.assertEqual(requested.get_header("User-agent"), app.PAYGATE_USER_AGENT)
        self.assertEqual(address_in, "enc%2Faddr%3D%3D")
        self.assertTrue(checkout.startswith("https://pay.ovaraplus.com/pay.php?"))
        self.assertIn("amount=24.00", checkout)
        self.assertIn("domain=pay.ovaraplus.com", checkout)
        # PayGate already encodes address_in; re-encoding breaks its provider links.
        self.assertIn("address=enc%2Faddr%3D%3D&", checkout)


if __name__ == "__main__":
    unittest.main()
