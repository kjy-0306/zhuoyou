from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

import maintenance
import store
from test_demo import PROOF, approval_form, report_form, reservation_form


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.source = self.directory / "original.sqlite3"
        self.now = store.parse_time("2026-12-22T10:00")
        store.setup(self.source)

    def test_consistent_snapshot_and_restore_keep_original_database(self):
        backup = self.directory / "backups" / "snapshot.sqlite3"
        restored = self.directory / "restored.sqlite3"
        with store.transaction(self.source) as db:
            booking_id = store.reserve(db, reservation_form(self.now), self.now)
            payment_id = store.payments(db, booking_id)[0]["id"]
            store.report_transfer(db, booking_id, payment_id, report_form(self.now), PROOF, self.now)
            store.approve(db, booking_id, payment_id, approval_form("TEST-TRANSACTION"), self.now)
            store.create_admin(db, "synthetic-backup-password")
        with store.transaction(self.source) as db:
            store.save_settings(db, store.DEFAULTS | {"rate": "65"})
            maintenance.copy_database(self.source, backup)
        maintenance.verify_database(backup)
        maintenance.copy_database(backup, restored)
        with store.transaction(restored) as db:
            self.assertEqual(store.settings(db)["rate"], "50")
            self.assertEqual(store.get_booking(db, booking_id)["state"], "paid")
            self.assertEqual(store.get_payment(db, booking_id, payment_id)["proof"], PROOF)
            self.assertTrue(store.login(db, "synthetic-backup-password", self.now))
            self.assertEqual(db.execute("SELECT count(*) FROM admission WHERE booking_id=?", (booking_id,)).fetchone()[0], 2)
        with store.transaction(self.source) as db:
            self.assertEqual(store.settings(db)["rate"], "65")

    def test_copy_rejects_existing_destination_and_unrelated_database(self):
        destination = self.directory / "output.sqlite3"
        maintenance.copy_database(self.source, destination)
        previous = destination.read_bytes()
        with self.assertRaises(FileExistsError):
            maintenance.copy_database(self.source, destination)
        self.assertEqual(destination.read_bytes(), previous)
        with self.assertRaises(FileExistsError):
            maintenance.copy_database(self.source, self.source)
        unrelated = self.directory / "unrelated.sqlite3"
        with closing(sqlite3.connect(unrelated)) as db, db:
            db.execute("CREATE TABLE unrelated(id INTEGER)")
        invalid_destination = self.directory / "invalid.sqlite3"
        with self.assertRaises(ValueError):
            maintenance.copy_database(unrelated, invalid_destination)
        self.assertFalse(invalid_destination.exists())
        self.assertEqual(list(self.directory.glob(".zhuoyou-backup-*")), [])

    def test_sample_database_isolated_and_ready_for_manual_acceptance(self):
        sample = self.directory / "samples" / "sample.sqlite3"
        maintenance.create_sample_database(sample, self.now)
        maintenance.verify_database(sample)
        with store.transaction(sample) as db:
            bookings = {row["desk"]: row for row in db.execute("SELECT * FROM bookings")}
            self.assertEqual(len(bookings), 6)
            self.assertEqual({row["mode"] for row in bookings.values()}, {"test"})
            self.assertTrue(all(not row["bank_account"] for row in bookings.values()))
            self.assertFalse(store.admin_exists(db))
            self.assertEqual(bookings[1]["state"], "held")
            self.assertEqual(bookings[2]["state"], "review")
            self.assertEqual(bookings[3]["reported_guests"], 3)
            self.assertIsNone(store.access_code(db, bookings[3], self.now)[0])
            self.assertIsNotNone(store.access_code(db, bookings[4], self.now)[0])
            self.assertEqual(bookings[5]["state"], "cancelled")
            self.assertLessEqual(bookings[6]["expires"], self.now)
        with store.transaction(self.source) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM bookings").fetchone()[0], 0)
        previous = sample.read_bytes()
        with self.assertRaises(FileExistsError):
            maintenance.create_sample_database(sample, self.now)
        self.assertEqual(sample.read_bytes(), previous)


if __name__ == "__main__":
    unittest.main()
