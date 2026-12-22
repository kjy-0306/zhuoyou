from pathlib import Path
import tempfile
import unittest

import matching
import match_views
import store
from test_demo import reservation_form


class MatchingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "test.sqlite3"
        self.now = store.parse_time("2026-12-23T10:00")
        store.setup(self.database)

    def create(self, db, kind="scheduled"):
        starts = store.taipei_time(self.now + 3600, "%Y-%m-%dT%H:%M")
        return matching.create_group(db, {"kind": kind, "starts": starts,
            "game": "Mahjong", "nickname": "Host", "people": "2", "target": "4"}, self.now)

    def test_scheduled_group_fills_and_reserves_once(self):
        with store.transaction(self.database) as db:
            group_id, host = self.create(db)
            self.assertEqual(len(matching.list_groups(db, self.now, "scheduled")), 1)
            with self.assertRaises(ValueError):
                matching.booking_context(db, group_id, host, self.now)
            guest = matching.join_group(db, group_id, {"nickname": "Guest", "people": "2"}, self.now)
            with self.assertRaises(ValueError):
                matching.join_group(db, group_id, {"nickname": "Extra", "people": "1"}, self.now)
            with self.assertRaises(ValueError):
                matching.booking_context(db, group_id, guest, self.now)
            matching.leave_group(db, group_id, guest)
            self.assertEqual(matching.get_group(db, group_id)["headcount"], 2)
            guest = matching.join_group(db, group_id, {"nickname": "Replacement", "people": "2"}, self.now)
            context = matching.booking_context(db, group_id, host, self.now)
            self.assertEqual(context["guests"], 4)
            self.assertEqual(db.execute("SELECT count(*) FROM bookings").fetchone()[0], 0)
            form = reservation_form(self.now, guests=4) | {"match_id": group_id, "match_token": host,
                                                              "start": context["starts"]}
            with self.assertRaises(ValueError):
                matching.reserve_group(db, form | {"guests": "3"}, self.now)
            with self.assertRaises(ValueError):
                matching.reserve_group(db, form | {"start": "2026-12-23T12:00"}, self.now)
            booking_id = matching.reserve_group(db, form, self.now)
            booking = store.get_booking(db, booking_id)
            self.assertEqual(booking["guests"], 4)
            self.assertIsNone(store.access_code(db, booking, self.now)[0])
            self.assertEqual(matching.list_groups(db, self.now), [])
            with self.assertRaises(ValueError):
                matching.reserve_group(db, form, self.now)
            with self.assertRaises(ValueError):
                matching.leave_group(db, group_id, guest)
            group = matching.get_group(db, group_id)
            public = match_views.group_page(db, group, self.now)
            self.assertNotIn(booking_id, public)
            self.assertNotIn(host, public)
            self.assertNotIn(guest, public)
            private = match_views.group_page(db, group, self.now,
                matching.member_by_token(db, group_id, host), host)
            self.assertIn(booking_id, private)

    def test_immediate_group_expires_cancels_and_is_mode_scoped(self):
        with store.transaction(self.database) as db:
            group_id, host = self.create(db, "now")
            self.assertEqual(len(matching.list_groups(db, self.now, "now")), 1)
            self.assertEqual(matching.list_groups(db, self.now, "scheduled"), [])
            self.assertEqual(matching.list_groups(db, self.now + 7200), [])
            with self.assertRaises(ValueError):
                matching.join_group(db, group_id, {"nickname": "Late", "people": "1"}, self.now + 7200)
            store.save_settings(db, store.DEFAULTS | {"mode": "live", "bank_name": "Test bank",
                "bank_code": "999", "bank_account": "000000000000", "bank_holder": "Test holder"})
            self.assertEqual(matching.list_groups(db, self.now), [])
            with self.assertRaises(ValueError):
                matching.get_group(db, group_id)
            with self.assertRaises(ValueError):
                matching.join_group(db, group_id, {"nickname": "Guest", "people": "1"}, self.now)
            store.save_settings(db, store.DEFAULTS)
            matching.leave_group(db, group_id, host)
            self.assertEqual(matching.list_groups(db, self.now), [])


if __name__ == "__main__":
    unittest.main()
