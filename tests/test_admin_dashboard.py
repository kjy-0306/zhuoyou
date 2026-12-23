from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor

import demo
import store
import views
from test_demo import PROOF, approval_form, report_form, reservation_form


class AdminDashboardTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "test.sqlite3"
        self.now = store.parse_time("2026-12-23T10:00")
        store.setup(self.database)

    def booking(self, db, desk, paid=False):
        identifier = store.reserve(db, reservation_form(self.now, desk=desk), self.now)
        payment = store.payments(db, identifier)[0]
        store.report_transfer(db, identifier, payment["id"], report_form(self.now), PROOF, self.now)
        if paid:
            store.approve(db, identifier, payment["id"], approval_form(f"TEST-{desk}"), self.now)
        return store.get_booking(db, identifier)

    def assert_stat(self, page, label, value):
        self.assertIn(f"{label}</span><strong>{value}</strong>", page)

    def test_operating_mode_scopes_orders_and_totals(self):
        with store.transaction(self.database) as db:
            test_review = self.booking(db, 1)
            test_paid = self.booking(db, 2, paid=True)
            test_checkout = self.booking(db, 3, paid=True)
            arrival = test_paid["starts"]
            store.checkout(db, test_checkout["id"], arrival)
            store.record_attendance(db, test_paid["id"], 3, "", arrival, observed=True)

            store.save_settings(db, store.DEFAULTS | {
                "mode": "live", "bank_name": "測試銀行", "bank_code": "999",
                "bank_account": "000000000000", "bank_holder": "測試戶名",
            })
            live_paid = self.booking(db, 1, paid=True)
            live_review = self.booking(db, 2)
            store.add_guests(db, live_paid["id"], 1, arrival)
            extra = next(p for p in store.payments(db, live_paid["id"]) if p["kind"] == "extra")
            store.report_transfer(db, live_paid["id"], extra["id"], report_form(arrival, 100), PROOF, arrival)

            page = views.admin_dashboard(db, "test-token", arrival)
            self.assertIn("目前檢視：正式訂單", page)
            self.assertIn(live_review["order_no"], page)
            self.assertIn(live_paid["order_no"], page)
            self.assertNotIn(test_paid["order_no"], page)
            self.assert_stat(page, "待核對付款", 2)
            self.assert_stat(page, "有效已付款預約", 1)
            self.assert_stat(page, "人數不一致", 0)
            self.assert_stat(page, "已核對入帳總額", "NT$ 200")

            test_page = views.admin_dashboard(db, "test-token", arrival, mode="test")
            self.assertIn("目前檢視：測試訂單", test_page)
            self.assertIn(test_review["order_no"], test_page)
            self.assertIn(test_checkout["order_no"], test_page)
            self.assertNotIn(live_paid["order_no"], test_page)
            self.assert_stat(test_page, "待核對付款", 1)
            self.assert_stat(test_page, "有效已付款預約", 1)
            self.assert_stat(test_page, "人數不一致", 1)
            self.assert_stat(test_page, "已核對入帳總額", "NT$ 400")

            review = views.admin_dashboard(db, "test-token", arrival, selected="review", mode="test")
            self.assertIn(test_review["order_no"], review)
            self.assertNotIn(live_review["order_no"], review)
            self.assertNotIn(test_paid["order_no"], review)
            self.assertIn("/admin?mode=test&amp;filter=mismatch", review)

            mismatch = views.admin_dashboard(db, "test-token", arrival, selected="mismatch", mode="test")
            self.assertIn(test_paid["order_no"], mismatch)
            self.assertNotIn(test_review["order_no"], mismatch)
            paid = views.admin_dashboard(db, "test-token", arrival, selected="paid", mode="test")
            self.assertIn(test_paid["order_no"], paid)
            self.assertNotIn(test_checkout["order_no"], paid)
            db.execute("UPDATE payments SET status='exception' WHERE booking_id=?", (test_review["id"],))
            exception = views.admin_dashboard(db, "test-token", arrival, selected="exception", mode="test")
            self.assertIn(test_review["order_no"], exception)
            self.assertIn("款項待處理", exception)
            self.assertNotIn(live_review["order_no"], exception)

    def test_order_search_and_pagination_preserve_mode_and_date_filters(self):
        with store.transaction(self.database) as db:
            orders = []
            for index in range(31):
                form = reservation_form(self.now, desk=1) | {
                    "start": store.taipei_time(self.now+600+index*7200, "%Y-%m-%dT%H:%M"),
                    "name": f"Searchable customer {index}", "phone": f"090000{index:04d}",
                }
                identifier = store.reserve(db, form, self.now)
                orders.append(store.get_booking(db, identifier))
            store.save_settings(db, store.DEFAULTS | {
                "mode": "live", "bank_name": "測試銀行", "bank_code": "999",
                "bank_account": "000000000000", "bank_holder": "測試戶名",
            })
            live = store.reserve(db, reservation_form(self.now) | {"name":"Searchable customer live"}, self.now)
            first = views.admin_dashboard(db, "test-token", self.now, mode="test", query="Searchable")
            second = views.admin_dashboard(db, "test-token", self.now, mode="test", query="Searchable", page="2")
            self.assertIn("共 31 筆 · 第 1 / 2 頁", first)
            self.assertIn("共 31 筆 · 第 2 / 2 頁", second)
            self.assertNotIn(orders[0]["order_no"], first)
            self.assertIn(orders[0]["order_no"], second)
            self.assertNotIn(live, first)
            self.assertIn("q=Searchable&amp;page=2", first)
            phone = views.admin_dashboard(db, "test-token", self.now, mode="test", query="090-000-0000")
            self.assertIn(orders[0]["order_no"], phone)
            self.assertNotIn(orders[1]["order_no"], phone)
            date_filtered = views.admin_dashboard(db, "test-token", self.now, mode="test", day="2026-12-24")
            self.assertIn(orders[6]["order_no"], date_filtered)
            self.assertNotIn(orders[0]["order_no"], date_filtered)
            special = views.admin_dashboard(db, "test-token", self.now, mode="test", query="%_'")
            self.assertIn("共 0 筆", special)

    def test_legacy_orders_remain_accessible_and_invalid_mode_falls_back(self):
        with store.transaction(self.database) as db:
            booking = self.booking(db, 1, paid=True)
            db.execute("""INSERT INTO bookings(id,desk,starts,ends,amount,expires,state,mode,order_no)
                VALUES (?,?,?,?,?,?,'paid','legacy','OLD-TEST')""",
                ("old-test", 2, self.now, self.now + 3600, 100, self.now))
            page = views.admin_dashboard(db, "test-token", self.now, mode="legacy")
            self.assertIn("OLD-TEST", page)
            self.assertNotIn(booking["order_no"], page)
            self.assert_stat(page, "有效已付款預約", 0)
            self.assert_stat(page, "已核對入帳總額", "NT$ 0")

            fallback = views.admin_dashboard(db, "test-token", self.now, mode="invalid", selected="invalid")
            self.assertIn("目前檢視：測試訂單", fallback)
            self.assertIn(booking["order_no"], fallback)

    def test_admin_route_honors_mode_query(self):
        with store.transaction(self.database) as db:
            store.create_admin(db, "dashboard-test-password")
            test_order = self.booking(db, 1)
            store.save_settings(db, store.DEFAULTS | {
                "mode": "live", "bank_name": "測試銀行", "bank_code": "999",
                "bank_account": "000000000000", "bank_holder": "測試戶名",
            })
            live_order = self.booking(db, 1)

        with patch.object(demo, "DATABASE", self.database):
            server = ThreadingHTTPServer(("127.0.0.1", 0), demo.Handler)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                owner = build_opener(HTTPCookieProcessor(CookieJar()))
                login = urlencode({"password": "dashboard-test-password"}).encode()
                with owner.open(base + "/admin/login", data=login, timeout=5) as page:
                    self.assertIn("目前檢視：正式訂單", page.read().decode())
                with owner.open(base + "/admin?mode=test&filter=review", timeout=5) as page:
                    body = page.read().decode()
                    self.assertIn("目前檢視：測試訂單", body)
                    self.assertIn(test_order["order_no"], body)
                    self.assertNotIn(live_order["order_no"], body)
                with owner.open(base + "/admin?mode=test&q=" + test_order["order_no"], timeout=5) as page:
                    body = page.read().decode()
                    self.assertIn("共 1 筆", body)
                    self.assertNotIn(live_order["order_no"], body)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)
