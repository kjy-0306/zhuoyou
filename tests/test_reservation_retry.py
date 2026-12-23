from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import urlopen

import demo
import store
from test_demo import reservation_form


class ReservationRetryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "retry.sqlite3"
        self.now = int(datetime.now(store.TAIPEI).timestamp())
        store.setup(self.database)
        self.form = reservation_form(self.now) | {"request_key": "A" * 32, "expected_mode": "test"}

    def test_replay_returns_original_without_repricing_or_new_payment(self):
        with store.transaction(self.database) as db:
            identifier = store.reserve(db, self.form, self.now)
            store.save_settings(db, store.DEFAULTS | {"rate": "80"})
            self.assertEqual(store.reserve(db, self.form, self.now + 1), identifier)
            self.assertEqual(store.get_booking(db, identifier)["amount"], 200)
            self.assertEqual(len(store.payments(db, identifier)), 1)
            with self.assertRaisesRegex(ValueError, "不同資料"):
                store.reserve(db, self.form | {"notes": "changed"}, self.now)
            store.save_settings(db, store.DEFAULTS | {
                "mode": "live", "bank_name": "Synthetic bank", "bank_code": "999",
                "bank_account": "000000000000", "bank_holder": "Synthetic holder"
            })
            self.assertEqual(store.reserve(db, self.form, self.now + 1), identifier)
            with self.assertRaisesRegex(ValueError, "營運模式已更新"):
                store.reserve(db, self.form | {"request_key": "B" * 32}, self.now)
            self.assertEqual(db.execute("SELECT count(*) FROM bookings").fetchone()[0], 1)

    def test_concurrent_http_retries_create_only_one_order(self):
        with patch.object(demo, "DATABASE", self.database), patch.object(demo, "attempts", defaultdict(deque)):
            server = ThreadingHTTPServer(("127.0.0.1", 0), demo.Handler)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/reserve"
                body = urlencode(self.form).encode()

                def submit():
                    with urlopen(url, data=body, timeout=5) as response:
                        return response.url

                with ThreadPoolExecutor(max_workers=2) as executor:
                    results = list(executor.map(lambda _: submit(), range(2)))
                self.assertEqual(results[0], results[1])
                with store.transaction(self.database) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM bookings").fetchone()[0], 1)
                    self.assertEqual(db.execute("SELECT count(*) FROM payments").fetchone()[0], 1)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
