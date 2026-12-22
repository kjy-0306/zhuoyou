from pathlib import Path
import json
import os
import tempfile
from http.server import ThreadingHTTPServer
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import demo
import payment_simulator
import store
import views
from test_demo import reservation_form


KEY = b"fixture-only-not-a-real-payment-credential"


class PaymentSimulatorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "test.sqlite3"
        store.setup(self.database)
        self.now = store.parse_time("2026-12-23T10:00")

    def reserve(self, db, desk=1):
        booking_id = store.reserve(db, reservation_form(self.now, desk=desk), self.now)
        return booking_id, store.payments(db, booking_id)[0]

    def signed(self, payment, **changes):
        payload = payment_simulator.notification(payment, KEY) | changes
        return payload | {"signature": payment_simulator.sign(payload, KEY)}

    def admission_count(self, db, booking_id):
        return db.execute("SELECT COUNT(*) FROM admission WHERE booking_id=?", (booking_id,)).fetchone()[0]

    def test_verified_notification_updates_booking_once(self):
        with store.transaction(self.database) as db:
            booking_id, payment = self.reserve(db)
            booking = store.get_booking(db, booking_id)
            page = views.booking_page(db, booking, self.now)
            self.assertIn(store.test_virtual_account(payment["id"]), page)
            self.assertIn("無法實際匯款", page)
            self.assertIsNone(store.access_code(db, booking, self.now)[0])
            notice = self.signed(payment)
            before = store.order_version(db, booking, self.now)
            self.assertTrue(payment_simulator.receive(db, notice, KEY, self.now))
            updated = store.get_booking(db, booking_id)
            self.assertEqual(updated["state"], "paid")
            self.assertEqual(self.admission_count(db, booking_id), 2)
            self.assertNotEqual(before, store.order_version(db, updated, self.now))
            self.assertIsNotNone(store.access_code(db, updated, self.now)[0])
            self.assertFalse(payment_simulator.receive(db, notice, KEY, self.now))
            self.assertEqual(self.admission_count(db, booking_id), 2)

            store.add_guests(db, booking_id, 1, self.now)
            extra = next(p for p in store.payments(db, booking_id) if p["kind"] == "extra")
            self.assertEqual(extra["amount"], 100)
            self.assertTrue(payment_simulator.receive(db, self.signed(extra), KEY, self.now))
            self.assertEqual(store.get_booking(db, booking_id)["guests"], 3)
            self.assertEqual(self.admission_count(db, booking_id), 3)
            self.assertFalse(payment_simulator.receive(db, self.signed(extra), KEY, self.now))
            self.assertEqual(store.get_booking(db, booking_id)["guests"], 3)

    def test_tampering_wrong_amount_account_status_and_duplicate_reference(self):
        with store.transaction(self.database) as db:
            booking_id, payment = self.reserve(db)
            valid = self.signed(payment)
            bad = [valid | {"amount": "1"}, self.signed(payment, amount="1"),
                   self.signed(payment, virtual_account="TEST-WRONG"), self.signed(payment, status="failed")]
            for notice in bad:
                with self.subTest(notice=notice["status"], amount=notice["amount"]):
                    with self.assertRaises(ValueError):
                        payment_simulator.receive(db, notice, KEY, self.now)
                    self.assertEqual(store.get_booking(db, booking_id)["state"], "held")
                    self.assertEqual(self.admission_count(db, booking_id), 0)
            payment_simulator.receive(db, valid, KEY, self.now)
            second, pending = self.reserve(db, desk=2)
            with self.assertRaises(ValueError):
                payment_simulator.receive(db, self.signed(pending, reference=valid["reference"]), KEY, self.now)
            self.assertEqual(store.get_booking(db, second)["state"], "held")
            self.assertEqual(self.admission_count(db, second), 0)

    def test_expired_cancelled_and_live_orders_cannot_be_simulated(self):
        with store.transaction(self.database) as db:
            booking_id, payment = self.reserve(db)
            with self.assertRaises(ValueError):
                payment_simulator.receive(db, self.signed(payment), KEY, payment["expires"])
            store.cancel(db, booking_id, self.now)
            with self.assertRaises(ValueError):
                payment_simulator.receive(db, self.signed(payment), KEY, self.now)
            live = store.DEFAULTS | {"mode": "live", "bank_name": "測試銀行", "bank_code": "999",
                                     "bank_account": "000000000000", "bank_holder": "測試戶名"}
            store.save_settings(db, live)
            booking_id, payment = self.reserve(db)
            with self.assertRaises(ValueError):
                payment_simulator.receive(db, self.signed(payment), KEY, self.now)
            store.save_settings(db, store.DEFAULTS)
            with self.assertRaises(ValueError):
                payment_simulator.receive(db, self.signed(payment), KEY, self.now)
            self.assertEqual(store.get_booking(db, booking_id)["state"], "held")
            self.assertEqual(self.admission_count(db, booking_id), 0)

    def test_signed_http_callback_uses_opt_in_secret(self):
        with store.transaction(self.database) as db:
            self.now = int(demo.datetime.now(store.TAIPEI).timestamp())
            booking_id, payment = self.reserve(db)
        patcher = patch.object(demo, "DATABASE", self.database)
        patcher.start()
        self.addCleanup(patcher.stop)
        server = ThreadingHTTPServer(("127.0.0.1", 0), demo.Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/api/test-payment-notification"
        body = urlencode(self.signed(payment)).encode()
        with patch.dict(os.environ, {"ZHUOYOU_TEST_PAYMENT_SECRET": ""}):
            with self.assertRaises(HTTPError) as disabled:
                urlopen(url, data=body, timeout=5)
            self.assertEqual(disabled.exception.code, 404)
            disabled.exception.close()
        with patch.dict(os.environ, {"ZHUOYOU_TEST_PAYMENT_SECRET": KEY.decode()}):
            with urlopen(url, data=body, timeout=5) as response:
                self.assertTrue(json.load(response)["updated"])
            with urlopen(url, data=body, timeout=5) as response:
                self.assertFalse(json.load(response)["updated"])
        with store.transaction(self.database) as db:
            self.assertEqual(self.admission_count(db, booking_id), 2)
