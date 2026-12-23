from datetime import datetime
from pathlib import Path
import tempfile
import unittest

import store
from test_demo import PROOF, report_form, reservation_form


class BankDigitsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "test.sqlite3"
        store.setup(self.database)
        self.now = int(datetime.now(store.TAIPEI).timestamp())

    def test_live_bank_settings_require_ascii_digits(self):
        config = store.DEFAULTS | {
            "mode": "live", "bank_name": "測試銀行", "bank_holder": "測試戶名",
            "bank_code": "009", "bank_account": "000000001234",
        }
        with store.transaction(self.database) as db:
            store.save_settings(db, config)
            for field, invalid in (
                ("bank_code", "００９"),
                ("bank_account", "00000000１２３４"),
            ):
                with self.subTest(field=field):
                    with self.assertRaises(ValueError):
                        store.save_settings(db, config | {field: invalid})
                    self.assertEqual(store.settings(db)[field], config[field])

    def test_transfer_suffix_requires_ascii_digits_and_keeps_leading_zero(self):
        with store.transaction(self.database) as db:
            for desk, suffix in enumerate(("０１２３４", "01٢34"), start=1):
                with self.subTest(suffix=suffix):
                    identifier = store.reserve(db, reservation_form(self.now, desk=desk), self.now)
                    payment = store.payments(db, identifier)[0]["id"]
                    with self.assertRaises(ValueError):
                        store.report_transfer(db, identifier, payment,
                                              report_form(self.now) | {"last_five": suffix},
                                              PROOF, self.now)
                    self.assertEqual(store.get_payment(db, identifier, payment)["status"], "awaiting")
                    store.report_transfer(db, identifier, payment,
                                          report_form(self.now) | {"last_five": "01234"},
                                          PROOF, self.now)
                    self.assertEqual(store.get_payment(db, identifier, payment)["last_five"], "01234")
