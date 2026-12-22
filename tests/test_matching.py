from pathlib import Path
import tempfile
import unittest

import matching
import match_views
import store
from test_demo import PROOF, approval_form, report_form, reservation_form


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

    def test_members_receive_only_their_own_paid_admission_tickets(self):
        with store.transaction(self.database) as db:
            group_id, host = self.create(db)
            guest = matching.join_group(db, group_id, {"nickname": "Guest", "people": "2"}, self.now)
            context = matching.booking_context(db, group_id, host, self.now)
            form = reservation_form(self.now, guests=4) | {"match_id": group_id, "match_token": host,
                                                           "start": context["starts"]}
            booking_id = matching.reserve_group(db, form, self.now)
            group = matching.get_group(db, group_id)
            guest_member = matching.member_by_token(db, group_id, guest)
            self.assertIsNone(matching.member_admission(db, group, guest_member, self.now)[0])
            payment = store.payments(db, booking_id)[0]["id"]
            store.report_transfer(db, booking_id, payment, report_form(self.now, 400), PROOF, self.now)
            store.approve(db, booking_id, payment, approval_form("MATCH-PAID", 400), self.now)
            start = store.get_booking(db, booking_id)["starts"]
            self.assertIsNone(matching.member_admission(db, group, guest_member, start - 901)[0])
            guest_code, _, guest_tickets, can_check_in = matching.member_admission(db, group, guest_member, start - 600)
            self.assertIsNotNone(guest_code)
            self.assertFalse(can_check_in)
            host_member = matching.member_by_token(db, group_id, host)
            host_code, _, host_tickets, _ = matching.member_admission(db, group, host_member, start)
            self.assertEqual(guest_code, host_code)
            self.assertEqual(len(guest_tickets), 2)
            self.assertEqual(len(host_tickets), 2)
            guest_pins = {ticket["pin"] for ticket in guest_tickets}
            host_pins = {ticket["pin"] for ticket in host_tickets}
            self.assertFalse(guest_pins & host_pins)
            private = match_views.group_page(db, group, start, guest_member, guest)
            public = match_views.group_page(db, group, start)
            for pin in guest_pins:
                self.assertIn(pin, private)
                self.assertNotIn(pin, public)
            for pin in host_pins:
                self.assertNotIn(pin, private)
                self.assertNotIn(pin, public)
            self.assertNotIn(guest_code, public)
            self.assertNotIn(booking_id, private)
            with self.assertRaises(ValueError):
                matching.check_in_member(db, group_id, guest, next(iter(host_pins)), start)
            with self.assertRaises(ValueError):
                matching.check_in_member(db, group_id, guest, next(iter(guest_pins)), start - 600)
            matching.check_in_member(db, group_id, guest, next(iter(guest_pins)), start)
            self.assertIn("已報到", match_views.group_page(db, group, start, guest_member, guest))
            with self.assertRaises(ValueError):
                matching.check_in_member(db, group_id, guest, next(iter(guest_pins)), start)
            self.assertEqual(db.execute("SELECT count(*) FROM match_ticket_allocations").fetchone()[0], 4)
            store.checkout(db, booking_id, start)
            self.assertIsNone(matching.member_admission(db, group, guest_member, start)[0])


if __name__ == "__main__":
    unittest.main()
