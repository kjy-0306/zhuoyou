from pathlib import Path
import tempfile
import unittest

import store
import views
from test_demo import PROOF, approval_form, report_form, reservation_form


class LatePaymentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "test.sqlite3"
        self.now = store.parse_time("2026-12-23T10:00")
        store.setup(self.database)

    def test_initial_payment_reported_on_time_can_be_confirmed_after_session_ends(self):
        with store.transaction(self.database) as db:
            identifier = store.reserve(db, reservation_form(self.now), self.now)
            payment = store.payments(db, identifier)[0]["id"]
            store.report_transfer(db, identifier, payment, report_form(self.now), PROOF, self.now)
            booking = store.get_booking(db, identifier)
            after_end = booking["ends"] + 1
            admin = views.admin_booking(db, booking, "synthetic-csrf", after_end)
            self.assertIn("確認已收款（預約已結束）", admin)
            store.approve(db, identifier, payment, approval_form("LATE-INITIAL"), after_end)
            self.assertEqual(store.get_payment(db, identifier, payment)["status"], "confirmed")
            updated = store.get_booking(db, identifier)
            self.assertEqual(updated["state"], "paid")
            self.assertIsNone(store.access_code(db, updated, after_end)[0])
            self.assertEqual(db.execute("SELECT count(*) FROM admission WHERE booking_id=?", (identifier,)).fetchone()[0], 0)

    def test_checkout_hides_receiving_account_and_allows_only_previous_transfer_report(self):
        with store.transaction(self.database) as db:
            identifier = store.reserve(db, reservation_form(self.now), self.now)
            initial = store.payments(db, identifier)[0]["id"]
            store.report_transfer(db, identifier, initial, report_form(self.now), PROOF, self.now)
            store.approve(db, identifier, initial, approval_form("INITIAL-PAID"), self.now)
            starts = store.get_booking(db, identifier)["starts"]
            store.add_guests(db, identifier, 1, starts + 120)
            extra = next(p["id"] for p in store.payments(db, identifier) if p["kind"] == "extra")
            checked_out = starts + 300
            store.checkout(db, identifier, checked_out)
            booking = store.get_booking(db, identifier)
            now = checked_out + 120
            customer = views.booking_page(db, booking, now)
            self.assertNotIn("匯款資訊（測試）", customer)
            self.assertIn("請勿再次匯款", customer)
            self.assertNotIn('class="access-number"', customer)
            with self.assertRaises(ValueError):
                store.report_transfer(db, identifier, extra, report_form(now, 100), PROOF, now)
            before_checkout = starts + 180
            store.report_transfer(db, identifier, extra, report_form(before_checkout, 100), PROOF, now)
            store.approve(db, identifier, extra, approval_form("LATE-EXTRA", 100), booking["ends"] + 60)
            updated = store.get_booking(db, identifier)
            self.assertEqual(updated["guests"], 3)
            self.assertEqual(updated["amount"], 300)
            self.assertEqual(updated["checked_out"], checked_out)
            self.assertIsNone(store.access_code(db, updated, now)[0])
            self.assertEqual(db.execute("SELECT count(*) FROM admission WHERE booking_id=?", (identifier,)).fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
