from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
from threading import Barrier, Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import demo
import store
from test_demo import PROOF, approval_form, report_form, reservation_form


class ConcurrencyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "test.sqlite3"
        self.now = int(datetime.now(store.TAIPEI).timestamp())
        store.setup(self.database)

    def test_two_simultaneous_http_reservations_cannot_claim_the_same_table(self):
        patcher = patch.object(demo, "DATABASE", self.database)
        patcher.start()
        self.addCleanup(patcher.stop)
        server = ThreadingHTTPServer(("127.0.0.1", 0), demo.Handler)
        server_thread = Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        self.addCleanup(server_thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/reserve"
        barrier = Barrier(2)

        def reserve(index):
            form = reservation_form(self.now) | {"name": f"Synthetic customer {index}"}
            barrier.wait(timeout=5)
            try:
                with urlopen(url, data=urlencode(form).encode(), timeout=15) as page:
                    return page.status
            except HTTPError as error:
                error.close()
                return error.code

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(reserve, [1, 2]))
        self.assertEqual(sorted(outcomes), [200, 400])
        with store.transaction(self.database) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM bookings").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM payments").fetchone()[0], 1)

    def test_concurrent_bank_confirmation_can_use_a_reference_once(self):
        with store.transaction(self.database) as db:
            bookings = []
            for desk in (1, 2):
                identifier = store.reserve(db, reservation_form(self.now, desk), self.now)
                payment = store.payments(db, identifier)[0]["id"]
                store.report_transfer(db, identifier, payment, report_form(self.now), PROOF, self.now)
                bookings.append((identifier, payment))
        barrier = Barrier(2)

        def approve(pair):
            barrier.wait(timeout=5)
            try:
                with store.transaction(self.database) as db:
                    store.approve(db, *pair, approval_form("SYNTHETIC-RACE-ID"), self.now)
                return True
            except ValueError:
                return False

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(approve, bookings))
        self.assertEqual(sorted(outcomes), [False, True])
        with store.transaction(self.database) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM payments WHERE status='confirmed'").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM payments WHERE status='review'").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM admission").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
