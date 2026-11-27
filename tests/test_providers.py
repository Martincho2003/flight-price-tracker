"""Regression tests for provider fare parsing (Wizz Air checkPrice & Ryanair zero/unavailable)."""

import unittest
from datetime import date

from flight_tracker.config import GoodTimesConfig
from flight_tracker.currency import CurrencyConverter
from flight_tracker.models import AirportInfo
from flight_tracker.providers.ryanair import RyanairProvider
from flight_tracker.providers.wizzair import WizzAirProvider


class TestProviders(unittest.TestCase):
    def test_wizzair_ignores_checkprice_and_zero_amount(self) -> None:
        provider = WizzAirProvider()
        dest_info = AirportInfo("BCN", "Barcelona", "Barcelona", "Spain", timezone="Europe/Madrid")
        currency = CurrencyConverter(fetch_live=False)
        entries = [
            {
                "departureStation": "BCN",
                "arrivalStation": "SOF",
                "price": {"amount": 0.0, "currencyCode": "EUR"},
                "originalPrice": {"amount": 189.99, "currencyCode": "EUR"},
                "priceType": "checkPrice",
                "departureDates": ["2026-12-20T19:30:00"],
            },
            {
                "departureStation": "BCN",
                "arrivalStation": "SOF",
                "price": {"amount": 0.0, "currencyCode": "EUR"},
                "priceType": "price",
                "departureDates": ["2026-12-21T19:40:00"],
            },
            {
                "departureStation": "BCN",
                "arrivalStation": "SOF",
                "price": {"amount": 24.99, "currencyCode": "EUR"},
                "priceType": "price",
                "departureDates": ["2026-12-14T21:50:00", "2026-12-14T08:20:00"],
            },
        ]
        legs = provider._parse_timetable_legs(
            entries=entries,
            is_outbound=False,
            dest_info=dest_info,
            est_duration=170,
            currency=currency,
            good_times=GoodTimesConfig(),
            max_price_eur=50.0,
        )
        self.assertEqual(len(legs), 1)
        self.assertEqual(legs[0].price_eur, 24.99)
        self.assertEqual(legs[0].departure_dt.strftime("%H:%M"), "08:20")
        self.assertEqual(legs[0].alt_departure_times, ["21:50"])

    def test_ryanair_ignores_unavailable_and_zero_fares(self) -> None:
        provider = RyanairProvider()
        currency = CurrencyConverter(fetch_live=False)
        airports = {"BGY": AirportInfo("BGY", "Milan Bergamo", "Bergamo", "Italy", timezone="Europe/Rome")}
        payload = {
            "fares": [
                {
                    "outbound": {
                        "arrivalAirport": {"iataCode": "BGY", "name": "Milan Bergamo"},
                        "departureDate": "2026-12-18T07:00:00",
                        "arrivalDate": "2026-12-18T08:10:00",
                        "price": {"value": 0.0, "currencyCode": "EUR"},
                    },
                    "inbound": {
                        "departureDate": "2026-12-20T20:00:00",
                        "arrivalDate": "2026-12-20T23:05:00",
                        "price": {"value": 19.99, "currencyCode": "EUR"},
                    },
                    "summary": {"price": {"value": 19.99, "currencyCode": "EUR"}},
                },
                {
                    "outbound": {
                        "unavailable": True,
                        "arrivalAirport": {"iataCode": "BGY", "name": "Milan Bergamo"},
                        "departureDate": "2026-12-18T07:00:00",
                        "arrivalDate": "2026-12-18T08:10:00",
                        "price": {"value": 15.0, "currencyCode": "EUR"},
                    },
                    "inbound": {
                        "departureDate": "2026-12-20T20:00:00",
                        "arrivalDate": "2026-12-20T23:05:00",
                        "price": {"value": 19.99, "currencyCode": "EUR"},
                    },
                    "summary": {"price": {"value": 34.99, "currencyCode": "EUR"}},
                },
            ]
        }
        offers, out_legs, in_legs = provider._parse_fares(
            payload=payload,
            origin="SOF",
            out_date=date(2026, 12, 18),
            in_date=date(2026, 12, 20),
            max_price_eur=50.0,
            excluded=set(),
            currency=currency,
            airports=airports,
        )
        self.assertEqual(offers, [])
        self.assertEqual(out_legs, [])
        self.assertEqual(in_legs, [])


if __name__ == "__main__":
    unittest.main()
