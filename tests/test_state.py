"""Unit tests for seen-flights state persistence, price-drop thresholds, and pruning."""

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from flight_tracker.models import AirportInfo, DealCategory, FlightLeg, NotificationReason, RoundTripOffer
from flight_tracker.state import StateStore


def _sample_offer(price: float, dep_date: date = date(2026, 12, 11)) -> RoundTripOffer:
    dep = datetime(dep_date.year, dep_date.month, dep_date.day, 7, 30)
    ret = datetime(dep_date.year, dep_date.month, dep_date.day + 2, 20, 30)
    url = "https://www.ryanair.com/gb/en/trip/flights/select?originIata=SOF&destinationIata=BGY"
    out_leg = FlightLeg("Ryanair", "FR1", "SOF", "BGY", dep, dep, False, 120, price / 2, price / 2, "EUR", url, "Ryanair")
    in_leg = FlightLeg("Ryanair", "FR2", "BGY", "SOF", ret, ret, False, 120, price / 2, price / 2, "EUR", url, "Ryanair")
    return RoundTripOffer(
        outbound=out_leg,
        inbound=in_leg,
        destination_info=AirportInfo(iata="BGY", name="Bergamo", city="Milan", country="Italy"),
        total_price_eur=price,
        nights=2,
        workdays_needed=1,
        effective_hours_at_destination=59.0,
        effective_hours_estimated=False,
        category=DealCategory.VERY_GOOD,
        booking_urls=[("Резервирай в Ryanair", url)],
        sources=["Ryanair"],
    )


class TestStateStore(unittest.TestCase):
    def test_new_and_price_drop_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "seen_flights.json"
            store = StateStore.load(state_path)

            offer = _sample_offer(45.0)
            # First time -> NEW
            notifiable = store.filter_notifiable_offers([offer], min_drop_eur=2.0, min_drop_pct=5.0)
            self.assertEqual(len(notifiable), 1)
            self.assertEqual(notifiable[0].notification_reason, NotificationReason.NEW)
            store.record_notified(notifiable, "2026-11-27T08:00:00+02:00")
            store.record_slot("2026-11-27T08")
            store.save()

            # Reload from disk
            reloaded = StateStore.load(state_path)
            self.assertIn("2026-11-27T08", reloaded.completed_slots)

            # Same price -> skipped
            self.assertEqual(
                reloaded.filter_notifiable_offers([_sample_offer(45.0)], 2.0, 5.0),
                [],
            )

            # Tiny drop (1.00 EUR / 2.2%) -> skipped
            self.assertEqual(
                reloaded.filter_notifiable_offers([_sample_offer(44.0)], 2.0, 5.0),
                [],
            )

            # Meaningful drop (3.00 EUR / 6.7%) -> PRICE_DROP
            dropped = reloaded.filter_notifiable_offers([_sample_offer(42.0)], 2.0, 5.0)
            self.assertEqual(len(dropped), 1)
            self.assertEqual(dropped[0].notification_reason, NotificationReason.PRICE_DROP)
            self.assertEqual(dropped[0].previous_price_eur, 45.0)

            # force_send returns unchanged offers as FORCED
            forced = reloaded.filter_notifiable_offers([_sample_offer(45.0)], 2.0, 5.0, force_send=True)
            self.assertEqual(len(forced), 1)
            self.assertEqual(forced[0].notification_reason, NotificationReason.FORCED)

    def test_prune_expired(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = StateStore(path=Path(tmpdir) / "seen.json")
            past = _sample_offer(30.0, dep_date=date(2026, 11, 20))
            future = _sample_offer(30.0, dep_date=date(2026, 12, 11))
            store.record_notified([past, future], "2026-11-15T08:00:00+02:00")
            store.completed_slots.update({"2026-11-20T08", "2026-11-27T08"})

            removed = store.prune_expired(date(2026, 11, 27))
            self.assertEqual(removed, 1)
            self.assertNotIn(past.unique_key(), store.offers)
            self.assertIn(future.unique_key(), store.offers)
            self.assertNotIn("2026-11-20T08", store.completed_slots)
            self.assertIn("2026-11-27T08", store.completed_slots)

    def test_old_state_version_resets_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "seen_flights.json"
            state_path.write_text(
                '{"version": 1, "completed_slots": ["2026-11-27T08"], "offers": {"old": {"price_eur": 0.0}}}',
                encoding="utf-8",
            )
            store = StateStore.load(state_path)
            self.assertEqual(store.offers, {})
            self.assertEqual(store.completed_slots, set())


if __name__ == "__main__":
    unittest.main()
