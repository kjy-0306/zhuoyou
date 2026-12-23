from pathlib import Path
import tempfile
import unittest

import store
from test_demo import reservation_form


class DayAvailabilityTests(unittest.TestCase):
    def test_half_hour_slots_follow_capacity_overlap_and_holds(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "day.sqlite3"
            now = store.parse_time("2027-01-05T09:00")
            store.setup(database)
            with store.transaction(database) as db:
                cfg = store.settings(db)
                for desk in (1, 2, 3):
                    form = reservation_form(now, desk=desk, guests=4)
                    form["start"] = "2027-01-05T12:00"
                    store.reserve(db, form, now)
                slots = {slot["time"]: slot for slot in store.day_availability(db, cfg, "2027-01-05", "1", "4", now)}
                self.assertEqual(len(slots), 48)
                self.assertEqual(slots["09:00"]["reason"], "已過")
                self.assertEqual(slots["11:00"]["available"], 3)
                self.assertEqual(slots["11:30"]["available"], 0)
                self.assertEqual(slots["12:00"]["reason"], "無空桌")
                self.assertEqual(slots["14:00"]["available"], 3)
                self.assertEqual(store.day_availability(db, cfg, "2027-01-05", 1, 4, now + 1801)[24]["available"], 3)
                with self.assertRaises(ValueError):
                    store.day_availability(db, cfg, "2027-01-04", 1, 4, now)
                with self.assertRaises(ValueError):
                    store.day_availability(db, cfg, "2027-01-05", 0, 4, now)
                with self.assertRaises(ValueError):
                    store.day_availability(db, cfg, "2027-01-05", 1, 5, now)


if __name__ == "__main__":
    unittest.main()
