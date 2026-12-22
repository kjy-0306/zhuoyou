from pathlib import Path
import tempfile
import unittest

import store
import views


class AdminPasswordTests(unittest.TestCase):
    def test_six_character_test_password_and_upgrade_before_live_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "test.sqlite3"
            store.setup(database)
            now = 1000
            with store.transaction(database) as db:
                self.assertIn('minlength="6"', views.admin_login(setup=True))
                with self.assertRaises(ValueError):
                    store.create_admin(db, "12345")
                store.create_admin(db, "123456")
                token = store.login(db, "123456", now)
                self.assertIsNotNone(store.session(db, token, now))

                live = store.DEFAULTS | {"mode": "live", "bank_name": "測試銀行", "bank_code": "999",
                                         "bank_account": "000000000000", "bank_holder": "測試戶名"}
                with self.assertRaisesRegex(ValueError, "至少 12"):
                    store.save_settings(db, live)
                with self.assertRaises(ValueError):
                    store.change_admin_password(db, "wrong", "fixture-long-password")
                self.assertIsNotNone(store.session(db, token, now))
                store.change_admin_password(db, "123456", "fixture-long-password")
                self.assertIsNone(store.session(db, token, now))
                self.assertIsNotNone(store.login(db, "fixture-long-password", now))
                with self.assertRaises(ValueError):
                    store.login(db, "123456", now)
                store.save_settings(db, live)
                self.assertEqual(store.admin_password_minimum(db), 12)
                with self.assertRaises(ValueError):
                    store.change_admin_password(db, "fixture-long-password", "123456")
