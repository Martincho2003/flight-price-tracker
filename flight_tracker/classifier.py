"""Time-based categorization, mixed-carrier pairing, official-URL validation, and sorting."""

from __future__ import annotations

from datetime import date, datetime
from urllib.parse import urlparse

from flight_tracker.config import GoodTimesConfig
from flight_tracker.holidays_bg import count_workdays, trip_holiday_names
from flight_tracker.models import AirportInfo, DealCategory, FlightLeg, RoundTripOffer
from flight_tracker.providers.base import compute_effective_hours
from flight_tracker.schedule import is_good_outbound, is_good_return

OFFICIAL_AIRLINE_DOMAINS: dict[str, tuple[str, ...]] = {
    "ryanair": ("ryanair.com", "www.ryanair.com"),
    "wizz air": ("wizzair.com", "www.wizzair.com"),
    "wizzair": ("wizzair.com", "www.wizzair.com"),
}


def is_official_airline_url(url: str, airline: str | None = None) -> bool:
    """Verify that `url` points directly to an official airline domain (never an OTA/aggregator)."""
    parsed = urlparse(url.strip())
    if parsed.scheme != "https" or not parsed.netloc:
        return False
    host = parsed.netloc.lower()
    if airline:
        allowed = OFFICIAL_AIRLINE_DOMAINS.get(airline.strip().lower(), ())
        return any(host == d or host.endswith(f".{d}") for d in allowed)
    all_domains = tuple(d for domains in OFFICIAL_AIRLINE_DOMAINS.values() for d in domains)
    return any(host == d or host.endswith(f".{d}") for d in all_domains)


def _all_leg_times_good(leg: FlightLeg, is_outbound: bool, cfg: GoodTimesConfig) -> bool:
    """Return True if the leg's departure (and all same-day alternatives, if ambiguous) is good."""
    checker = is_good_outbound if is_outbound else is_good_return
    if not checker(leg.departure_dt, cfg):
        return False
    for alt_hhmm in leg.alt_departure_times:
        hour, minute = (int(p) for p in alt_hhmm.split(":"))
        alt_dt = datetime.combine(leg.departure_dt.date(), leg.departure_dt.time().replace(hour=hour, minute=minute))
        if not checker(alt_dt, cfg):
            return False
    return True


def classify_offer(offer: RoundTripOffer, cfg: GoodTimesConfig) -> DealCategory:
    """Classify an offer into VERY_GOOD or NORMAL based on outbound & return times."""
    if _all_leg_times_good(offer.outbound, True, cfg) and _all_leg_times_good(
        offer.inbound, False, cfg
    ):
        return DealCategory.VERY_GOOD
    return DealCategory.NORMAL


def _max_price_for_country(
    country: str | None,
    default_max: float,
    overrides: dict[str, float] | None,
) -> float:
    if country and overrides:
        val = overrides.get(country.strip().lower())
        if val is not None:
            return val
    return default_max


def pair_mixed_carriers(
    outbound_legs: list[FlightLeg],
    inbound_legs: list[FlightLeg],
    weekend_pairs: list[tuple[date, date]],
    max_price_eur: float,
    airports: dict[str, AirportInfo],
    max_price_by_country_eur: dict[str, float] | None = None,
) -> list[RoundTripOffer]:
    """Combine one-way legs from different airlines to the same airport/city under max_price_eur."""
    valid_pairs = set(weekend_pairs)

    out_index: dict[tuple[str, date], list[FlightLeg]] = {}
    for leg in outbound_legs:
        out_index.setdefault((leg.destination.upper(), leg.departure_dt.date()), []).append(leg)

    in_index: dict[tuple[str, date], list[FlightLeg]] = {}
    for leg in inbound_legs:
        in_index.setdefault((leg.origin.upper(), leg.departure_dt.date()), []).append(leg)

    mixed_offers: list[RoundTripOffer] = []
    for out_d, in_d in valid_pairs:
        nights = (in_d - out_d).days
        # Group by destination IATA first (same airport, different airlines)
        dest_iatas = {dest for (dest, d) in out_index if d == out_d} & {
            dest for (dest, d) in in_index if d == in_d
        }
        for dest in dest_iatas:
            for o_leg in out_index[(dest, out_d)]:
                for i_leg in in_index[(dest, in_d)]:
                    if o_leg.airline.lower() == i_leg.airline.lower():
                        continue
                    if o_leg.price_eur <= 0 or i_leg.price_eur <= 0:
                        continue
                    dest_info = airports.get(dest) or AirportInfo(
                        iata=dest, name=dest, city=dest, country=""
                    )
                    dest_max = _max_price_for_country(
                        dest_info.country, max_price_eur, max_price_by_country_eur
                    )
                    total_eur = round(o_leg.price_eur + i_leg.price_eur, 2)
                    if total_eur <= 0 or total_eur > dest_max:
                        continue
                    eff_hours = compute_effective_hours(
                        o_leg.arrival_dt, i_leg.departure_dt, dest_info.timezone
                    )
                    sources = sorted({o_leg.provider, i_leg.provider})
                    mixed_offers.append(
                        RoundTripOffer(
                            outbound=o_leg,
                            inbound=i_leg,
                            destination_info=dest_info,
                            total_price_eur=total_eur,
                            nights=nights,
                            workdays_needed=count_workdays(out_d, in_d),
                            effective_hours_at_destination=eff_hours,
                            effective_hours_estimated=(
                                o_leg.arrival_estimated or i_leg.arrival_estimated
                            ),
                            category=DealCategory.NORMAL,
                            booking_urls=[
                                (f"Отиване ({o_leg.airline})", o_leg.booking_url),
                                (f"Връщане ({i_leg.airline})", i_leg.booking_url),
                            ],
                            sources=sources,
                            holiday_names=trip_holiday_names(out_d, in_d),
                        )
                    )

    return mixed_offers


def process_offers(
    offers: list[RoundTripOffer],
    good_times: GoodTimesConfig,
    max_price_eur: float,
    max_price_by_country_eur: dict[str, float] | None = None,
) -> list[RoundTripOffer]:
    """Filter official URLs & max price, deduplicate, classify, and sort offers."""
    deduped: dict[str, RoundTripOffer] = {}

    for offer in offers:
        dest_max = _max_price_for_country(
            offer.destination_info.country, max_price_eur, max_price_by_country_eur
        )
        if (
            offer.outbound.price_eur <= 0
            or offer.inbound.price_eur <= 0
            or offer.total_price_eur <= 0
            or offer.total_price_eur > dest_max
        ):
            continue
        if not offer.booking_urls or not all(
            is_official_airline_url(url) for _, url in offer.booking_urls
        ):
            continue

        offer.category = classify_offer(offer, good_times)
        key = offer.unique_key()
        existing = deduped.get(key)
        if existing is None:
            deduped[key] = offer
        else:
            merged_sources = sorted(set(existing.sources) | set(offer.sources))
            if offer.total_price_eur < existing.total_price_eur:
                offer.sources = merged_sources
                deduped[key] = offer
            else:
                existing.sources = merged_sources

    return sorted(
        deduped.values(),
        key=lambda o: (
            0 if o.category == DealCategory.VERY_GOOD else 1,
            o.total_price_eur,
            o.outbound.departure_dt,
            -(o.effective_hours_at_destination or 0.0),
        ),
    )
