from pathlib import Path
import tempfile
import unittest

import store
import views
from test_demo import PROOF, approval_form, report_form, reservation_form


class AdminModeActionTests(unittest.TestCase):
    def test_live_payment_and_entry_code_are_protected_during_test_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "isolated.sqlite3"
            now = store.parse_time("2027-01-05T10:00")
            store.setup(database)
            live = store.DEFAULTS | {"mode": "live", "bank_name": "Synthetic bank",
                                     "bank_code": "999", "bank_account": "000000000000",
                                     "bank_holder": "Synthetic holder"}
            with store.transaction(database) as db:
                store.save_settings(db, live)
                identifier = store.reserve(db, reservation_form(now), now)
                payment = store.payments(db, identifier)[0]
                store.report_transfer(db, identifier, payment["id"], report_form(now), PROOF, now)
                store.set_daily_code(db, "2027-01-05", "live", "123456#")
                store.save_settings(db, store.DEFAULTS)
                store.set_daily_code(db, "2027-01-05", "test", "654321#")
                for action in (
                    lambda: store.approve(db, identifier, payment["id"], approval_form("MODE-TEST"), now),
                    lambda: store.reject(db, identifier, payment["id"], "synthetic", now),
                    lambda: store.cancel(db, identifier, now, admin=True, reason="synthetic"),
                    lambda: store.set_daily_code(db, "2027-01-05", "live", "888888#"),
                ):
                    with self.assertRaisesRegex(ValueError, "對應的營運模式"):
                        action()
                booking = store.get_booking(db, identifier)
                self.assertEqual(booking["state"], "review")
                self.assertEqual(store.get_payment(db, identifier, payment["id"])["status"], "review")
                self.assertEqual(db.execute("SELECT count(*) FROM admission WHERE booking_id=?", (identifier,)).fetchone()[0], 0)
                page = views.admin_booking(db, booking, "csrf", now)
                self.assertNotIn(f'/approve/{payment["id"]}', page)
                self.assertNotIn(f'/reject/{payment["id"]}', page)
                codes = views.admin_codes(db, "csrf", now)
                self.assertNotIn("123456#", codes)
                self.assertIn("654321#", codes)

                store.save_settings(db, live)
                store.approve(db, identifier, payment["id"], approval_form("LIVE-TEST"), now)
                booking = store.get_booking(db, identifier)
                start = booking["starts"]
                store.save_settings(db, store.DEFAULTS)
                with self.assertRaisesRegex(ValueError, "對應的營運模式"):
                    store.record_attendance(db, identifier, 1, "synthetic", start, observed=True)
                store.record_attendance(db, identifier, 2, "", start, observed=False)
                self.assertEqual(store.access_code(db, store.get_booking(db, identifier), start)[0], "123456#")


if __name__ == "__main__":
    unittest.main()
