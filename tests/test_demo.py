from datetime import datetime
from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from pathlib import Path
import re
import sqlite3
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, Request, urlopen

import demo
import store
import views

PROOF = b"\x89PNG\r\n\x1a\n" + b"test-only-image-signature"


def reservation_form(now, desk=1, guests=2, rate=50):
    return {
        "desk": str(desk), "start": store.taipei_time(now + 600, "%Y-%m-%dT%H:%M"),
        "hours": "2", "guests": str(guests), "name": "測試顧客",
        "phone": "0912345678", "agree": "yes", "quote": str(rate * guests * 2),
        "rules_revision": store.cancellation_revision(store.DEFAULTS),
    }


def report_form(now, amount=200):
    return {"last_five": "12345", "reported_amount": str(amount),
            "transferred_at": store.taipei_time(now, "%Y-%m-%dT%H:%M")}


def approval_form(reference, amount=200):
    return {"bank_ref": reference, "verified_amount": str(amount), "checked": "yes"}


class BookingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / "test.sqlite3"
        self.now = int(datetime.now(store.TAIPEI).timestamp())
        store.setup(self.database)

    def make_booking(self, db, desk=1, guests=2):
        identifier = store.reserve(db, reservation_form(self.now, desk, guests), self.now)
        return identifier, store.payments(db, identifier)[0]["id"]

    def pay(self, db, identifier, payment, amount=200, reference="BANK-1"):
        store.report_transfer(db, identifier, payment, report_form(self.now, amount), PROOF, self.now)
        store.approve(db, identifier, payment, approval_form(reference, amount), self.now)

    def test_quote_capacity_and_overlap_are_server_validated(self):
        with store.transaction(self.database) as db:
            identifier, _ = self.make_booking(db)
            self.assertEqual(store.get_booking(db, identifier)["amount"], 200)
            with self.assertRaises(ValueError):
                self.make_booking(db)
            with self.assertRaises(ValueError):
                self.make_booking(db, desk=4, guests=3)
            wrong_quote = reservation_form(self.now, desk=2)
            wrong_quote["quote"] = "1"
            with self.assertRaises(ValueError):
                store.reserve(db, wrong_quote, self.now)
            active = store.availability(db, store.settings(db), store.parse_time(wrong_quote["start"]), 2, 2, self.now)
            self.assertFalse(active[0]["available"])
            self.assertTrue(active[1]["available"])

    def test_changed_cancellation_rules_require_new_confirmation(self):
        with store.transaction(self.database) as db:
            previous_page = views.home(store.settings(db))
            previous_revision = re.search(r'name="rules_revision" value="([a-f0-9]+)"', previous_page)
            self.assertIsNotNone(previous_revision)
            form = reservation_form(self.now) | {"rules_revision": previous_revision[1]}
            new_rules = "測試更新：請於取消前聯絡店方。"
            store.save_settings(db, store.DEFAULTS | {"cancellation": new_rules})
            with self.assertRaisesRegex(ValueError, "取消與退款規則已更新"):
                store.reserve(db, form, self.now)
            form.pop("rules_revision")
            with self.assertRaisesRegex(ValueError, "取消與退款規則已更新"):
                store.reserve(db, form, self.now)
            self.assertEqual(db.execute("SELECT count(*) FROM bookings").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM payments").fetchone()[0], 0)
            new_page = views.home(store.settings(db))
            self.assertIn(new_rules, new_page)
            form["rules_revision"] = re.search(r'name="rules_revision" value="([a-f0-9]+)"', new_page)[1]
            identifier = store.reserve(db, form, self.now)
            store.save_settings(db, store.DEFAULTS)
            self.assertEqual(store.get_booking(db, identifier)["rules_snapshot"], new_rules)
            self.assertIn(new_rules, views.booking_page(db, store.get_booking(db, identifier), self.now))

            empty_rules = store.DEFAULTS | {"cancellation": ""}
            store.save_settings(db, empty_rules)
            form = reservation_form(self.now, desk=2) | {"rules_revision": store.cancellation_revision(empty_rules)}
            identifier = store.reserve(db, form, self.now)
            store.save_settings(db, store.DEFAULTS | {"cancellation": new_rules})
            self.assertNotIn(new_rules, views.booking_page(db, store.get_booking(db, identifier), self.now))

    def test_report_does_not_release_password_and_requires_verified_amount(self):
        self.now = store.parse_time("2026-12-22T10:00")
        with store.transaction(self.database) as db:
            identifier, payment = self.make_booking(db)
            booking = store.get_booking(db, identifier)
            self.assertIsNone(store.access_code(db, booking, self.now)[0])
            store.report_transfer(db, identifier, payment, report_form(self.now), PROOF, self.now)
            booking = store.get_booking(db, identifier)
            self.assertEqual(booking["state"], "review")
            self.assertIsNone(store.access_code(db, booking, self.now)[0])
            with self.assertRaises(ValueError):
                store.approve(db, identifier, payment, approval_form("BANK-1", 50), self.now)
            self.assertIsNone(store.access_code(db, store.get_booking(db, identifier), self.now)[0])
            store.approve(db, identifier, payment, approval_form("BANK-1"), self.now)
            booking = store.get_booking(db, identifier)
            self.assertEqual(booking["state"], "paid")
            self.assertIsNotNone(store.access_code(db, booking, max(self.now, booking["starts"]-840))[0])
            self.assertEqual(db.execute("SELECT count(*) FROM admission WHERE booking_id=?", (identifier,)).fetchone()[0], 2)
            self.assertIsNone(store.access_code(db, booking, booking["ends"])[0])

    def test_next_day_admission_waits_until_the_booking_date(self):
        self.now = store.parse_time("2026-12-22T23:50")
        with store.transaction(self.database) as db:
            identifier, payment = self.make_booking(db)
            self.pay(db, identifier, payment)
            booking = store.get_booking(db, identifier)
            self.assertIsNone(store.access_code(db, booking, self.now)[0])
            self.assertIsNotNone(store.access_code(db, booking, booking["starts"])[0])

    def test_duplicate_bank_reference_cannot_confirm_two_orders(self):
        with store.transaction(self.database) as db:
            first, first_payment = self.make_booking(db, 1)
            second, second_payment = self.make_booking(db, 2)
            self.pay(db, first, first_payment)
            store.report_transfer(db, second, second_payment, report_form(self.now), PROOF, self.now)
            with self.assertRaises(ValueError):
                store.approve(db, second, second_payment, approval_form("BANK-1"), self.now)
            self.assertEqual(store.get_booking(db, second)["state"], "review")

    def test_extra_guests_pay_first_mismatch_hides_code(self):
        with store.transaction(self.database) as db:
            identifier, payment = self.make_booking(db)
            self.pay(db, identifier, payment)
            booking = store.get_booking(db, identifier)
            arrival = booking["starts"]
            store.record_attendance(db, identifier, 3, "", arrival, observed=True)
            self.assertIsNone(store.access_code(db, store.get_booking(db, identifier), arrival)[0])
            store.add_guests(db, identifier, 1, arrival)
            self.assertEqual(store.get_booking(db, identifier)["guests"], 2)
            extra = [p for p in store.payments(db, identifier) if p["kind"] == "extra"][0]
            self.assertEqual(extra["amount"], 100)
            store.report_transfer(db, identifier, extra["id"], report_form(arrival, 100), PROOF, arrival)
            self.assertEqual(store.get_booking(db, identifier)["guests"], 2)
            store.approve(db, identifier, extra["id"], approval_form("BANK-EXTRA", 100), arrival)
            updated = store.get_booking(db, identifier)
            self.assertEqual(updated["guests"], 3)
            self.assertEqual(updated["amount"], 300)
            self.assertIsNotNone(store.access_code(db, updated, arrival)[0])
            pin = db.execute("SELECT pin FROM admission WHERE booking_id=?", (identifier,)).fetchone()[0]
            store.check_in_ticket(db, identifier, pin, arrival)
            with self.assertRaises(ValueError):
                store.check_in_ticket(db, identifier, pin, arrival)
            store.checkout(db, identifier, arrival)
            self.assertIsNone(store.access_code(db, store.get_booking(db, identifier), arrival)[0])

    def test_attendance_opens_on_booking_day_and_refreshes_without_entry_code(self):
        self.now = store.parse_time("2030-01-01T23:30")
        with store.transaction(self.database) as db:
            for desk, start, opens in (
                (1, "2030-01-02T00:00", "2030-01-02T00:00"),
                (2, "2030-01-02T00:30", "2030-01-02T00:15"),
            ):
                with self.subTest(start=start):
                    form = reservation_form(self.now, desk=desk) | {"start": start}
                    identifier = store.reserve(db, form, self.now)
                    payment = store.payments(db, identifier)[0]["id"]
                    self.pay(db, identifier, payment, reference=f"BANK-{desk}")
                    booking = store.get_booking(db, identifier)
                    # A count above the paid headcount blocks the entry code but still allows attendance reporting.
                    store.record_attendance(db, identifier, 3, "", booking["starts"] - 900, observed=True)
                    booking = store.get_booking(db, identifier)
                    opening = store.parse_time(opens)
                    self.assertIsNone(store.access_code(db, booking, opening - 1)[0])
                    self.assertIsNone(store.access_code(db, booking, opening)[0])
                    form_action = f'action="/booking/{identifier}/attendance"'
                    self.assertNotIn(form_action, views.booking_page(db, booking, opening - 1))
                    self.assertIn(form_action, views.booking_page(db, booking, opening))
                    self.assertNotEqual(store.order_version(db, booking, opening - 1),
                                        store.order_version(db, booking, opening))
                    with self.assertRaisesRegex(ValueError, "目前不在有效入場時段"):
                        store.record_attendance(db, identifier, 2, "", opening - 1, observed=False)
                    self.assertIsNone(store.get_booking(db, identifier)["reported_guests"])
                    store.record_attendance(db, identifier, 2, "", opening, observed=False)
                    self.assertEqual(store.get_booking(db, identifier)["reported_guests"], 2)
                    with self.assertRaises(ValueError):
                        store.record_attendance(db, identifier, 2, "", booking["ends"], observed=False)

    def test_live_bank_snapshot_and_code_only_within_day_and_time(self):
        with store.transaction(self.database) as db:
            configure = store.DEFAULTS | {"mode": "live", "bank_name": "測試銀行", "bank_code": "999",
                                           "bank_account": "000000000000", "bank_holder": "測試戶名"}
            store.save_settings(db, configure)
            form = reservation_form(self.now)
            form["start"] = store.taipei_time(self.now + 7200, "%Y-%m-%dT%H:%M")
            identifier = store.reserve(db, form, self.now)
            booking = store.get_booking(db, identifier)
            payment = store.payments(db, identifier)[0]["id"]
            self.assertEqual(booking["bank_account"], configure["bank_account"])
            self.pay(db, identifier, payment)
            store.save_settings(db, configure | {"rate": "60", "bank_account": "111111111111"})
            self.assertEqual(store.get_booking(db, identifier)["amount"], 200)
            self.assertEqual(store.get_booking(db, identifier)["bank_account"], configure["bank_account"])
            day = store.taipei_time(booking["starts"], "%Y-%m-%d")
            store.set_daily_code(db, day, "live", "123456#")
            paid = store.get_booking(db, identifier)
            self.assertIsNone(store.access_code(db, paid, self.now)[0])
            self.assertEqual(store.access_code(db, paid, booking["starts"])[0], "123456#")
            self.assertIsNone(store.access_code(db, paid, booking["ends"])[0])

    def test_rejection_retry_and_expired_order(self):
        with store.transaction(self.database) as db:
            identifier, payment = self.make_booking(db)
            store.report_transfer(db, identifier, payment, report_form(self.now), PROOF, self.now)
            store.reject(db, identifier, payment, "尚未查到入帳", self.now)
            self.assertIsNone(store.access_code(db, store.get_booking(db, identifier), self.now)[0])
            self.pay(db, identifier, payment)
            other, other_payment = self.make_booking(db, desk=2)
            expires = store.get_payment(db, other, other_payment)["expires"]
            with self.assertRaises(ValueError):
                store.report_transfer(db, other, other_payment, report_form(expires), PROOF, expires)

    def test_migration_preserves_old_amount_but_cannot_unlock_live_door(self):
        legacy = Path(self.directory.name) / "legacy.sqlite3"
        connection = sqlite3.connect(legacy)
        connection.execute("""CREATE TABLE bookings(id TEXT PRIMARY KEY,desk INTEGER,starts INTEGER,
            ends INTEGER,amount INTEGER,expires INTEGER,state TEXT,pin TEXT)""")
        connection.execute("INSERT INTO bookings VALUES(?,?,?,?,?,?,?,?)",
                           ("old", 1, self.now-1, self.now+3600, 200, self.now, "paid", "123456"))
        connection.commit()
        connection.close()
        store.setup(legacy)
        with store.transaction(legacy) as db:
            record = store.get_booking(db, "old")
            self.assertEqual(record["amount"], 200)
            self.assertEqual(record["mode"], "legacy")
            self.assertIsNone(store.access_code(db, record, self.now)[0])
            with self.assertRaisesRegex(ValueError, "目前無法回報離場"):
                store.checkout(db, "old", self.now)
            self.assertEqual(dict(store.get_booking(db, "old")), dict(record))
            self.assertEqual(db.execute("SELECT count(*) FROM audit WHERE booking_id=?", ("old",)).fetchone()[0], 0)

    def test_http_end_to_end_with_admin_auth_csrf_and_receipt(self):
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
        owner = build_opener(HTTPCookieProcessor(CookieJar()))

        def post(url, values, opener=None):
            open_url = opener.open if opener else urlopen
            return open_url(url, data=urlencode(values).encode(), timeout=10)

        with urlopen(base, timeout=5) as page:
            self.assertEqual(page.headers["Referrer-Policy"], "same-origin")
            self.assertIn("預約你的桌位", page.read().decode())
        with post(base + "/reserve", reservation_form(self.now)) as page:
            booking_url = page.url
            body = page.read().decode()
            self.assertIn("上傳匯款成功畫面", body)
            self.assertNotIn('class="access-number"', body)
            payment = re.search(r'/report/([a-f0-9]{24})', body)[1]
        with self.assertRaises(HTTPError) as old_endpoint:
            post(booking_url + "/pay", {})
        old_endpoint.exception.close()
        boundary = "zhuoyou-test-boundary"
        multipart = b""
        for key, value in report_form(self.now).items():
            multipart += f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        multipart += f'--{boundary}\r\nContent-Disposition: form-data; name="proof"; filename="test.png"\r\nContent-Type: image/png\r\n\r\n'.encode() + PROOF + f"\r\n--{boundary}--\r\n".encode()
        request = Request(booking_url + "/report/" + payment, data=multipart,
                          headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urlopen(request, timeout=10) as page:
            body = page.read().decode()
            self.assertIn("店方核對中", body)
            self.assertNotIn('class="access-number"', body)
        with urlopen(booking_url + "/status", timeout=5) as page:
            pending_version = page.read()
        identifier = booking_url.rsplit("/", 1)[-1]
        admin_url = base + "/admin/booking/" + identifier
        with post(admin_url + "/approve/" + payment, approval_form("HTTP-1")) as page:
            self.assertIn("首次設定管理員", page.read().decode())
        setup_data = urlencode({"password": "test-only-password", "confirm": "test-only-password"}).encode()
        for origin, fetch_site in [("null", "same-origin"), ("https://example.com", "cross-site")]:
            request = Request(base + "/admin/setup", data=setup_data,
                              headers={"Origin": origin, "Sec-Fetch-Site": fetch_site})
            with self.assertRaises(HTTPError) as invalid_origin:
                owner.open(request, timeout=10)
            with invalid_origin.exception as response:
                self.assertEqual(response.code, 400)
                self.assertIn("無效的表單來源", response.read().decode())
        request = Request(base + "/admin/setup", data=setup_data,
                          headers={"Origin": base, "Sec-Fetch-Site": "same-origin"})
        with owner.open(request, timeout=10) as page:
            self.assertIn("營運總覽", page.read().decode())
        with owner.open(admin_url, timeout=5) as page:
            body = page.read().decode()
            csrf = re.search(r'name="csrf" value="([^"]+)"', body)[1]
        with owner.open(admin_url + "/proof/" + payment, timeout=5) as page:
            self.assertEqual(page.read(), PROOF)
        for invalid_fields in ({}, {"csrf": "invalid"}, {"csrf": "無效"}):
            with self.subTest(invalid_fields=invalid_fields):
                with self.assertRaises(HTTPError) as invalid_csrf:
                    post(admin_url + "/approve/" + payment, approval_form("HTTP-1") | invalid_fields, owner)
                with invalid_csrf.exception as response:
                    self.assertEqual(response.code, 400)
                    self.assertIn("表單驗證失效", response.read().decode())
                with store.transaction(self.database) as db:
                    self.assertEqual(store.get_payment(db, identifier, payment)["status"], "review")
        with post(admin_url + "/approve/" + payment, approval_form("HTTP-1") | {"csrf": csrf}, owner) as page:
            self.assertIn("已確認", page.read().decode())
        with urlopen(booking_url, timeout=5) as page:
            body = page.read().decode()
            self.assertIn("付款已確認", body)
        with urlopen(booking_url + "/status", timeout=5) as page:
            self.assertNotEqual(pending_version, page.read())


if __name__ == "__main__":
    unittest.main()
