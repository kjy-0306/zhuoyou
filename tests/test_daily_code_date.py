from pathlib import Path
import tempfile
import unittest

import store


class DailyCodeDateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "test.sqlite3"
        store.setup(self.database)

    def test_valid_date_spellings_update_same_daily_code(self):
        with store.transaction(self.database) as db:
            store.set_daily_code(db, "2027-01-02", "test", "123456#")
            store.set_daily_code(db, "2027-1-2", "test", "654321#")
            now = store.parse_time("2027-01-02T12:00")
            booking = {"mode": "test", "state": "paid", "starts": now,
                       "ends": now + 3600, "checked_out": None, "guests": 2,
                       "reported_guests": None, "observed_guests": None}
            self.assertEqual(store.access_code(db, booking, now)[0], "654321#")
            self.assertEqual(db.execute("SELECT count(*) FROM daily_codes").fetchone()[0], 1)

    def test_invalid_date_does_not_create_daily_code(self):
        with store.transaction(self.database) as db:
            with self.assertRaises(ValueError):
                store.set_daily_code(db, "2027-02-29", "test", "123456#")
            self.assertEqual(db.execute("SELECT count(*) FROM daily_codes").fetchone()[0], 0)
