from pathlib import Path
import tempfile
import unittest

import store
import views
from test_demo import PROOF, approval_form, report_form, reservation_form


class OrderVersionTests(unittest.TestCase):
    def test_individual_check_in_updates_other_customer_order_pages(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "test.sqlite3"
            store.setup(database)
            now = store.parse_time("2026-12-23T10:00")
            with store.transaction(database) as db:
                identifier = store.reserve(db, reservation_form(now), now)
                payment_id = store.payments(db, identifier)[0]["id"]
                store.report_transfer(db, identifier, payment_id, report_form(now), PROOF, now)
                store.approve(db, identifier, payment_id, approval_form("TEST-CHECKIN"), now)
                booking = store.get_booking(db, identifier)
                arrival = booking["starts"]
                pins = [row["pin"] for row in db.execute(
                    "SELECT pin FROM admission WHERE booking_id=? ORDER BY rowid", (identifier,))]

                initial = store.order_version(db, booking, arrival)
                self.assertEqual(initial, store.order_version(db, booking, arrival))
                store.check_in_ticket(db, identifier, pins[0], arrival)
                first_check_in = store.order_version(db, booking, arrival)
                self.assertNotEqual(initial, first_check_in)
                page = views.booking_page(db, booking, arrival)
                self.assertIn(f'data-order-version="{first_check_in}"', page)
                self.assertIn("已報到", page)

                with self.assertRaises(ValueError):
                    store.check_in_ticket(db, identifier, pins[0], arrival)
                self.assertEqual(first_check_in, store.order_version(db, booking, arrival))

                store.check_in_ticket(db, identifier, pins[1], arrival)
                self.assertNotEqual(first_check_in, store.order_version(db, booking, arrival))
