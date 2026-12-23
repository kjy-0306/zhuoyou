from pathlib import Path
import tempfile
import unittest

import store
import views
from test_demo import PROOF, approval_form, report_form, reservation_form


class LateReceiptTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "late_receipts.sqlite3"
        self.now = store.parse_time("2027-01-05T10:00")
        store.setup(self.database)

    def reserve(self, db):
        form = reservation_form(self.now)
        form["start"] = "2027-01-05T11:00"
        return store.reserve(db, form, self.now)

    def test_late_initial_receipt_cannot_reactivate_released_table(self):
        with store.transaction(self.database) as db:
            identifier = self.reserve(db)
            booking = store.get_booking(db, identifier)
            payment = store.payments(db, identifier)[0]
            deadline = payment["expires"]
            with self.assertRaises(ValueError):
                store.report_transfer(db, identifier, payment["id"], report_form(self.now), PROOF, self.now, late=True)
            later = deadline + 1
            next_order = store.reserve(db, reservation_form(later) | {"start": "2027-01-05T11:00"}, later)
            with self.assertRaises(ValueError):
                store.report_transfer(db, identifier, payment["id"], report_form(self.now), PROOF, later)
            store.report_transfer(db, identifier, payment["id"], report_form(self.now), PROOF, later, late=True)
            booking = store.get_booking(db, identifier)
            self.assertEqual((booking["state"], booking["expires"]), ("held", deadline))
            self.assertEqual(store.get_payment(db, identifier, payment["id"])["status"], "late_review")
            self.assertEqual(store.get_booking(db, next_order)["state"], "held")
            self.assertNotIn('class="bank-card"', views.booking_page(db, booking, later))
            self.assertIn("逾期匯款待核對", views.admin_dashboard(db, "test-token", later, "review") + views.admin_booking(db, booking, "test-token", later))
            self.assertNotIn(f'/approve/{payment["id"]}', views.admin_booking(db, booking, "test-token", later))
            with self.assertRaises(ValueError):
                store.approve(db, identifier, payment["id"], approval_form("LATE-1"), later)
            store.reject(db, identifier, payment["id"], "尚未查到入帳", later)
            self.assertEqual(store.get_booking(db, identifier)["expires"], deadline)
            self.assertEqual(store.get_payment(db, identifier, payment["id"])["expires"], deadline)
            store.report_transfer(db, identifier, payment["id"], report_form(self.now), PROOF, later, late=True)
            store.record_payment_exception(db, identifier, payment["id"], {
                "amount": "200", "bank_ref": "LATE-1", "reason": "已核對逾期入帳", "checked": "yes"
            }, later)
            self.assertEqual(store.exception_totals(db, identifier), (200, 0))
            self.assertEqual(store.get_payment(db, identifier, payment["id"])["status"], "exception")
            self.assertEqual(db.execute("SELECT count(*) FROM admission WHERE booking_id=?", (identifier,)).fetchone()[0], 0)
            self.assertEqual(store.get_booking(db, next_order)["state"], "held")

    def test_late_additional_receipt_does_not_increase_paid_guests(self):
        with store.transaction(self.database) as db:
            identifier = self.reserve(db)
            initial = store.payments(db, identifier)[0]
            store.report_transfer(db, identifier, initial["id"], report_form(self.now), PROOF, self.now)
            store.approve(db, identifier, initial["id"], approval_form("INITIAL-1"), self.now)
            store.add_guests(db, identifier, 1, self.now)
            extra = next(p for p in store.payments(db, identifier) if p["kind"] == "extra")
            later = extra["expires"] + 1
            store.report_transfer(db, identifier, extra["id"], report_form(self.now, 100), PROOF, later, late=True)
            with self.assertRaises(ValueError):
                store.approve(db, identifier, extra["id"], approval_form("LATE-EXTRA", 100), later)
            with self.assertRaises(ValueError):
                store.add_guests(db, identifier, 1, later)
            self.assertEqual(store.get_booking(db, identifier)["guests"], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM admission WHERE booking_id=?", (identifier,)).fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
