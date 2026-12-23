from pathlib import Path
import tempfile
import unittest

import store
import views
from test_demo import PROOF, approval_form, report_form, reservation_form


class CheckoutAfterReservationTests(unittest.TestCase):
    def test_paid_guest_can_report_departure_after_end(self):
        now = store.parse_time("2026-12-23T14:00")
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "test.sqlite3"
            store.setup(database)
            with store.transaction(database) as db:
                identifier = store.reserve(db, reservation_form(now), now)
                payment = store.payments(db, identifier)[0]["id"]
                store.report_transfer(db, identifier, payment, report_form(now), PROOF, now)
                store.approve(db, identifier, payment, approval_form("SYNTHETIC-CHECKOUT"), now)
                booking = store.get_booking(db, identifier)
                path = f"/booking/{identifier}"
                end = booking["ends"]
                self.assertIn(f'action="{path}/checkout"', views.booking_page(db, booking, end - 1))

                for timestamp in (end, end + 600):
                    with self.subTest(timestamp=timestamp):
                        page = views.booking_page(db, booking, timestamp)
                        self.assertIn(f'action="{path}/checkout"', page)
                        self.assertNotIn(f'action="{path}/ticket"', page)
                        self.assertNotIn(f'action="{path}/attendance"', page)
                        self.assertNotIn(f'action="{path}/extra"', page)
                        self.assertIsNone(store.access_code(db, booking, timestamp)[0])

                store.checkout(db, identifier, end + 600)
                departed = store.get_booking(db, identifier)
                self.assertEqual(departed["checked_out"], end + 600)
                page = views.booking_page(db, departed, end + 600)
                self.assertNotIn(f'action="{path}/checkout"', page)
                self.assertIn("已回報離場", page)
                self.assertIn(store.taipei_time(end + 600), page)
                self.assertIsNone(store.access_code(db, departed, end + 600)[0])

    def test_unpaid_and_cancelled_orders_have_no_late_checkout_form(self):
        now = store.parse_time("2026-12-23T14:00")
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "test.sqlite3"
            store.setup(database)
            with store.transaction(database) as db:
                identifier = store.reserve(db, reservation_form(now), now)
                booking = store.get_booking(db, identifier)
                path = f'/booking/{identifier}/checkout'
                end = booking["ends"]
                self.assertNotIn(f'action="{path}"', views.booking_page(db, booking, end))
                store.cancel(db, identifier, now)
                cancelled = store.get_booking(db, identifier)
                self.assertNotIn(f'action="{path}"', views.booking_page(db, cancelled, end))
