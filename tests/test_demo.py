from contextlib import closing
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
import sqlite3
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import urlopen

import demo


class ReservationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        database = Path(self.directory.name) / "test.sqlite3"
        database_patch = patch.object(demo, "DATABASE", database)
        database_patch.start()
        self.addCleanup(database_patch.stop)
        demo.setup()
        self.now = 100000
        self.start = self.now + 3600

    def test_calculates_per_person_and_preserves_existing_quote(self):
        with demo.transaction() as db:
            booking_id = demo.reserve(db, 1, self.start, 2, self.now, guests=3)
            booking = db.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
            self.assertEqual(booking["amount"], demo.RATE_PER_PERSON * 3 * 2)
            self.assertEqual(booking["rate_per_person"], demo.RATE_PER_PERSON)
            with patch.object(demo, "RATE_PER_PERSON", demo.RATE_PER_PERSON + 10):
                demo.pay(db, booking, self.now)
                paid = db.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
                self.assertEqual(paid["amount"], booking["amount"])
                self.assertEqual(paid["state"], "paid")
            db.commit()

    def test_rejects_capacity_and_overlapping_reservations(self):
        with demo.transaction() as db:
            with self.assertRaises(ValueError):
                demo.reserve(db, 4, self.start, 2, self.now, guests=3)
            demo.reserve(db, 1, self.start, 2, self.now, guests=4)
            with self.assertRaises(ValueError):
                demo.reserve(db, 1, self.start + 1800, 2, self.now, guests=1)
            db.commit()

    def test_one_code_per_guest_and_only_one_entry(self):
        with demo.transaction() as db:
            booking_id = demo.reserve(db, 1, self.start, 1, self.now, guests=3)
            booking = db.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
            demo.pay(db, booking, self.now)
            tickets = db.execute("SELECT pin FROM admission WHERE booking_id=?", (booking_id,)).fetchall()
            self.assertEqual(len(tickets), 3)
            pin = tickets[0]["pin"]
            self.assertFalse(demo.door_allows(db, pin, self.now))
            self.assertTrue(demo.door_allows(db, pin, self.start))
            self.assertFalse(demo.door_allows(db, pin, self.start))
            self.assertFalse(demo.door_allows(db, tickets[1]["pin"], self.start + 3600))
            db.commit()

    def test_cancelling_releases_table_and_invalidates_tickets(self):
        with demo.transaction() as db:
            booking_id = demo.reserve(db, 1, self.start, 1, self.now, guests=2)
            booking = db.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
            demo.pay(db, booking, self.now)
            ticket = db.execute("SELECT pin FROM admission WHERE booking_id=?", (booking_id,)).fetchone()
            demo.cancel(db, booking, self.now)
            self.assertFalse(demo.door_allows(db, ticket["pin"], self.start))
            demo.reserve(db, 1, self.start, 1, self.now, guests=2)
            db.commit()

    def test_preserves_legacy_amount_after_schema_migration(self):
        legacy_db = Path(self.directory.name) / "legacy.sqlite3"
        with closing(sqlite3.connect(legacy_db)) as db, db:
            db.execute("""CREATE TABLE bookings (
                id TEXT PRIMARY KEY, desk INTEGER, starts INTEGER, ends INTEGER,
                amount INTEGER, expires INTEGER, state TEXT, pin TEXT, guests INTEGER)""")
            db.execute("INSERT INTO bookings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       ("legacy", 1, self.start, self.start + 3600, 200, self.now + 600, "paid", None, 2))
        with patch.object(demo, "DATABASE", legacy_db):
            demo.setup()
            with demo.transaction() as db:
                record = db.execute("SELECT * FROM bookings WHERE id='legacy'").fetchone()
                self.assertEqual(record["amount"], 200)
                self.assertIsNone(record["rate_per_person"])
                self.assertIn("原訂單金額", demo.Handler.booking_page(db, record, self.now))

    def test_http_booking_and_payment_flow(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), demo.Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"

        with urlopen(base, timeout=5) as page:
            self.assertIn('pattern="[0-9]{6}"', page.read().decode())
        with urlopen(base + "/assets/style.css", timeout=5) as asset:
            self.assertEqual(asset.status, 200)
        with urlopen(base + "/assets/booking.js", timeout=5) as asset:
            self.assertEqual(asset.status, 200)
        starts = (datetime.now(demo.TAIPEI) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
        form = urlencode({"desk": 1, "start": starts, "hours": 2, "guests": 3}).encode()
        with urlopen(base + "/reserve", data=form, timeout=5) as response:
            booking_url = response.url
            self.assertIn(f"NT$ {demo.RATE_PER_PERSON * 2 * 3:,}", response.read().decode())
        with urlopen(booking_url + "/pay", data=b"", timeout=5) as response:
            body = response.read().decode()
            self.assertIn("已模擬付款", body)
            self.assertEqual(body.count('class="ticket"'), 3)
        with urlopen(booking_url + "/cancel", data=b"", timeout=5) as response:
            self.assertIn("已取消", response.read().decode())


if __name__ == "__main__":
    unittest.main()
