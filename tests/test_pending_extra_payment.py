from pathlib import Path
import tempfile
import unittest

import store
import views
from test_demo import PROOF, approval_form, report_form, reservation_form


class PendingExtraPaymentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "test.sqlite3"
        self.now = store.parse_time("2026-12-23T12:00")
        store.setup(self.database)

    def make_paid_booking(self, db):
        identifier = store.reserve(db, reservation_form(self.now), self.now)
        payment = store.payments(db, identifier)[0]["id"]
        store.report_transfer(db, identifier, payment, report_form(self.now), PROOF, self.now)
        store.approve(db, identifier, payment, approval_form("TEST-INITIAL"), self.now)
        return identifier

    def assert_extra_form(self, db, identifier, now, available):
        page = views.booking_page(db, store.get_booking(db, identifier), now)
        self.assertEqual(f'action="/booking/{identifier}/extra"' in page, available)
        self.assertEqual("已有追加付款單待處理" in page, not available)

    def test_pending_extra_hides_creation_until_expiry_or_confirmation(self):
        with store.transaction(self.database) as db:
            identifier = self.make_paid_booking(db)
            self.assert_extra_form(db, identifier, self.now, True)
            store.add_guests(db, identifier, 1, self.now)
            first = next(p for p in store.payments(db, identifier) if p["kind"] == "extra")
            self.assert_extra_form(db, identifier, self.now, False)
            with self.assertRaisesRegex(ValueError, "請先處理目前追加的付款單"):
                store.add_guests(db, identifier, 1, self.now)

            expired = first["expires"]
            self.assert_extra_form(db, identifier, expired, True)
            store.add_guests(db, identifier, 1, expired)
            second = next(p for p in store.payments(db, identifier)
                          if p["kind"] == "extra" and p["id"] != first["id"])
            store.report_transfer(db, identifier, second["id"], report_form(expired, 100), PROOF, expired)
            self.assert_extra_form(db, identifier, second["expires"], False)
            store.reject(db, identifier, second["id"], "測試核對未通過", expired)
            self.assert_extra_form(db, identifier, expired, False)
            store.report_transfer(db, identifier, second["id"], report_form(expired, 100), PROOF, expired)
            store.approve(db, identifier, second["id"], approval_form("TEST-EXTRA", 100), expired)
            self.assert_extra_form(db, identifier, expired, True)


if __name__ == "__main__":
    unittest.main()
