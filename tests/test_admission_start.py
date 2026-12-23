from pathlib import Path
import tempfile
import unittest

import store
import views
from test_demo import PROOF, approval_form, report_form, reservation_form


class AdmissionStartTests(unittest.TestCase):
    def test_early_entry_and_check_in_start_boundary(self):
        now = store.parse_time("2026-12-23T14:00")
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "test.sqlite3"
            store.setup(database)
            with store.transaction(database) as db:
                identifier = store.reserve(db, reservation_form(now), now)
                payment = store.payments(db, identifier)[0]["id"]
                store.report_transfer(db, identifier, payment, report_form(now), PROOF, now)
                store.approve(db, identifier, payment, approval_form("SYNTHETIC-ENTRY"), now)
                booking = store.get_booking(db, identifier)
                start = booking["starts"]
                pin = db.execute("SELECT pin FROM admission WHERE booking_id=?", (identifier,)).fetchone()[0]
                path = f"/booking/{identifier}"

                early_page = views.booking_page(db, booking, start - 1)
                self.assertIsNotNone(store.access_code(db, booking, start - 1)[0])
                self.assertIn(f'action="{path}/attendance"', early_page)
                self.assertIn(pin, early_page)
                self.assertNotIn(f'action="{path}/ticket"', early_page)
                self.assertNotIn(f'action="{path}/checkout"', early_page)
                with self.assertRaises(ValueError):
                    store.check_in_ticket(db, identifier, pin, start - 1)
                with self.assertRaises(ValueError):
                    store.checkout(db, identifier, start - 1)

                early_version = store.order_version(db, booking, start - 1)
                self.assertNotEqual(early_version, store.order_version(db, booking, start))
                active_page = views.booking_page(db, booking, start)
                self.assertIn(f'action="{path}/ticket"', active_page)
                self.assertIn(f'action="{path}/checkout"', active_page)
                store.check_in_ticket(db, identifier, pin, start)
                store.checkout(db, identifier, start)
                departed = store.get_booking(db, identifier)
                self.assertIsNone(store.access_code(db, departed, start)[0])
                departed_page = views.booking_page(db, departed, start)
                self.assertNotIn(f'action="{path}/ticket"', departed_page)
                self.assertNotIn(f'action="{path}/checkout"', departed_page)
