"""Ryanair direct flight provider using official Ryanair public fare-finder APIs."""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime

from flight_tracker.config import AppConfig
from flight_tracker.currency import CurrencyConverter
from flight_tracker.holidays_bg import count_workdays, trip_holiday_names
from flight_tracker.models import (
    AirportInfo,
    DealCategory,
    FlightLeg,
    ProviderStatus,
    RoundTripOffer,
)
from flight_tracker.providers.base import (
    ORIGIN_TIMEZONE,
    FlightProvider,
    ProviderResult,
    build_session,
    compute_effective_hours,
    compute_flight_duration_minutes,
)

logger = logging.getLogger(__name__)

RYANAIR_ROUTES_URL = "https://www.ryanair.com/api/views/locate/searchWidget/routes/en/airport/{origin}"
RYANAIR_ROUNDTRIP_URL = "https://www.ryanair.com/api/farfnd/v4/roundTripFares"


def ryanair_roundtrip_booking_url(origin: str, dest: str, out_date: date, in_date: date) -> str:
    """Build official Ryanair website booking link for a direct round-trip flight."""
    return (
        "https://www.ryanair.com/gb/en/trip/flights/select"
        f"?adults=1&teens=0&children=0&infants=0"
        f"&dateOut={out_date.isoformat()}&dateIn={in_date.isoformat()}"
        f"&isConnectedFlight=false&discount=0&promoCode="
        f"&isReturn=true&originIata={origin.upper()}&destinationIata={dest.upper()}"
    )


def ryanair_oneway_booking_url(origin: str, dest: str, dep_date: date) -> str:
    """Build official Ryanair website booking link for a direct one-way flight."""
    return (
        "https://www.ryanair.com/gb/en/trip/flights/select"
        f"?adults=1&teens=0&children=0&infants=0"
        f"&dateOut={dep_date.isoformat()}"
        f"&isConnectedFlight=false&discount=0&promoCode="
        f"&isReturn=false&originIata={origin.upper()}&destinationIata={dest.upper()}"
    )


class RyanairProvider(FlightProvider):
    """Fetches direct weekend round-trip fares directly from ryanair.com."""

    name = "Ryanair"

    def fetch_weekend_deals(
        self,
        config: AppConfig,
        weekend_pairs: list[tuple[date, date]],
        currency: CurrencyConverter,
        known_airports: dict[str, AirportInfo] | None = None,
    ) -> ProviderResult:
        started = time.monotonic()
        p_cfg = config.providers.ryanair
        if not p_cfg.enabled:
            return ProviderResult(
                status=ProviderStatus(name=self.name, enabled=False, ok=True, duration_sec=0.0)
            )

        session = build_session("https://www.ryanair.com")
        airports: dict[str, AirportInfo] = {}

        try:
            airports = self._fetch_routes(session, config.origin, p_cfg.timeout_sec)
        except Exception as exc:
            logger.warning("Ryanair route metadata fetch failed (continuing without tz map): %s", exc)

        offers: list[RoundTripOffer] = []
        outbound_legs: list[FlightLeg] = []
        inbound_legs: list[FlightLeg] = []
        errors: list[str] = []

        def _query_pair(pair: tuple[date, date]) -> tuple[list[RoundTripOffer], list[FlightLeg], list[FlightLeg]]:
            out_d, in_d = pair
            nights = (in_d - out_d).days
            if p_cfg.request_delay_sec > 0:
                time.sleep(p_cfg.request_delay_sec)
            params = {
                "departureAirportIataCode": config.origin,
                "outboundDepartureDateFrom": out_d.isoformat(),
                "outboundDepartureDateTo": out_d.isoformat(),
                "inboundDepartureDateFrom": in_d.isoformat(),
                "inboundDepartureDateTo": in_d.isoformat(),
                "durationFrom": nights,
                "durationTo": nights,
                "currency": "EUR",
                "market": "en-gb",
            }
            resp = session.get(RYANAIR_ROUNDTRIP_URL, params=params, timeout=p_cfg.timeout_sec)
            resp.raise_for_status()
            payload = resp.json()
            return self._parse_fares(
                payload=payload,
                origin=config.origin,
                out_date=out_d,
                in_date=in_d,
                max_price_eur=config.max_price_eur,
                excluded=config.excluded_destinations,
                currency=currency,
                airports=airports,
                max_price_by_country_eur=config.max_price_by_country_eur,
            )

        try:
            with ThreadPoolExecutor(max_workers=max(1, p_cfg.max_workers)) as pool:
                futures = {pool.submit(_query_pair, pair): pair for pair in weekend_pairs}
                for fut in as_completed(futures):
                    try:
                        pair_offers, pair_out, pair_in = fut.result()
                        offers.extend(pair_offers)
                        outbound_legs.extend(pair_out)
                        inbound_legs.extend(pair_in)
                    except Exception as exc:
                        pair = futures[fut]
                        errors.append(f"{pair[0]}..{pair[1]}: {exc}")
        except Exception as exc:
            elapsed = round(time.monotonic() - started, 2)
            return ProviderResult(
                airports=airports,
                status=ProviderStatus(
                    name=self.name,
                    enabled=True,
                    ok=False,
                    error=str(exc),
                    duration_sec=elapsed,
                ),
            )

        elapsed = round(time.monotonic() - started, 2)
        err_msg = None
        ok = True
        if errors:
            err_msg = f"{len(errors)}/{len(weekend_pairs)} запитвания неуспешни ({errors[0]})"
            ok = len(errors) < len(weekend_pairs)

        return ProviderResult(
            offers=offers,
            outbound_legs=outbound_legs,
            inbound_legs=inbound_legs,
            airports=airports,
            status=ProviderStatus(
                name=self.name,
                enabled=True,
                ok=ok,
                offers_found=len(offers),
                legs_found=len(outbound_legs) + len(inbound_legs),
                error=err_msg,
                duration_sec=elapsed,
            ),
        )

    def _fetch_routes(self, session, origin: str, timeout_sec: int) -> dict[str, AirportInfo]:
        resp = session.get(RYANAIR_ROUTES_URL.format(origin=origin), timeout=timeout_sec)
        resp.raise_for_status()
        routes = resp.json()
        airports: dict[str, AirportInfo] = {}
        for item in routes:
            ap = item.get("arrivalAirport") or {}
            iata = str(ap.get("code") or "").upper()
            if not iata:
                continue
            city_obj = ap.get("city") or {}
            country_obj = ap.get("country") or {}
            coords = ap.get("coordinates") or {}
            airports[iata] = AirportInfo(
                iata=iata,
                name=str(ap.get("name") or iata),
                city=str(city_obj.get("name") or ap.get("name") or iata),
                country=str(country_obj.get("name") or ""),
                timezone=ap.get("timeZone"),
                lat=coords.get("latitude"),
                lon=coords.get("longitude"),
            )
        return airports

    def _parse_fares(
        self,
        payload: dict,
        origin: str,
        out_date: date,
        in_date: date,
        max_price_eur: float,
        excluded: set[str],
        currency: CurrencyConverter,
        airports: dict[str, AirportInfo],
        max_price_by_country_eur: dict[str, float] | None = None,
    ) -> tuple[list[RoundTripOffer], list[FlightLeg], list[FlightLeg]]:
        offers: list[RoundTripOffer] = []
        out_legs: list[FlightLeg] = []
        in_legs: list[FlightLeg] = []
        nights = (in_date - out_date).days

        for fare in payload.get("fares") or []:
            out_raw = fare.get("outbound") or {}
            in_raw = fare.get("inbound") or {}
            if (
                out_raw.get("unavailable")
                or out_raw.get("soldOut")
                or in_raw.get("unavailable")
                or in_raw.get("soldOut")
            ):
                continue
            arr_ap = out_raw.get("arrivalAirport") or {}
            dest_iata = str(arr_ap.get("iataCode") or "").upper()
            if not dest_iata or dest_iata in excluded:
                continue

            dest_info = airports.get(dest_iata)
            if dest_info is None:
                city_obj = arr_ap.get("city") or {}
                dest_info = AirportInfo(
                    iata=dest_iata,
                    name=str(arr_ap.get("name") or dest_iata),
                    city=str(city_obj.get("name") or arr_ap.get("name") or dest_iata),
                    country=str(arr_ap.get("countryName") or ""),
                )
                airports[dest_iata] = dest_info

            out_price_obj = out_raw.get("price") or {}
            in_price_obj = in_raw.get("price") or {}
            sum_price_obj = (fare.get("summary") or {}).get("price") or {}

            out_orig = float(out_price_obj.get("value") or 0.0)
            out_cur = str(out_price_obj.get("currencyCode") or "EUR")
            in_orig = float(in_price_obj.get("value") or 0.0)
            in_cur = str(in_price_obj.get("currencyCode") or "EUR")

            out_eur = currency.to_eur(out_orig, out_cur)
            in_eur = currency.to_eur(in_orig, in_cur)

            if sum_price_obj.get("value") is not None:
                total_eur = currency.to_eur(
                    float(sum_price_obj["value"]),
                    str(sum_price_obj.get("currencyCode") or "EUR"),
                )
            else:
                total_eur = round(out_eur + in_eur, 2)

            if out_orig <= 0 or in_orig <= 0 or out_eur <= 0 or in_eur <= 0 or total_eur <= 0:
                continue

            out_dep = datetime.fromisoformat(out_raw["departureDate"])
            out_arr = datetime.fromisoformat(out_raw["arrivalDate"])
            in_dep = datetime.fromisoformat(in_raw["departureDate"])
            in_arr = datetime.fromisoformat(in_raw["arrivalDate"])

            out_dur = compute_flight_duration_minutes(out_dep, out_arr, ORIGIN_TIMEZONE, dest_info.timezone)
            in_dur = compute_flight_duration_minutes(in_dep, in_arr, dest_info.timezone, ORIGIN_TIMEZONE)

            out_leg = FlightLeg(
                airline="Ryanair",
                flight_number=out_raw.get("flightNumber"),
                origin=origin,
                destination=dest_iata,
                departure_dt=out_dep,
                arrival_dt=out_arr,
                arrival_estimated=False,
                duration_minutes=out_dur,
                price_eur=out_eur,
                original_price=out_orig,
                original_currency=out_cur,
                booking_url=ryanair_oneway_booking_url(origin, dest_iata, out_date),
                provider=self.name,
            )
            in_leg = FlightLeg(
                airline="Ryanair",
                flight_number=in_raw.get("flightNumber"),
                origin=dest_iata,
                destination=origin,
                departure_dt=in_dep,
                arrival_dt=in_arr,
                arrival_estimated=False,
                duration_minutes=in_dur,
                price_eur=in_eur,
                original_price=in_orig,
                original_currency=in_cur,
                booking_url=ryanair_oneway_booking_url(dest_iata, origin, in_date),
                provider=self.name,
            )

            dest_max = (max_price_by_country_eur or {}).get(
                dest_info.country.strip().lower(), max_price_eur
            )

            if out_eur <= dest_max:
                out_legs.append(out_leg)
            if in_eur <= dest_max:
                in_legs.append(in_leg)

            if total_eur <= dest_max:
                eff_hours = compute_effective_hours(out_arr, in_dep, dest_info.timezone)
                rt_url = ryanair_roundtrip_booking_url(origin, dest_iata, out_date, in_date)
                offers.append(
                    RoundTripOffer(
                        outbound=out_leg,
                        inbound=in_leg,
                        destination_info=dest_info,
                        total_price_eur=total_eur,
                        nights=nights,
                        workdays_needed=count_workdays(out_date, in_date),
                        effective_hours_at_destination=eff_hours,
                        effective_hours_estimated=False,
                        category=DealCategory.NORMAL,
                        booking_urls=[("Резервирай в Ryanair", rt_url)],
                        sources=[self.name],
                        holiday_names=trip_holiday_names(out_date, in_date),
                    )
                )

        return offers, out_legs, in_legs
