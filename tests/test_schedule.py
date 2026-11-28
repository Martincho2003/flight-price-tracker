"""Unit tests for weekend date generation and DST-aware schedule matching."""

import unittest
from datetime import date, datetime, timezone

from flight_tracker.schedule import (
    generate_weekend_pairs,
    is_valid_weekend_pair,
    should_run_now,
)


class TestSchedule(unittest.TestCase):
    def test_valid_weekend_combinations(self) -> None:
        # 2026-12-03 is Thursday
        thu = date(2026, 12, 3)
        fri = date(2026, 12, 4)
        sat = date(2026, 12, 5)
        sun = date(2026, 12, 6)
        mon = date(2026, 12, 7)
        tue = date(2026, 12, 8)
        wed = date(2026, 12, 2)

        self.assertTrue(is_valid_weekend_pair(thu, sun))  # 3 nights, 2 workdays
        self.assertTrue(is_valid_weekend_pair(fri, sun))  # 2 nights, 1 workday
        self.assertTrue(is_valid_weekend_pair(fri, mon))  # 3 nights, 2 workdays
        self.assertTrue(is_valid_weekend_pair(sat, mon))  # 2 nights, 1 workday
        self.assertTrue(is_valid_weekend_pair(sat, tue))  # 3 nights, 2 workdays

        # Invalid combinations
        self.assertFalse(is_valid_weekend_pair(wed, sat))  # Missing Sunday
        self.assertFalse(is_valid_weekend_pair(thu, sat))  # Missing Sunday
        self.assertFalse(is_valid_weekend_pair(sun, tue))  # Missing Saturday
        self.assertFalse(is_valid_weekend_pair(thu, mon))  # 4 nights
        self.assertFalse(is_valid_weekend_pair(fri, sat))  # 1 night
        self.assertFalse(is_valid_weekend_pair(mon, wed))  # Mid-week

    def test_generate_weekend_pairs(self) -> None:
        pairs = generate_weekend_pairs(date(2026, 12, 1), date(2026, 12, 9))
        expected = [
            (date(2026, 12, 3), date(2026, 12, 6)),
            (date(2026, 12, 4), date(2026, 12, 6)),
            (date(2026, 12, 4), date(2026, 12, 7)),
            (date(2026, 12, 5), date(2026, 12, 7)),
            (date(2026, 12, 5), date(2026, 12, 8)),
        ]
        self.assertEqual(pairs, expected)

    def test_dst_winter_and_summer_schedule(self) -> None:
        targets = [8, 10, 18, 21]
        # Winter (EET = UTC+2): 06:05 UTC == 08:05 Europe/Sofia -> should run
        winter_hit = datetime(2026, 1, 15, 6, 5, tzinfo=timezone.utc)
        ok, slot = should_run_now(winter_hit, targets, "Europe/Sofia", set())
        self.assertTrue(ok)
        self.assertEqual(slot, "2026-01-15T08")

        # Same UTC hour in summer (EEST = UTC+3): 06:05 UTC == 09:05 Europe/Sofia -> skip
        summer_miss = datetime(2026, 7, 15, 6, 5, tzinfo=timezone.utc)
        ok, slot = should_run_now(summer_miss, targets, "Europe/Sofia", set())
        self.assertFalse(ok)
        self.assertIsNone(slot)

        # Summer (EEST = UTC+3): 05:05 UTC == 08:05 Europe/Sofia -> should run
        summer_hit = datetime(2026, 7, 15, 5, 5, tzinfo=timezone.utc)
        ok, slot = should_run_now(summer_hit, targets, "Europe/Sofia", set())
        self.assertTrue(ok)
        self.assertEqual(slot, "2026-07-15T08")

    def test_delayed_cron_and_completed_slot(self) -> None:
        targets = [8, 10, 18, 21]
        # Cron scheduled for 18:00 EET (16:00 UTC) delayed to 19:18 EET (17:18 UTC)
        delayed = datetime(2026, 1, 15, 17, 18, tzinfo=timezone.utc)
        ok, slot = should_run_now(delayed, targets, "Europe/Sofia", set(), delay_tolerance_minutes=55)
        self.assertTrue(ok)
        self.assertEqual(slot, "2026-01-15T18")

        # If 2026-01-15T18 already ran, do not run again
        ok2, slot2 = should_run_now(
            delayed, targets, "Europe/Sofia", {"2026-01-15T18"}, delay_tolerance_minutes=55
        )
        self.assertFalse(ok2)
        self.assertIsNone(slot2)

    def test_early_56_schedule_winter_and_summer(self) -> None:
        targets = [8, 10, 18, 21]
        # Winter (EET = UTC+2): 05:56 UTC == 07:56 EET -> slot 08
        ok, slot = should_run_now(datetime(2026, 1, 15, 5, 56, tzinfo=timezone.utc), targets, "Europe/Sofia", set())
        self.assertTrue(ok)
        self.assertEqual(slot, "2026-01-15T08")

        # Winter wrong-DST cron (06:56 UTC == 08:56 EET -> shifted 09:06) -> skip
        ok, slot = should_run_now(datetime(2026, 1, 15, 6, 56, tzinfo=timezone.utc), targets, "Europe/Sofia", set())
        self.assertFalse(ok)
        self.assertIsNone(slot)

        # Summer (EEST = UTC+3): 04:56 UTC == 07:56 EEST -> slot 08
        ok, slot = should_run_now(datetime(2026, 7, 15, 4, 56, tzinfo=timezone.utc), targets, "Europe/Sofia", set())
        self.assertTrue(ok)
        self.assertEqual(slot, "2026-07-15T08")

        # Summer wrong-DST cron (05:56 UTC == 08:56 EEST -> shifted 09:06) -> skip
        ok, slot = should_run_now(datetime(2026, 7, 15, 5, 56, tzinfo=timezone.utc), targets, "Europe/Sofia", set())
        self.assertFalse(ok)
        self.assertIsNone(slot)

        # Delayed :56 cron landing at 08:42 EET (06:42 UTC) -> still matches slot 08
        ok, slot = should_run_now(datetime(2026, 1, 15, 6, 42, tzinfo=timezone.utc), targets, "Europe/Sofia", set())
        self.assertTrue(ok)
        self.assertEqual(slot, "2026-01-15T08")


if __name__ == "__main__":
    unittest.main()
