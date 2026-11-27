"""Regression tests for provider fare parsing (Wizz Air checkPrice & Ryanair zero/unavailable)."""

import unittest
from datetime import date
from unittest.mock import MagicMock, patch

from flight_tracker.config import AppConfig, GoodTimesConfig, ProviderConfig, ProvidersConfig, load_config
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

    def test_wizzair_skips_fake_mac_stations_and_strips_names(self) -> None:
        provider = WizzAirProvider()
        session = MagicMock()
        map_resp = MagicMock()
        map_resp.json.return_value = {
            "cities": [
                {
                    "iata": "SOF",
                    "latitude": 42.69,
                    "longitude": 23.41,
                    "connections": [{"iata": "LON"}, {"iata": "LTN"}, {"iata": "WAW"}, {"iata": "AUH"}],
                },
                {"iata": "LON", "isFakeStation": True, "shortName": "London (All)", "countryName": "United Kingdom"},
                {"iata": "LTN", "isFakeStation": False, "shortName": "London Luton", "countryName": "United Kingdom", "latitude": 51.87, "longitude": -0.36},
                {"iata": "WAW", "isFakeStation": False, "shortName": "Warsaw Chopin\r\n", "countryName": "Poland", "latitude": 52.16, "longitude": 20.96},
                {"iata": "AUH", "isFakeStation": False, "shortName": "Abu Dhabi", "countryName": "United Arab Emirates"},
            ]
        }
        session.get.return_value = map_resp

        airports, dests, _ = provider._fetch_routes(
            session=session,
            api_url="https://be.wizzair.com/29.27.0/Api",
            origin="SOF",
            excluded={"AUH"},
            known_airports={},
            timeout_sec=10,
        )
        self.assertEqual(dests, ["LTN", "WAW"])
        self.assertEqual(airports["WAW"].city, "Warsaw Chopin")

    def test_wizzair_rate_limit_backoff_retries_and_succeeds(self) -> None:
        cfg = AppConfig(
            max_price_eur=40.0,
            providers=ProvidersConfig(
                wizzair=ProviderConfig(
                    enabled=True,
                    max_workers=1,
                    request_delay_sec=0.0,
                    request_jitter_sec=0.0,
                    rate_limit_backoff_sec=10.0,
                    max_rate_limit_retries=2,
                    max_rate_limit_pauses=3,
                    chunk_days=40,
                )
            ),
        )
        session = MagicMock()
        home_resp = MagicMock(text='apiUrl:"https://be.wizzair.com/29.27.0/Api"')
        map_resp = MagicMock()
        map_resp.json.return_value = {
            "cities": [
                {"iata": "SOF", "latitude": 42.69, "longitude": 23.41, "connections": [{"iata": "BUD"}]},
                {"iata": "BUD", "isFakeStation": False, "shortName": "Budapest", "countryName": "Hungary", "latitude": 47.43, "longitude": 19.26},
            ]
        }
        session.get.side_effect = [home_resp, map_resp]

        rl_resp = MagicMock(status_code=503, headers={"rate-limit": "ip"})
        ok_resp = MagicMock(status_code=200, headers={})
        ok_resp.json.return_value = {
            "outboundFlights": [
                {
                    "departureStation": "SOF",
                    "arrivalStation": "BUD",
                    "price": {"amount": 15.0, "currencyCode": "EUR"},
                    "priceType": "price",
                    "departureDates": ["2026-12-04T07:10:00"],
                }
            ],
            "returnFlights": [
                {
                    "departureStation": "BUD",
                    "arrivalStation": "SOF",
                    "price": {"amount": 20.0, "currencyCode": "EUR"},
                    "priceType": "price",
                    "departureDates": ["2026-12-06T20:30:00"],
                }
            ],
        }
        session.post.side_effect = [rl_resp, ok_resp]

        provider = WizzAirProvider()
        with (
            patch("flight_tracker.providers.wizzair.build_session", return_value=session),
            patch("flight_tracker.providers.wizzair.time.sleep") as mock_sleep,
        ):
            res = provider.fetch_weekend_deals(
                config=cfg,
                weekend_pairs=[(date(2026, 12, 4), date(2026, 12, 6))],
                currency=CurrencyConverter(fetch_live=False),
            )
        self.assertTrue(res.status.ok)
        self.assertEqual(len(res.offers), 1)
        self.assertEqual(res.offers[0].total_price_eur, 35.0)
        mock_sleep.assert_called_once_with(10.0)

    def test_config_loads_excluded_and_wizz_backoff(self) -> None:
        cfg = load_config("config.yaml")
        self.assertEqual(cfg.excluded_destinations, {"AUH", "HRG", "SSH", "RAK", "TLV"})
        self.assertEqual(cfg.providers.wizzair.request_delay_sec, 0.9)
        self.assertEqual(cfg.providers.wizzair.rate_limit_backoff_sec, 25.0)
        self.assertEqual(cfg.providers.wizzair.max_rate_limit_retries, 2)


if __name__ == "__main__":
    unittest.main()
