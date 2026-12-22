from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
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
            self.assertIn("Private reservation", page.read().decode())


if __name__ == "__main__":
    unittest.main()
