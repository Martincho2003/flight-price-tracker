"""Unit tests for flight time categorization, mixed-carrier pairing, URL validation, and sorting."""

import unittest
from datetime import date, datetime

from flight_tracker.classifier import (
    classify_offer,
    is_official_airline_url,
    pair_mixed_carriers,
    process_offers,
)
from flight_tracker.config import GoodTimesConfig, load_config
from flight_tracker.models import AirportInfo, DealCategory, FlightLeg, RoundTripOffer


def _make_leg(
    airline: str,
    origin: str,
    dest: str,
    dep: datetime,
    arr: datetime,
    price: float,
    url: str,
) -> FlightLeg:
    return FlightLeg(
        airline=airline,
        flight_number=None,
        origin=origin,
        destination=dest,
        departure_dt=dep,
        arrival_dt=arr,
        arrival_estimated=False,
        duration_minutes=120,
        price_eur=price,
        original_price=price,
        original_currency="EUR",
        booking_url=url,
        provider=airline,
    )


def _make_offer(out_dep: datetime, in_dep: datetime, price: float, url: str) -> RoundTripOffer:
    out_leg = _make_leg(
        "Ryanair",
        "SOF",
        "BGY",
        out_dep,
        out_dep.replace(hour=(out_dep.hour + 1) % 24),
        price / 2,
        url,
    )
    in_leg = _make_leg(
        "Ryanair",
        "BGY",
        "SOF",
        in_dep,
        in_dep.replace(hour=(in_dep.hour + 2) % 24),
        price / 2,
        url,
    )
    return RoundTripOffer(
        outbound=out_leg,
        inbound=in_leg,
        destination_info=AirportInfo(iata="BGY", name="Milan Bergamo", city="Bergamo", country="Italy"),
        total_price_eur=price,
        nights=(in_dep.date() - out_dep.date()).days,
        workdays_needed=1,
        effective_hours_at_destination=48.0,
        effective_hours_estimated=False,
        category=DealCategory.NORMAL,
        booking_urls=[("Резервирай в Ryanair", url)],
        sources=["Ryanair"],
    )


class TestClassifier(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = GoodTimesConfig()
        self.ryanair_url = "https://www.ryanair.com/gb/en/trip/flights/select?originIata=SOF&destinationIata=BGY"

    def test_very_good_combinations(self) -> None:
        # Friday morning + Sunday evening -> VERY_GOOD
        o1 = _make_offer(datetime(2026, 12, 4, 7, 15), datetime(2026, 12, 6, 20, 30), 35.0, self.ryanair_url)
        self.assertEqual(classify_offer(o1, self.cfg), DealCategory.VERY_GOOD)

        # Friday after 17:00 + Sunday evening -> VERY_GOOD
        o2 = _make_offer(datetime(2026, 12, 4, 17, 0), datetime(2026, 12, 6, 19, 10), 40.0, self.ryanair_url)
        self.assertEqual(classify_offer(o2, self.cfg), DealCategory.VERY_GOOD)

        # Thursday morning + Sunday late -> VERY_GOOD
        o3 = _make_offer(datetime(2026, 12, 3, 6, 40), datetime(2026, 12, 6, 22, 0), 42.0, self.ryanair_url)
        self.assertEqual(classify_offer(o3, self.cfg), DealCategory.VERY_GOOD)

    def test_normal_combinations(self) -> None:
        # Friday midday (14:00) + Sunday evening -> NORMAL
        o1 = _make_offer(datetime(2026, 12, 4, 14, 0), datetime(2026, 12, 6, 20, 0), 30.0, self.ryanair_url)
        self.assertEqual(classify_offer(o1, self.cfg), DealCategory.NORMAL)

        # Friday early + Sunday morning return (10:00) -> NORMAL
        o2 = _make_offer(datetime(2026, 12, 4, 7, 0), datetime(2026, 12, 6, 10, 0), 30.0, self.ryanair_url)
        self.assertEqual(classify_offer(o2, self.cfg), DealCategory.NORMAL)

        # Saturday evening departure (not Friday!) -> NORMAL
        o3 = _make_offer(datetime(2026, 12, 5, 19, 0), datetime(2026, 12, 7, 21, 0), 30.0, self.ryanair_url)
        self.assertEqual(classify_offer(o3, self.cfg), DealCategory.NORMAL)

    def test_official_url_enforcement_and_sorting(self) -> None:
        self.assertTrue(is_official_airline_url("https://www.ryanair.com/gb/en/trip/flights/select"))
        self.assertTrue(is_official_airline_url("https://www.wizzair.com/en-gb/booking/select-flight/SOF/BGY"))
        self.assertFalse(is_official_airline_url("https://www.google.com/travel/flights"))
        self.assertFalse(is_official_airline_url("https://www.kiwi.com/en/search/results"))

        bad_offer = _make_offer(
            datetime(2026, 12, 4, 7, 0),
            datetime(2026, 12, 6, 20, 0),
            20.0,
            "https://www.kiwi.com/fake",
        )
        good_expensive = _make_offer(
            datetime(2026, 12, 4, 8, 0),
            datetime(2026, 12, 6, 21, 0),
            45.0,
            self.ryanair_url,
        )
        normal_cheap = _make_offer(
            datetime(2026, 12, 4, 13, 0),
            datetime(2026, 12, 6, 11, 0),
            25.0,
            self.ryanair_url,
        )
        over_budget = _make_offer(
            datetime(2026, 12, 4, 7, 0),
            datetime(2026, 12, 6, 20, 0),
            55.0,
            self.ryanair_url,
        )

        result = process_offers([bad_offer, normal_cheap, good_expensive, over_budget], self.cfg, 50.0)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].category, DealCategory.VERY_GOOD)
        self.assertEqual(result[0].total_price_eur, 45.0)
        self.assertEqual(result[1].category, DealCategory.NORMAL)
        self.assertEqual(result[1].total_price_eur, 25.0)

    def test_mixed_carrier_pairing(self) -> None:
        out_leg = _make_leg(
            "Ryanair",
            "SOF",
            "BGY",
            datetime(2026, 12, 4, 18, 0),
            datetime(2026, 12, 4, 19, 10),
            19.99,
            "https://www.ryanair.com/gb/en/trip/flights/select?originIata=SOF&destinationIata=BGY",
        )
        in_leg = _make_leg(
            "Wizz Air",
            "BGY",
            "SOF",
            datetime(2026, 12, 6, 21, 0),
            datetime(2026, 12, 7, 0, 5),
            24.99,
            "https://www.wizzair.com/en-gb/booking/select-flight/BGY/SOF/2026-12-06/null/1/0/0/null",
        )
        airports = {"BGY": AirportInfo(iata="BGY", name="Bergamo", city="Milan", country="Italy", timezone="Europe/Rome")}
        mixed = pair_mixed_carriers([out_leg], [in_leg], [(date(2026, 12, 4), date(2026, 12, 6))], 50.0, airports)
        self.assertEqual(len(mixed), 1)
        self.assertEqual(mixed[0].total_price_eur, 44.98)
        self.assertEqual(len(mixed[0].booking_urls), 2)

    def test_zero_price_and_ambiguous_multi_flight_classification(self) -> None:
        zero_offer = _make_offer(
            datetime(2026, 12, 4, 7, 0),
            datetime(2026, 12, 6, 20, 0),
            0.0,
            self.ryanair_url,
        )
        self.assertEqual(process_offers([zero_offer], self.cfg, 50.0), [])

        # Mixed return times [08:20, 21:50] -> NOT guaranteed late -> NORMAL
        mixed_times = _make_offer(
            datetime(2026, 12, 4, 6, 30),
            datetime(2026, 12, 6, 8, 20),
            35.0,
            self.ryanair_url,
        )
        mixed_times.inbound.alt_departure_times = ["21:50"]
        self.assertEqual(classify_offer(mixed_times, self.cfg), DealCategory.NORMAL)

        # Both return times >= 17:00 ([18:30, 21:50]) -> VERY_GOOD
        all_late = _make_offer(
            datetime(2026, 12, 4, 6, 30),
            datetime(2026, 12, 6, 18, 30),
            35.0,
            self.ryanair_url,
        )
        all_late.inbound.alt_departure_times = ["21:50"]
        self.assertEqual(classify_offer(all_late, self.cfg), DealCategory.VERY_GOOD)

    def test_country_price_override_for_spain(self) -> None:
        cfg = load_config("config.yaml")
        self.assertEqual(cfg.max_price_eur, 40.0)
        self.assertEqual(cfg.max_price_for_country("Spain"), 50.0)
        self.assertEqual(cfg.max_price_for_country("Italy"), 40.0)

        italy_over = _make_offer(
            datetime(2026, 12, 4, 7, 0),
            datetime(2026, 12, 6, 20, 0),
            46.0,
            self.ryanair_url,
        )
        italy_ok = _make_offer(
            datetime(2026, 12, 4, 7, 0),
            datetime(2026, 12, 6, 20, 0),
            39.0,
            self.ryanair_url,
        )
        spain_ok = _make_offer(
            datetime(2026, 12, 4, 7, 0),
            datetime(2026, 12, 6, 20, 0),
            46.0,
            self.ryanair_url,
        )
        spain_ok.outbound.destination = "BCN"
        spain_ok.inbound.origin = "BCN"
        spain_ok.destination_info = AirportInfo("BCN", "Barcelona", "Barcelona", "Spain")

        res = process_offers(
            [italy_over, italy_ok, spain_ok],
            cfg.good_times,
            cfg.max_price_eur,
            max_price_by_country_eur=cfg.max_price_by_country_eur,
        )
        self.assertEqual(len(res), 2)
        self.assertEqual({(o.destination_info.country, o.total_price_eur) for o in res}, {("Italy", 39.0), ("Spain", 46.0)})

        # Mixed carrier pairing also respects Spain override
        out_es = _make_leg("Ryanair", "SOF", "BCN", datetime(2026, 12, 4, 7, 0), datetime(2026, 12, 4, 9, 0), 23.0, self.ryanair_url)
        in_es = _make_leg("Wizz Air", "BCN", "SOF", datetime(2026, 12, 6, 20, 0), datetime(2026, 12, 6, 23, 0), 23.0, "https://www.wizzair.com/en-gb/booking/select-flight/BCN/SOF/2026-12-06/null/1/0/0/null")
        out_it = _make_leg("Ryanair", "SOF", "BGY", datetime(2026, 12, 4, 7, 0), datetime(2026, 12, 4, 8, 10), 23.0, self.ryanair_url)
        in_it = _make_leg("Wizz Air", "BGY", "SOF", datetime(2026, 12, 6, 20, 0), datetime(2026, 12, 6, 23, 0), 23.0, "https://www.wizzair.com/en-gb/booking/select-flight/BGY/SOF/2026-12-06/null/1/0/0/null")
        airports = {
            "BCN": AirportInfo("BCN", "Barcelona", "Barcelona", "Spain"),
            "BGY": AirportInfo("BGY", "Bergamo", "Bergamo", "Italy"),
        }
        mixed = pair_mixed_carriers(
            [out_es, out_it],
            [in_es, in_it],
            [(date(2026, 12, 4), date(2026, 12, 6))],
            cfg.max_price_eur,
            airports,
            max_price_by_country_eur=cfg.max_price_by_country_eur,
        )
        self.assertEqual(len(mixed), 1)
        self.assertEqual(mixed[0].destination_info.iata, "BCN")


if __name__ == "__main__":
    unittest.main()
