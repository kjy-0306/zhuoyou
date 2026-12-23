from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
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
            updated_rules = store.DEFAULTS | {"rate": "80", "cancellation": "Synthetic updated rules"}
            store.save_settings(db, updated_rules)
            self.assertEqual(store.reserve(db, self.form, self.now + 1), identifier)
            self.assertEqual(store.get_booking(db, identifier)["amount"], 200)
            self.assertEqual(len(store.payments(db, identifier)), 1)
            self.assertEqual(store.get_booking(db, identifier)["rules_snapshot"], store.DEFAULTS["cancellation"])
            with self.assertRaisesRegex(ValueError, "不同資料"):
                store.reserve(db, self.form | {"rules_revision": store.cancellation_revision(updated_rules)}, self.now)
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

    def test_replay_of_form_submitted_before_rules_revision_check(self):
        with store.transaction(self.database) as db:
            identifier = store.reserve(db, self.form, self.now)
            old_form = self.form.copy()
            old_form.pop("rules_revision")
            # Simulate a stored request digest created by the earlier version.
            old_fields = ("expected_mode", "start", "hours", "guests", "desk", "name", "phone",
                          "contact", "notes", "agree", "quote", "match_id", "match_token")
            old_payload = tuple(old_form.get(field, "") for field in old_fields)
            old_digest = hashlib.sha256(repr(old_payload).encode()).hexdigest()
            db.execute("UPDATE bookings SET request_digest=? WHERE id=?", (old_digest, identifier))
            self.assertEqual(store.reserve(db, old_form, self.now + 1), identifier)
            with self.assertRaisesRegex(ValueError, "取消與退款規則已更新"):
                store.reserve(db, old_form | {"request_key": "B" * 32}, self.now)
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
