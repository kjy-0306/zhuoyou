import base64
from datetime import datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

import demo
from render_preview import PreviewHandler
import store
from test_demo import reservation_form


class RenderPreviewTests(unittest.TestCase):
    def test_hosted_preview_requires_access_and_allows_test_booking(self):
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
                    response.read()
                    return response

                try:
                    host = {"Host": server.external_host}
                    guest = host | {"Authorization": server.access_header.decode("ascii")}
                    form_headers = guest | {"Origin": "https://" + server.external_host}
                    self.assertEqual(request("GET", "/healthz").status, 200)
                    self.assertEqual(request("GET", "/", host).status, 401)
                    self.assertEqual(request("GET", "/", guest).status, 200)
                    form = reservation_form(int(datetime.now(store.TAIPEI).timestamp()))
                    self.assertEqual(request("POST", "/reserve", guest, form).status, 400)
                    booking = request("POST", "/reserve", form_headers, form)
                    self.assertEqual(booking.status, 303)
                    self.assertTrue(booking.getheader("Location").startswith("/booking/"))
                    login = request("POST", "/admin/login", form_headers, {"password": "synthetic-admin-secret"})
                    self.assertEqual(login.status, 303)
                    cookie = login.getheader("Set-Cookie")
                    self.assertIn("; Secure", cookie)
                    settings = request("POST", "/admin/settings",
                                       form_headers | {"Cookie": cookie.split(";", 1)[0]}, {"mode": "live"})
                    self.assertEqual(settings.status, 400)
                    with store.transaction(demo.DATABASE) as db:
                        self.assertEqual(store.settings(db)["mode"], "test")
                finally:
                    connection.close()
                    server.shutdown()
                    thread.join(timeout=5)
