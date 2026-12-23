import csv
from datetime import datetime
from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from io import StringIO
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


class ReconciliationExportTests(unittest.TestCase):
    def test_export_omits_customer_details_and_matches_signed_ledger(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "export.sqlite3"
            now = int(datetime.now(store.TAIPEI).timestamp())
            day = store.taipei_time(now, "%Y-%m-%d")
            store.setup(database)
            with store.transaction(database) as db:
                store.create_admin(db, "synthetic-export-password")
                identifier = store.reserve(db, reservation_form(now), now)
                payment = store.payments(db, identifier)[0]
                db.execute("UPDATE bookings SET order_no='000000000001' WHERE id=?", (identifier,))
                store.report_transfer(db, identifier, payment["id"], report_form(now), PROOF, now)
                store.approve(db, identifier, payment["id"], approval_form("=1+1"), now)
                store.cancel(db, identifier, now, admin=True, reason="synthetic")
                store.record_refund(db, identifier, payment["id"], {
                    "amount": "50", "bank_ref": "-1+1", "reason": "synthetic", "checked": "yes"
                }, now)
                data, filename = views.reconciliation_csv(db, now, day, "test")
                rows = list(csv.DictReader(StringIO(data.decode("utf-8-sig"))))
                self.assertEqual(filename, f"zhuoyou-reconciliation-test-{day}.csv")
                self.assertEqual(sum(int(row["金額（元）"]) for row in rows), 150)
                self.assertEqual({row["交易識別碼"] for row in rows}, {"交易 test:=1+1", "交易 test:-1+1"})
                self.assertEqual({row["訂單編號"] for row in rows}, {"訂單 000000000001"})
                self.assertNotIn("0912345678", data.decode("utf-8-sig"))
                self.assertNotIn(identifier, data.decode("utf-8-sig"))
                live, _ = views.reconciliation_csv(db, now, day, "live")
                self.assertEqual(list(csv.DictReader(StringIO(live.decode("utf-8-sig")))), [])

            with patch.object(demo, "DATABASE", database):
                server = ThreadingHTTPServer(("127.0.0.1", 0), demo.Handler)
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    base = f"http://127.0.0.1:{server.server_port}"
                    url = base + f"/admin/reconciliation.csv?mode=test&day={day}"
                    with urlopen(url, timeout=5) as response:
                        self.assertEqual(response.headers.get_content_type(), "text/html")
                    owner = build_opener(HTTPCookieProcessor(CookieJar()))
                    with owner.open(base + "/admin/login", urlencode({"password": "synthetic-export-password"}).encode(), timeout=5):
                        pass
                    with owner.open(url, timeout=5) as response:
                        self.assertEqual(response.headers.get_content_type(), "text/csv")
                        self.assertIn(filename, response.headers["Content-Disposition"])
                        self.assertEqual(response.read(), data)
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
