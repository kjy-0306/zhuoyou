from pathlib import Path
import tempfile
import unittest

import store
from test_demo import reservation_form


class BankSnapshotIsolationTests(unittest.TestCase):
    def test_test_reservations_do_not_copy_live_bank_details(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "test.sqlite3"
            store.setup(database)
            now = store.parse_time("2027-01-05T12:00")
            bank_details = {
                "bank_name": "合成測試銀行",
                "bank_code": "999",
                "bank_account": "000000000000",
                "bank_holder": "合成測試戶名",
            }
            with store.transaction(database) as db:
                live_config = store.DEFAULTS | bank_details | {"mode": "live"}
                store.save_settings(db, live_config)
                live_id = store.reserve(db, reservation_form(now), now)

                store.save_settings(db, live_config | {"mode": "test"})
                test_id = store.reserve(db, reservation_form(now), now)

                live_booking = store.get_booking(db, live_id)
                test_booking = store.get_booking(db, test_id)
                self.assertEqual(test_booking["mode"], "test")
                for field, value in bank_details.items():
                    with self.subTest(field=field):
                        self.assertEqual(test_booking[field], "")
                        self.assertEqual(live_booking[field], value)
                        self.assertEqual(store.settings(db)[field], value)

                store.save_settings(db, live_config)
                next_id = store.reserve(db, reservation_form(now, desk=2), now)
                next_booking = store.get_booking(db, next_id)
                self.assertEqual(next_booking["mode"], "live")
                for field, value in bank_details.items():
                    self.assertEqual(next_booking[field], value)
