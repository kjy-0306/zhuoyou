from datetime import datetime
from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from pathlib import Path
import re
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, urlopen

import demo
import receipt_ocr
import store
from test_demo import PROOF, report_form, reservation_form


class ReceiptOcrTests(unittest.TestCase):
    def compare(self, lines):
        return {label: state for label, state, _ in receipt_ocr.compare_receipt(lines, 400, 400, "12345", "000001234567")}

    def test_matches_labeled_fields_and_preserves_leading_zeroes(self):
        result = self.compare(["交 易 金 額 NT $ 400", "轉 入 帳 號 000001234567", "轉 出 帳 號 ****12345", "手 續 費 NT$15"])
        self.assertEqual(result, {"交易金額": "match", "收款帳號": "match", "轉出末五碼": "match"})

    def test_wrong_values_partial_accounts_and_ambiguous_amounts(self):
        self.assertEqual(list(self.compare(["交易金額 NT$ 300", "轉入帳號 000001234568", "轉出帳號 55555"]).values()),
                         ["mismatch", "mismatch", "mismatch"])
        result = self.compare(["金額 400", "轉帳金額 500", "轉入帳號 ****34567", "手續費 15"])
        self.assertEqual(list(result.values()), ["unknown", "unknown", "unknown"])
        result = self.compare(["手續費 400", "餘額 400", "轉入帳號 ****34568", "轉出帳號 ****3456"])
        self.assertEqual(list(result.values()), ["unknown", "mismatch", "unknown"])
        self.assertEqual(receipt_ocr.parse_amount("NT$ 1,000.00"), 1000)
        self.assertIsNone(receipt_ocr.parse_amount("NT$ 1,000.50"))

    def test_http_review_requires_admin_and_csrf_and_never_confirms_the_payment(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = Path(directory.name) / "test.sqlite3"
        now = int(datetime.now(store.TAIPEI).timestamp())
        store.setup(database)
        with store.transaction(database) as db:
            identifier = store.reserve(db, reservation_form(now), now)
            payment = store.payments(db, identifier)[0]["id"]
            store.report_transfer(db, identifier, payment, report_form(now, 150), PROOF, now)
            store.create_admin(db, "synthetic-test-password")
        patcher = patch.object(demo, "DATABASE", database)
        patcher.start()
        self.addCleanup(patcher.stop)
        def fake_recognition(proof, proof_type):
            self.assertEqual(proof, PROOF)
            self.assertEqual(proof_type, "image/png")
            # OCR runs outside the original request's database write transaction.
            with store.transaction(database) as db:
                self.assertEqual(store.get_booking(db, identifier)["state"], "review")
            return ["交易金額 NT$ 200", "轉出帳號 ****12345", "SYNTHETIC OCR TEXT"]
        recognizer = patch.object(receipt_ocr, "recognize", side_effect=fake_recognition)
        recognizer.start()
        self.addCleanup(recognizer.stop)
        server = ThreadingHTTPServer(("127.0.0.1", 0), demo.Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        admin_url = f"{base}/admin/booking/{identifier}"
        review_url = f"{admin_url}/receipt-review/{payment}"
        owner = build_opener(HTTPCookieProcessor(CookieJar()))
        with self.assertRaises(HTTPError) as unauthorized:
            urlopen(review_url, data=b"", timeout=5)
        unauthorized.exception.close()
        with owner.open(base + "/admin/login", data=urlencode({"password": "synthetic-test-password"}).encode(), timeout=5):
            pass
        with owner.open(admin_url, timeout=5) as page:
            body = page.read().decode()
            self.assertIn("辨識匯款截圖", body)
            self.assertIn("顧客回報金額與應收金額不同", body)
            csrf = re.search(r'name="csrf" value="([^"]+)"', body)[1]
        with self.assertRaises(HTTPError) as invalid_csrf:
            owner.open(review_url, data=b"", timeout=5)
        invalid_csrf.exception.close()
        with owner.open(review_url, data=urlencode({"csrf": csrf}).encode(), timeout=15) as page:
            body = page.read().decode()
            self.assertIn("文字相符", body)
            self.assertIn("文字不符", body)
            self.assertIn("SYNTHETIC OCR TEXT", body)
            self.assertIn("實際入帳", body)
        with store.transaction(database) as db:
            self.assertEqual(store.get_payment(db, identifier, payment)["status"], "review")
            self.assertIsNone(store.access_code(db, store.get_booking(db, identifier), now)[0])
        with urlopen(f"{base}/booking/{identifier}", timeout=5) as page:
            self.assertNotIn("SYNTHETIC OCR TEXT", page.read().decode())


if __name__ == "__main__":
    unittest.main()
