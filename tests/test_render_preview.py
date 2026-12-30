import base64
from contextlib import closing
from datetime import datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

import demo
import maintenance
from render_preview import PreviewHandler
import store
from test_demo import PROOF, report_form, reservation_form


class RenderPreviewTests(unittest.TestCase):
    def test_hosted_preview_requires_access_and_allows_only_test_payment(self):
        with TemporaryDirectory() as directory, patch.object(demo, "DATABASE", Path(directory) / "test.sqlite3"):
            demo.setup()
            with store.transaction(demo.DATABASE) as db:
                store.create_admin(db, "synthetic-admin-secret")
            with ThreadingHTTPServer(("127.0.0.1", 0), PreviewHandler) as server:
                server.external_host = "zhuoyou-test.onrender.com"
                server.access_header = b"Basic " + base64.b64encode(b"guest:synthetic-preview-secret")
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)

                def request(method, path, headers=None, form=None):
                    connection.request(method, path, body=urlencode(form) if form is not None else None,
                                       headers=headers or {})
                    response = connection.getresponse()
                    return response, response.read().decode("utf-8")

                try:
                    host = {"Host": server.external_host}
                    guest = host | {"Authorization": server.access_header.decode("ascii")}
                    form_headers = guest | {"Origin": "https://" + server.external_host}
                    revision = "a1b2" * 10
                    for setting, expected in (("", None), (revision, revision), ("unexpected value", None)):
                        with self.subTest(revision=setting), patch.dict(os.environ, {"RENDER_GIT_COMMIT": setting}):
                            health, body = request("GET", "/healthz")
                            self.assertEqual((health.status, body), (200, "OK"))
                            self.assertEqual(health.getheader("X-Zhuoyou-Revision"), expected)
                            self.assertEqual(health.getheader("X-Robots-Tag"), "noindex")
                    for path in ("/", "/admin"):
                        protected, _ = request("GET", path, host)
                        self.assertEqual(protected.status, 401)
                        self.assertEqual(protected.getheader("X-Robots-Tag"), "noindex")
                    homepage, _ = request("GET", "/", guest)
                    self.assertEqual(homepage.status, 200)
                    self.assertEqual(homepage.getheader("X-Robots-Tag"), "noindex")
                    form = reservation_form(int(datetime.now(store.TAIPEI).timestamp()))
                    form["phone"] = "0900000000"
                    self.assertEqual(request("POST", "/reserve", guest, form)[0].status, 400)
                    booking, _ = request("POST", "/reserve", form_headers, form)
                    self.assertEqual(booking.status, 303)
                    order_path = booking.getheader("Location")
                    self.assertTrue(order_path.startswith("/booking/"))
                    self.assertEqual(request("GET", order_path, host)[0].status, 401)
                    _, unpaid = request("GET", order_path, guest)
                    self.assertIn("測試虛擬帳號", unpaid)
                    self.assertNotIn("付款已確認", unpaid)

                    admin_order_path = "/admin" + order_path
                    _, admin_login = request("GET", admin_order_path, guest)
                    self.assertIn('action="/admin/login"', admin_login)
                    self.assertNotIn("模擬金流成功通知", admin_login)
                    login, _ = request("POST", "/admin/login", form_headers, {"password": "synthetic-admin-secret"})
                    self.assertEqual(login.status, 303)
                    cookie = login.getheader("Set-Cookie")
                    self.assertIn("; Secure", cookie)
                    admin_headers = form_headers | {"Cookie": cookie.split(";", 1)[0]}
                    details, admin_order = request("GET", admin_order_path, admin_headers)
                    self.assertEqual(details.status, 200)
                    payment_action = re.search(r'action="([^"]+/simulate-payment/[^"]+)"', admin_order)
                    csrf_input = re.search(r'name="csrf" value="([^"]+)"', admin_order)
                    self.assertIsNotNone(payment_action)
                    self.assertIsNotNone(csrf_input)
                    payment_path = payment_action[1]
                    csrf = csrf_input[1]
                    self.assertEqual(request("POST", payment_path, form_headers, {"csrf": csrf})[0].status, 403)
                    self.assertEqual(request("POST", payment_path, admin_headers, {})[0].status, 400)
                    self.assertIn("測試虛擬帳號", request("GET", order_path, guest)[1])
                    simulated, _ = request("POST", payment_path, admin_headers, {"csrf": csrf})
                    self.assertEqual(simulated.status, 303)
                    self.assertEqual(simulated.getheader("Location"), admin_order_path)
                    _, paid = request("GET", order_path, guest)
                    self.assertIn("付款已確認", paid)

                    settings, error = request("POST", "/admin/settings", admin_headers,
                                              {"mode": "live", "csrf": csrf})
                    self.assertEqual(settings.status, 400)
                    self.assertIn("線上驗收站僅提供測試模式", error)
                    with store.transaction(demo.DATABASE) as db:
                        self.assertEqual(store.settings(db)["mode"], "test")
                        order = store.get_booking(db, order_path.rsplit("/", 1)[-1])
                        self.assertEqual((order["mode"], order["state"]), ("test", "paid"))
                finally:
                    connection.close()
                    server.shutdown()
                    thread.join(timeout=5)

    def test_restored_receipt_requires_both_preview_access_and_admin_session(self):
        with TemporaryDirectory() as directory:
            original = Path(directory) / "test.sqlite3"
            store.setup(original)
            now = int(datetime.now(store.TAIPEI).timestamp())
            password = "synthetic-admin-secret"
            with store.transaction(original) as db:
                store.create_admin(db, password)
                form = reservation_form(now) | {"phone": "0900000000"}
                booking = store.reserve(db, form, now)
                payment = store.payments(db, booking)[0]["id"]
                store.report_transfer(db, booking, payment, report_form(now), PROOF, now)

            snapshot = maintenance.copy_database(original, Path(directory) / "backup.sqlite3")
            restored = maintenance.copy_database(snapshot, Path(directory) / "restored.sqlite3")

            order_path = f"/booking/{booking}"
            with (
                patch.object(demo, "DATABASE", restored),
                ThreadingHTTPServer(("127.0.0.1", 0), PreviewHandler) as server,
            ):
                server.external_host = "zhuoyou-test.onrender.com"
                server.access_header = b"Basic " + base64.b64encode(b"guest:synthetic-preview-secret")
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as connection:
                        host = {"Host": server.external_host}
                        guest = host | {"Authorization": server.access_header.decode("ascii")}
                        connection.request("GET", order_path, headers=guest)
                        order_response = connection.getresponse()
                        order_body = order_response.read().decode("utf-8")
                        self.assertEqual(order_response.status, 200)
                        self.assertIn("店方核對中", order_body)

                        login_headers = guest | {"Origin": f"https://{server.external_host}"}
                        connection.request("POST", "/admin/login", urlencode({"password": password}), login_headers)
                        login = connection.getresponse()
                        login.read()
                        self.assertEqual(login.status, 303)
                        session = {"Cookie": login.getheader("Set-Cookie").split(";", 1)[0]}

                        proof_path = f"/admin{order_path}/proof/{payment}"
                        for label, headers, status in (
                            ("anonymous", host, 401),
                            ("admin session without preview access", host | session, 401),
                            ("guest without admin session", guest, 200),
                        ):
                            with self.subTest(access=label):
                                connection.request("GET", proof_path, headers=headers)
                                response = connection.getresponse()
                                body = response.read()
                                self.assertEqual(response.status, status)
                                self.assertNotIn(PROOF, body)
                                if status == 200:
                                    self.assertIn(b'action="/admin/login"', body)

                        connection.request("GET", f"{order_path}/proof/{payment}", headers=guest)
                        customer_response = connection.getresponse()
                        self.assertNotIn(PROOF, customer_response.read())
                        self.assertEqual(customer_response.status, 404)

                        connection.request("GET", proof_path, headers=guest | session)
                        admin_response = connection.getresponse()
                        self.assertEqual(admin_response.read(), PROOF)
                        self.assertEqual(admin_response.status, 200)
                        self.assertEqual(admin_response.getheader("Content-Type"), "image/png")
                        self.assertEqual(admin_response.getheader("Cache-Control"), "no-store")
                        self.assertEqual(admin_response.getheader("X-Robots-Tag"), "noindex")
                finally:
                    server.shutdown()
                    thread.join(timeout=5)
