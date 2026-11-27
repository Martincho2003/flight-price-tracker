"""Unit tests for HTML and plain-text email generation."""

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from flight_tracker.emailer import build_email_bodies
from flight_tracker.models import (
    AirportInfo,
    DealCategory,
    FlightLeg,
    NotificationReason,
    ProviderStatus,
    RoundTripOffer,
)


class TestEmailer(unittest.TestCase):
    def test_email_renders_sections_and_official_links(self) -> None:
        ryanair_url = "https://www.ryanair.com/gb/en/trip/flights/select?originIata=SOF&destinationIata=BGY"
        wizz_url = "https://www.wizzair.com/en-gb/booking/select-flight/SOF/TIA/2026-12-12/2026-12-14/1/0/0/null"

        top_offer = RoundTripOffer(
            outbound=FlightLeg(
                "Ryanair", "FR3438", "SOF", "BGY",
                datetime(2026, 12, 4, 7, 25), datetime(2026, 12, 4, 8, 30),
                False, 125, 19.99, 19.99, "EUR", ryanair_url, "Ryanair",
            ),
            inbound=FlightLeg(
                "Ryanair", "FR3439", "BGY", "SOF",
                datetime(2026, 12, 6, 20, 15), datetime(2026, 12, 6, 23, 15),
                False, 120, 18.00, 18.00, "EUR", ryanair_url, "Ryanair",
            ),
            destination_info=AirportInfo("BGY", "Milan Bergamo", "Bergamo", "Italy"),
            total_price_eur=37.99,
            nights=2,
            workdays_needed=1,
            effective_hours_at_destination=59.8,
            effective_hours_estimated=False,
            category=DealCategory.VERY_GOOD,
            booking_urls=[("Резервирай в Ryanair", ryanair_url)],
            sources=["Ryanair"],
            holiday_names=["Великден"],
            notification_reason=NotificationReason.NEW,
        )

        normal_offer = RoundTripOffer(
            outbound=FlightLeg(
                "Wizz Air", None, "SOF", "TIA",
                datetime(2026, 12, 12, 14, 0), datetime(2026, 12, 12, 14, 30),
                True, 90, 22.0, 22.0, "EUR", wizz_url, "Wizz Air",
            ),
            inbound=FlightLeg(
                "Wizz Air", None, "TIA", "SOF",
                datetime(2026, 12, 14, 11, 0), datetime(2026, 12, 14, 13, 30),
                True, 90, 22.0, 22.0, "EUR", wizz_url, "Wizz Air",
            ),
            destination_info=AirportInfo("TIA", "Tirana", "Tirana", "Albania"),
            total_price_eur=44.0,
            nights=2,
            workdays_needed=1,
            effective_hours_at_destination=44.5,
            effective_hours_estimated=True,
            category=DealCategory.NORMAL,
            booking_urls=[("Резервирай в Wizz Air", wizz_url)],
            sources=["Wizz Air"],
            notification_reason=NotificationReason.PRICE_DROP,
            previous_price_eur=49.0,
        )

        statuses = [
            ProviderStatus(name="Ryanair", enabled=True, ok=True, offers_found=1),
            ProviderStatus(name="Wizz Air", enabled=True, ok=True, offers_found=1),
        ]
        checked_at = datetime(2026, 11, 27, 18, 0, tzinfo=ZoneInfo("Europe/Sofia"))
        subject, html_body, text_body = build_email_bodies([top_offer, normal_offer], statuses, checked_at)

        self.assertIn("2 уикенд полета от София", subject)
        self.assertIn("37.99 EUR", subject)
        self.assertIn("1 топ", subject)

        self.assertIn("Много добри оферти", html_body)
        self.assertIn("Нормални оферти", html_body)
        self.assertIn("НОВА", html_body)
        self.assertIn("49.00 → 44.00 EUR", html_body)
        self.assertIn("Великден", html_body)
        self.assertIn("https://www.ryanair.com/", html_body)
        self.assertIn("https://www.wizzair.com/", html_body)
        self.assertNotIn("google.com/travel/flights", html_body)
        self.assertIn("Bergamo (BGY)", text_body)


if __name__ == "__main__":
    unittest.main()
