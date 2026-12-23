from datetime import datetime
from html import unescape
from pathlib import Path
import re
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

import store
import views
from test_demo import PROOF, approval_form, report_form, reservation_form


class NextSlotTests(unittest.TestCase):
    def test_paid_order_suggests_same_table_and_end_time_without_customer_data(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "next_slot.sqlite3"
            now = int(datetime.now(store.TAIPEI).timestamp())
            store.setup(database)
            with store.transaction(database) as db:
                identifier = store.reserve(db, reservation_form(now), now)
                booking = store.get_booking(db, identifier)
                self.assertNotIn("查看下一時段", views.booking_page(db, booking, now))
                payment = store.payments(db, identifier)[0]
                store.report_transfer(db, identifier, payment["id"], report_form(now), PROOF, now)
                store.approve(db, identifier, payment["id"], approval_form("TEST-NEXT-SLOT"), now)
                booking = store.get_booking(db, identifier)
                page = views.booking_page(db, booking, now)
                link = urlsplit(unescape(re.search(r'href="([^"]+)">查看下一時段', page)[1]))
                self.assertEqual(link.path, "/")
                self.assertEqual(link.fragment, "booking")
                self.assertEqual(parse_qs(link.query), {
                    "next_start": [store.taipei_time(booking["ends"], "%Y-%m-%dT%H:%M")],
                    "next_guests": [str(booking["guests"])],
                    "next_desk": [str(booking["desk"])],
                })
                self.assertNotIn("查看下一時段", views.booking_page(db, booking, booking["ends"]))
                store.checkout(db, identifier, booking["starts"])
                booking = store.get_booking(db, identifier)
                self.assertNotIn("查看下一時段", views.booking_page(db, booking, booking["starts"]))


if __name__ == "__main__":
    unittest.main()
