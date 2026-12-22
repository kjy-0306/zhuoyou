from datetime import datetime
from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from pathlib import Path
import re
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, urlopen

import demo
import store
import views
from test_demo import PROOF, approval_form, report_form, reservation_form


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "test.sqlite3"
        self.now = store.parse_time("2026-12-23T22:00")
        store.setup(self.database)

    def booking(self, db, desk, starts, name):
        form = reservation_form(self.now, desk) | {"start": starts, "name": name}
        return store.reserve(db, form, self.now)

    def test_cross_midnight_bookings_modes_and_expired_holds(self):
        with store.transaction(self.database) as db:
            cross = self.booking(db, 1, "2026-12-23T23:00", "Cross midnight")
            payment = store.payments(db, cross)[0]["id"]
            store.report_transfer(db, cross, payment, report_form(self.now), PROOF, self.now)
            store.approve(db, cross, payment, approval_form("SCHEDULE-PAID"), self.now)
            cancelled = self.booking(db, 2, "2026-12-23T23:00", "Cancelled booking")
            store.cancel(db, cancelled, self.now)
            hold = self.booking(db, 3, "2026-12-24T00:30", "Temporary hold")
            store.save_settings(db, store.DEFAULTS | {"mode":"live", "bank_name":"Test bank", "bank_code":"999",
                "bank_account":"000000000000", "bank_holder":"Test holder"})
            live = self.booking(db, 1, "2026-12-23T23:00", "Live order")
            first_day = store.parse_time("2026-12-23T00:00")
            next_day = first_day + 86400
            self.assertEqual([row["id"] for row in store.daily_reservations(db, first_day, "test", self.now)], [cross])
            self.assertEqual([row["id"] for row in store.daily_reservations(db, next_day, "test", self.now)], [cross, hold])
            self.assertEqual([row["id"] for row in store.daily_reservations(db, next_day, "test", self.now+1800)], [cross])
            self.assertEqual([row["id"] for row in store.daily_reservations(db, first_day, "live", self.now)], [live])
            page = views.admin_schedule(db, self.now, "2026-12-24", "test")
            self.assertIn("12/23 23:00 — 12/24 01:00", page)
            self.assertIn("Temporary hold", page)
            self.assertNotIn("Cancelled booking", page)
            self.assertNotIn("Live order", page)
            self.assertIn(f"/admin/booking/{cross}", page)
            self.assertIn("day=2026-12-23&amp;mode=test", page)
            with self.assertRaises(ValueError):
                views.admin_schedule(db, self.now, "2026-02-30", "test")

    def test_daily_schedule_requires_admin_login(self):
        with store.transaction(self.database) as db:
            identifier = self.booking(db, 1, "2026-12-23T23:00", "Private reservation")
            payment = store.payments(db, identifier)[0]["id"]
            store.report_transfer(db, identifier, payment, report_form(self.now), PROOF, self.now)
            store.approve(db, identifier, payment, approval_form("PRIVATE-RES"), self.now)
            store.create_admin(db, "synthetic-test-password")
        patcher = patch.object(demo, "DATABASE", self.database)
        patcher.start()
        self.addCleanup(patcher.stop)
        now = self.now
        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.fromtimestamp(now, tz)
        clock = patch.object(demo, "datetime", FixedClock)
        clock.start()
        self.addCleanup(clock.stop)
        server = ThreadingHTTPServer(("127.0.0.1", 0), demo.Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        url = base + "/admin/schedule?day=2026-12-24&mode=test"
        with urlopen(url, timeout=5) as page:
            self.assertNotIn("Private reservation", page.read().decode())
        owner = build_opener(HTTPCookieProcessor(CookieJar()))
        with owner.open(base+"/admin/login", data=urlencode({"password":"synthetic-test-password"}).encode(), timeout=5) as page:
            self.assertIn("桌位時段", page.read().decode())
        with owner.open(url, timeout=5) as page:
            body = page.read().decode()
            self.assertIn("Private reservation", body)
            csrf = re.search(r'name="csrf" value="([^"]+)"', body)[1]
        form = {"mode":"test", "desk":"2", "starts":"2026-12-24T01:00", "ends":"2026-12-24T02:00", "reason":"HTTP maintenance"}
        with self.assertRaises(HTTPError) as invalid_csrf:
            owner.open(base+"/admin/schedule", data=urlencode(form).encode(), timeout=5)
        invalid_csrf.exception.close()
        with owner.open(base+"/admin/schedule", data=urlencode(form | {"csrf":csrf}).encode(), timeout=5) as page:
            body = page.read().decode()
            self.assertIn("HTTP maintenance", body)
            release = re.search(r'action="(/admin/schedule/release/[a-f0-9]+)"', body)[1]
        with owner.open(base+release, data=urlencode({"csrf":csrf,"day":"2026-12-24"}).encode(), timeout=5) as page:
            self.assertNotIn("HTTP maintenance", page.read().decode())

    def test_table_blocks_prevent_conflicting_reservations_and_can_be_released(self):
        with store.transaction(self.database) as db:
            booked = self.booking(db, 1, "2026-12-23T23:00", "Existing reservation")
            block_form = {"mode":"test", "desk":"1", "starts":"2026-12-23T23:00",
                          "ends":"2026-12-24T00:30", "reason":"Synthetic maintenance"}
            with self.assertRaises(ValueError):
                store.create_table_block(db, block_form, self.now)
            block_id = store.create_table_block(db, block_form | {"desk":"2"}, self.now)
            with self.assertRaises(ValueError):
                store.create_table_block(db, block_form | {"desk":"2"}, self.now)
            start = store.parse_time(block_form["starts"])
            end = store.parse_time(block_form["ends"])
            tables = store.availability(db, store.settings(db), start, 2, 2, self.now)
            self.assertEqual(tables[1]["reason"], "店方暫停開放")
            self.assertFalse(tables[1]["available"])
            self.assertTrue(store.availability(db, store.settings(db), end, 2, 2, self.now)[1]["available"])
            with self.assertRaises(ValueError):
                self.booking(db, 2, block_form["starts"], "Blocked reservation")
            day_start = store.parse_time("2026-12-23T00:00")
            self.assertEqual(len(store.daily_table_blocks(db, day_start, "test")), 1)
            self.assertEqual(len(store.daily_table_blocks(db, day_start+86400, "test")), 1)
            page = views.admin_schedule(db, self.now, "2026-12-24", "test", "synthetic-csrf")
            self.assertIn("Synthetic maintenance", page)
            self.assertIn(f"/admin/schedule/release/{block_id}", page)
            store.save_settings(db, store.DEFAULTS | {"mode":"live", "bank_name":"Test bank", "bank_code":"999",
                "bank_account":"000000000000", "bank_holder":"Test holder"})
            self.assertEqual(store.daily_table_blocks(db, day_start, "live"), [])
            self.assertTrue(store.availability(db, store.settings(db), start, 2, 2, self.now)[1]["available"])
            with self.assertRaises(ValueError):
                store.release_table_block(db, block_id, self.now)
            store.save_settings(db, store.DEFAULTS)
            store.release_table_block(db, block_id, self.now)
            self.assertTrue(store.availability(db, store.settings(db), start, 2, 2, self.now)[1]["available"])
            self.assertEqual(store.daily_table_blocks(db, day_start, "test"), [])
            self.assertEqual(store.get_booking(db, booked)["state"], "held")


if __name__ == "__main__":
    unittest.main()
