from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import demo
import store
from test_demo import reservation_form


class BookingPhoneTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "phone.sqlite3"
        self.now = store.parse_time("2026-12-24T12:00")
        store.setup(self.database)

    def test_reservation_stores_normalized_taiwan_mobile_number(self):
        variants = ("0912３４５６７８", "０９１２－３４５－６７８", "+886 912 345 678")
        with store.transaction(self.database) as db:
            for desk, phone in enumerate(variants, 1):
                with self.subTest(phone=phone):
                    identifier = store.reserve(db, reservation_form(self.now, desk=desk) | {"phone": phone}, self.now)
                    self.assertEqual(store.get_booking(db, identifier)["phone"], "0912345678")
            with self.assertRaises(ValueError):
                store.reserve(db, reservation_form(self.now, desk=4) | {"phone": "+886 912 345 6799"}, self.now)

    def test_lookup_accepts_equivalent_numbers_for_existing_order(self):
        with store.transaction(self.database) as db:
            identifier = store.reserve(db, reservation_form(self.now), self.now)
            # Earlier releases stored mixed-width digits exactly as submitted.
            db.execute("UPDATE bookings SET phone=? WHERE id=?", ("0912３４５６７８", identifier))
            order_no = store.get_booking(db, identifier)["order_no"]

        with patch.object(demo, "DATABASE", self.database):
            with ThreadingHTTPServer(("127.0.0.1", 0), demo.Handler) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                base = f"http://127.0.0.1:{server.server_port}"
                try:
                    for phone in ("0912345678", "０９１２３４５６７８", "+886 912 345 678"):
                        with self.subTest(phone=phone):
                            data = urlencode({"order_no": order_no, "phone": phone}).encode()
                            with urlopen(base + "/lookup", data=data, timeout=5) as page:
                                self.assertTrue(page.url.endswith("/booking/" + identifier))
                    for phone in ("0912345679", "", "not-a-number"):
                        data = urlencode({"order_no": order_no, "phone": phone}).encode()
                        with self.assertRaises(HTTPError) as error:
                            urlopen(base + "/lookup", data=data, timeout=5)
                        self.assertEqual(error.exception.code, 404)
                        error.exception.close()
                finally:
                    server.shutdown()
                    thread.join()
