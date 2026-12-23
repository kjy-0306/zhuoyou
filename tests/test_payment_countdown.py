from datetime import datetime
from pathlib import Path
import tempfile
import unittest

import store
import views
from test_demo import PROOF, report_form, reservation_form


class PaymentCountdownTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "countdown.sqlite3"
        self.now = int(datetime.now(store.TAIPEI).timestamp())
        store.setup(self.database)

    def test_countdown_uses_server_deadline_and_stops_when_payment_is_reported(self):
        with store.transaction(self.database) as db:
            identifier = store.reserve(db, reservation_form(self.now), self.now)
            booking = store.get_booking(db, identifier)
            payment = store.payments(db, identifier)[0]
            deadline = payment["expires"]
            expected = {payment["id"]: deadline - self.now}
            self.assertEqual(store.payment_countdowns(db, booking, self.now), expected)
            body = views.booking_page(db, booking, self.now)
            self.assertIn(f'data-payment-id="{payment["id"]}"', body)
            self.assertIn(f'data-seconds="{deadline - self.now}"', body)

            self.assertEqual(store.payment_countdowns(db, booking, deadline), {})
            expired = views.booking_page(db, booking, deadline)
            self.assertNotIn('class="bank-card"', expired)
            self.assertNotIn('class="notice payment-countdown"', expired)
            self.assertIn("付款期限已過", expired)

            store.report_transfer(db, identifier, payment["id"], report_form(self.now), PROOF, self.now)
            booking = store.get_booking(db, identifier)
            self.assertEqual(store.payment_countdowns(db, booking, self.now), {})
            body = views.booking_page(db, booking, self.now)
            self.assertNotIn("付款回報剩餘時間", body)
            self.assertIn("店方核對中", body)

    def test_cancelled_order_has_no_countdown(self):
        with store.transaction(self.database) as db:
            identifier = store.reserve(db, reservation_form(self.now), self.now)
            store.cancel(db, identifier, self.now)
            booking = store.get_booking(db, identifier)
            self.assertEqual(store.payment_countdowns(db, booking, self.now), {})
            self.assertNotIn("付款回報剩餘時間", views.booking_page(db, booking, self.now))


if __name__ == "__main__":
    unittest.main()
