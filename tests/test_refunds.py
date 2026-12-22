from datetime import datetime
from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from pathlib import Path
import re
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, urlopen

import demo
import store
import views
from test_demo import approval_form, PROOF, report_form, reservation_form


class RefundTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "test.sqlite3"
        self.now = int(datetime.now(store.TAIPEI).timestamp())
        store.setup(self.database)

    def pay(self, db, booking_id, payment, amount, reference):
        store.report_transfer(db, booking_id, payment, report_form(self.now, amount), PROOF, self.now)
        store.approve(db, booking_id, payment, approval_form(reference, amount), self.now)

    def paid_booking(self, db, desk=1):
        booking_id = store.reserve(db, reservation_form(self.now, desk), self.now)
        payment = store.payments(db, booking_id)[0]["id"]
        self.pay(db, booking_id, payment, 200, f"INCOMING-{desk}")
        return booking_id, payment

    def refund_form(self, amount, reference):
        return {"amount": str(amount), "bank_ref": reference, "reason": "Synthetic cancellation refund", "checked": "yes"}

    def test_cancelled_order_refunds_have_a_payment_limit_and_unique_reference(self):
        with store.transaction(self.database) as db:
            booking_id, payment = self.paid_booking(db)
            with self.assertRaises(ValueError):
                store.record_refund(db, booking_id, payment, self.refund_form(100, "REF-1"), self.now)
            store.add_guests(db, booking_id, 1, self.now)
            extra = next(p["id"] for p in store.payments(db, booking_id) if p["kind"] == "extra")
            self.pay(db, booking_id, extra, 100, "INCOMING-EXTRA")
            with self.assertRaises(ValueError):
                store.cancel(db, booking_id, self.now)
            store.cancel(db, booking_id, self.now, admin=True, reason="Test cancellation")
            booking = store.get_booking(db, booking_id)
            self.assertIsNone(store.access_code(db, booking, self.now)[0])
            original_version = store.order_version(db, booking, self.now)
            form = self.refund_form(100, "REF-1")
            refund_id = store.record_refund(db, booking_id, payment, form, self.now)
            self.assertEqual(refund_id, store.record_refund(db, booking_id, payment, form, self.now))
            with self.assertRaises(ValueError):
                store.record_refund(db, booking_id, extra, form, self.now)
            with self.assertRaises(ValueError):
                store.record_refund(db, booking_id, payment, self.refund_form(101, "REF-2"), self.now)
            self.assertEqual(store.refund_total(db, booking_id), 100)
            self.assertNotEqual(store.order_version(db, booking, self.now), original_version)
            store.record_refund(db, booking_id, payment, self.refund_form(100, "REF-2"), self.now)
            store.record_refund(db, booking_id, extra, self.refund_form(100, "REF-3"), self.now)
            self.assertEqual(store.refund_total(db, booking_id), 300)
            self.assertEqual(len(store.refund_records(db, booking_id)), 3)
            self.assertEqual(sum(p["verified_amount"] for p in store.payments(db, booking_id)), 300)
            with self.assertRaises(ValueError):
                store.record_refund(db, booking_id, payment, self.refund_form(1, "REF-4"), self.now)
            available = store.availability(db, store.settings(db), booking["starts"], 2, 2, self.now)
            self.assertTrue(available[0]["available"])

    def test_unconfirmed_payment_and_inactive_mode_cannot_be_refunded(self):
        with store.transaction(self.database) as db:
            booking_id = store.reserve(db, reservation_form(self.now), self.now)
            payment = store.payments(db, booking_id)[0]["id"]
            store.cancel(db, booking_id, self.now)
            with self.assertRaises(ValueError):
                store.record_refund(db, booking_id, payment, self.refund_form(20, "REF-5"), self.now)
            paid_id, paid_payment = self.paid_booking(db)
            store.cancel(db, paid_id, self.now, admin=True, reason="Test cancellation")
            store.save_settings(db, store.DEFAULTS | {"mode": "live", "bank_name": "Test bank",
                "bank_code": "999", "bank_account": "000000000000", "bank_holder": "Test holder"})
            with self.assertRaises(ValueError):
                store.record_refund(db, paid_id, paid_payment, self.refund_form(100, "REF-6"), self.now)
            self.assertEqual(store.refund_total(db, paid_id), 0)

    def test_reconciliation_uses_record_dates_and_isolates_modes(self):
        self.now = store.parse_time("2026-12-23T10:00")
        day_start = store.parse_time("2026-12-23T00:00")
        with store.transaction(self.database) as db:
            booking_id, payment = self.paid_booking(db)
            store.cancel(db, booking_id, self.now, admin=True, reason="Test cancellation")
            store.record_refund(db, booking_id, payment, self.refund_form(100, "DAY-ONE"), self.now)
            store.record_refund(db, booking_id, payment, self.refund_form(50, "DAY-TWO"), self.now+86400)
            store.save_settings(db, store.DEFAULTS | {"mode":"live", "bank_name":"Test bank", "bank_code":"999",
                "bank_account":"000000000000", "bank_holder":"Test holder"})
            live, _ = self.paid_booking(db)
            first_day = store.reconciliation_records(db, "test", day_start)
            second_day = store.reconciliation_records(db, "test", day_start+86400)
            self.assertEqual(sum(row["amount"] for row in first_day), 100)
            self.assertEqual(sum(row["amount"] for row in second_day), -50)
            self.assertEqual([row["booking_id"] for row in store.reconciliation_records(db, "live", day_start)], [live])
            page = views.admin_reconciliation(db, self.now, "2026-12-23", "test")
            self.assertIn("DAY-ONE", page)
            self.assertNotIn("DAY-TWO", page)
            self.assertNotIn(live, page)

    def test_exception_receipt_reserves_reference_without_opening_admission(self):
        with store.transaction(self.database) as db:
            identifier = store.reserve(db, reservation_form(self.now), self.now)
            payment = store.payments(db, identifier)[0]["id"]
            store.report_transfer(db, identifier, payment, report_form(self.now, 150), PROOF, self.now)
            version = store.order_version(db, store.get_booking(db, identifier), self.now)
            form = self.refund_form(150, "EXCEPTION-IN")
            with self.assertRaises(ValueError):
                store.record_payment_exception(db, identifier, payment, self.refund_form(150, "SIMULATED:TEST"), self.now)
            deposit = store.record_payment_exception(db, identifier, payment, form, self.now)
            self.assertEqual(deposit, store.record_payment_exception(db, identifier, payment, form, self.now))
            booking = store.get_booking(db, identifier)
            self.assertEqual(store.get_payment(db, identifier, payment)["status"], "exception")
            self.assertIsNone(store.access_code(db, booking, self.now)[0])
            self.assertNotEqual(version, store.order_version(db, booking, self.now))
            customer = views.booking_page(db, booking, self.now)
            self.assertIn("款項待處理", customer)
            self.assertNotIn("EXCEPTION-IN", customer)
            self.assertNotIn("匯款資訊（測試）", customer)
            other = store.reserve(db, reservation_form(self.now, desk=2), self.now)
            other_payment = store.payments(db, other)[0]["id"]
            store.report_transfer(db, other, other_payment, report_form(self.now), PROOF, self.now)
            with self.assertRaises(ValueError):
                store.approve(db, other, other_payment, approval_form("EXCEPTION-IN"), self.now)
            with self.assertRaises(ValueError):
                store.approve(db, identifier, payment, approval_form("ANOTHER-IN"), self.now)
            self.assertEqual(db.execute("SELECT count(*) FROM admission").fetchone()[0], 0)
            refund = self.refund_form(100, "EXCEPTION-OUT")
            refund_id = store.record_exception_refund(db, identifier, deposit, refund, self.now)
            self.assertEqual(refund_id, store.record_exception_refund(db, identifier, deposit, refund, self.now))
            with self.assertRaises(ValueError):
                store.record_exception_refund(db, identifier, deposit, self.refund_form(51, "OVER-REFUND"), self.now)
            self.assertEqual(store.pending_payment_exceptions(db, "test")[0]["remaining"], 50)
            store.record_exception_refund(db, identifier, deposit, self.refund_form(50, "EXCEPTION-OUT-2"), self.now)
            self.assertEqual(store.exception_totals(db, identifier), (150, 150))
            self.assertEqual(store.pending_payment_exceptions(db, "test"), [])
            self.assertIsNone(store.access_code(db, store.get_booking(db, identifier), self.now)[0])
            store.approve(db, other, other_payment, approval_form("OTHER-INCOMING"), self.now)
            store.cancel(db, other, self.now, admin=True, reason="Synthetic cancellation")
            with self.assertRaises(ValueError):
                store.record_refund(db, other, other_payment, self.refund_form(100, "EXCEPTION-OUT"), self.now)

    def test_late_exception_cannot_revive_expired_hold_or_create_an_extra_ticket(self):
        with store.transaction(self.database) as db:
            form = reservation_form(self.now) | {"start": store.taipei_time(self.now+7200, "%Y-%m-%dT%H:%M")}
            expired = store.reserve(db, form, self.now)
            payment = store.payments(db, expired)[0]["id"]
            late = self.now + 1801
            replacement = store.reserve(db, form, late)
            store.record_payment_exception(db, expired, payment, self.refund_form(200, "LATE-IN"), late)
            self.assertEqual(store.get_booking(db, expired)["state"], "held")
            self.assertLess(store.get_booking(db, expired)["expires"], late)
            self.assertEqual(store.get_booking(db, replacement)["state"], "held")
            booking_id, _ = self.paid_booking(db, desk=2)
            store.add_guests(db, booking_id, 1, self.now)
            extra = next(row["id"] for row in store.payments(db, booking_id) if row["kind"] == "extra")
            deposit = store.record_payment_exception(db, booking_id, extra, self.refund_form(50, "EXTRA-IN"), self.now)
            with self.assertRaises(ValueError):
                store.add_guests(db, booking_id, 1, self.now)
            store.record_exception_refund(db, booking_id, deposit, self.refund_form(50, "EXTRA-OUT"), self.now)
            self.assertEqual(store.get_payment(db, booking_id, extra)["status"], "cancelled")
            self.assertEqual(store.get_booking(db, booking_id)["guests"], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM admission WHERE booking_id=?", (booking_id,)).fetchone()[0], 2)
            store.add_guests(db, booking_id, 1, self.now)

    def test_http_refund_requires_admin_csrf_and_hides_private_reference(self):
        with store.transaction(self.database) as db:
            booking_id, payment = self.paid_booking(db)
            store.cancel(db, booking_id, self.now, admin=True, reason="Test cancellation")
            store.create_admin(db, "synthetic-test-password")
        patcher = patch.object(demo, "DATABASE", self.database)
        patcher.start()
        self.addCleanup(patcher.stop)
        server = ThreadingHTTPServer(("127.0.0.1", 0), demo.Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        owner = build_opener(HTTPCookieProcessor(CookieJar()))
        admin_url = f"{base}/admin/booking/{booking_id}"
        refund_url = f"{admin_url}/refund/{payment}"
        form = self.refund_form(150, "PRIVATE-REFUND-ID")
        with self.assertRaises(HTTPError) as unauthorized:
            urlopen(refund_url, data=urlencode(form).encode(), timeout=5)
        unauthorized.exception.close()
        with owner.open(base + "/admin/login", data=urlencode({"password": "synthetic-test-password"}).encode(), timeout=5):
            pass
        with owner.open(admin_url, timeout=5) as page:
            body = page.read().decode()
            csrf = re.search(r'name="csrf" value="([^"]+)"', body)[1]
            self.assertIn("記錄退款", body)
        with self.assertRaises(HTTPError) as invalid_csrf:
            owner.open(refund_url, data=urlencode(form).encode(), timeout=5)
        invalid_csrf.exception.close()
        with owner.open(refund_url, data=urlencode(form | {"csrf": csrf}).encode(), timeout=5) as page:
            body = page.read().decode()
            self.assertIn("PRIVATE-REFUND-ID", body)
            self.assertIn("NT$ 150", body)
        with store.transaction(self.database) as db:
            refund_day = store.taipei_time(store.refund_records(db, booking_id)[0]["recorded_at"], "%Y-%m-%d")
        with owner.open(base + f"/admin/reconciliation?day={refund_day}", timeout=5) as page:
            body = page.read().decode()
            self.assertIn("PRIVATE-REFUND-ID", body)
            self.assertIn("NT$ 150", body)
        exception = self.refund_form(50, "PRIVATE-EXCEPTION") | {"csrf":csrf}
        with owner.open(admin_url+f"/exception/{payment}", data=urlencode(exception).encode(), timeout=5) as page:
            body = page.read().decode()
            self.assertIn("PRIVATE-EXCEPTION", body)
            exception_refund = re.search(r'action="(/admin/booking/[^/]+/exception-refund/[a-f0-9]+)"', body)[1]
        with owner.open(base+exception_refund, data=urlencode(self.refund_form(50, "PRIVATE-EXCEPTION-REFUND") | {"csrf":csrf}).encode(), timeout=5) as page:
            self.assertIn("PRIVATE-EXCEPTION-REFUND", page.read().decode())
        with urlopen(f"{base}/booking/{booking_id}", timeout=5) as page:
            body = page.read().decode()
            self.assertIn("店方已記錄退款", body)
            self.assertIn("NT$ 150", body)
            self.assertNotIn("PRIVATE-REFUND-ID", body)
            self.assertNotIn("PRIVATE-EXCEPTION", body)
            self.assertNotIn('class="access-number"', body)


if __name__ == "__main__":
    unittest.main()
