"""Unit tests for EUR currency conversion and Bulgarian public holidays."""

import unittest
from datetime import date

from flight_tracker.currency import CurrencyConverter
from flight_tracker.holidays_bg import (
    count_workdays,
    get_bg_holidays,
    orthodox_easter,
    trip_holiday_names,
)


class TestCurrencyAndHolidays(unittest.TestCase):
    def test_currency_conversion(self) -> None:
        conv = CurrencyConverter(fetch_live=False)
        self.assertEqual(conv.to_eur(39.99, "EUR"), 39.99)
        self.assertEqual(conv.to_eur(19.56, "BGN"), 10.0)
        self.assertAlmostEqual(conv.to_eur(43.0, "PLN"), 10.0, places=2)
        with self.assertRaises(ValueError):
            conv.to_eur(100.0, "XYZ")

    def test_orthodox_easter_dates(self) -> None:
        self.assertEqual(orthodox_easter(2026), date(2026, 4, 12))
        self.assertEqual(orthodox_easter(2027), date(2027, 5, 2))
        self.assertEqual(orthodox_easter(2028), date(2028, 4, 16))

    def test_bg_holiday_substitution_and_workdays(self) -> None:
        # 2026-05-24 (Sunday) -> observed Monday 2026-05-25 is a non-working day
        h2026 = get_bg_holidays(2026)
        self.assertIn(date(2026, 5, 24), h2026)
        self.assertIn(date(2026, 5, 25), h2026)

        # Trip Fri 2026-05-22 -> Mon 2026-05-25: Friday is 1 workday, Monday is observed holiday
        self.assertEqual(count_workdays(date(2026, 5, 22), date(2026, 5, 25)), 1)
        names = trip_holiday_names(date(2026, 5, 22), date(2026, 5, 25))
        self.assertTrue(any("Кирил и Методий" in n for n in names))


if __name__ == "__main__":
    unittest.main()
