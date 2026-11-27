"""Wizz Air direct flight provider using official Wizz Air timetable & map APIs."""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta

from flight_tracker.config import AppConfig, GoodTimesConfig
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
    estimate_arrival_dt,
    estimate_flight_duration_minutes,
)

logger = logging.getLogger(__name__)

WIZZ_HOME_URL = "https://www.wizzair.com/en-gb"
_API_URL_RE = re.compile(r"https://be\.wizzair\.com/[0-9.]+/Api")

# Fallback country -> primary IANA timezone for estimating arrival times when airport tz is unknown.
_COUNTRY_TIMEZONES: dict[str, str] = {
    "Albania": "Europe/Tirane",
    "Armenia": "Asia/Yerevan",
    "Austria": "Europe/Vienna",
    "Belgium": "Europe/Brussels",
    "Bulgaria": "Europe/Sofia",
    "Cyprus": "Asia/Nicosia",
    "Czechia": "Europe/Prague",
    "Czech Republic": "Europe/Prague",
    "Denmark": "Europe/Copenhagen",
    "Egypt": "Africa/Cairo",
    "France": "Europe/Paris",
    "Georgia": "Asia/Tbilisi",
    "Germany": "Europe/Berlin",
    "Greece": "Europe/Athens",
    "Hungary": "Europe/Budapest",
    "Israel": "Asia/Jerusalem",
    "Italy": "Europe/Rome",
    "Jordan": "Asia/Amman",
    "Malta": "Europe/Malta",
    "Moldova": "Europe/Chisinau",
    "Morocco": "Africa/Casablanca",
    "Netherlands": "Europe/Amsterdam",
    "Norway": "Europe/Oslo",
    "Poland": "Europe/Warsaw",
    "Portugal": "Europe/Lisbon",
    "Romania": "Europe/Bucharest",
    "Saudi Arabia": "Asia/Riyadh",
    "Serbia": "Europe/Belgrade",
    "Slovakia": "Europe/Bratislava",
    "Spain": "Europe/Madrid",
    "Sweden": "Europe/Stockholm",
    "Switzerland": "Europe/Zurich",
    "Turkey": "Europe/Istanbul",
    "United Arab Emirates": "Asia/Dubai",
    "United Kingdom": "Europe/London",
}


def wizzair_roundtrip_booking_url(origin: str, dest: str, out_date: date, in_date: date) -> str:
    """Build official Wizz Air website booking link for a round-trip flight."""
    return (
        f"https://www.wizzair.com/en-gb/booking/select-flight/"
        f"{origin.upper()}/{dest.upper()}/{out_date.isoformat()}/{in_date.isoformat()}/1/0/0/null"
    )


def wizzair_oneway_booking_url(origin: str, dest: str, dep_date: date) -> str:
    """Build official Wizz Air website booking link for a one-way flight."""
    return (
        f"https://www.wizzair.com/en-gb/booking/select-flight/"
        f"{origin.upper()}/{dest.upper()}/{dep_date.isoformat()}/null/1/0/0/null"
    )


def _chunk_date_range(start_d: date, end_d: date, chunk_days: int) -> list[tuple[date, date]]:
    chunks: list[tuple[date, date]] = []
    cur = start_d
    while cur <= end_d:
        chunk_end = min(end_d, cur + timedelta(days=chunk_days - 1))
        chunks.append((cur, chunk_end))
        cur = chunk_end + timedelta(days=1)
    return chunks


def _pick_best_departure(
    dep_strings: list[str],
) -> tuple[datetime, list[str]]:
    """Return earliest departure datetime and any alternative departure times on the same day."""
    parsed = sorted(datetime.fromisoformat(s) for s in dep_strings)
    if len(parsed) == 1:
        return parsed[0], []
    alts = [dt.strftime("%H:%M") for dt in parsed[1:]]
    return parsed[0], alts


class WizzAirProvider(FlightProvider):
    """Fetches direct weekend fares directly from wizzair.com timetable API."""

    name = "Wizz Air"

    def fetch_weekend_deals(
        self,
        config: AppConfig,
        weekend_pairs: list[tuple[date, date]],
        currency: CurrencyConverter,
        known_airports: dict[str, AirportInfo] | None = None,
    ) -> ProviderResult:
        started = time.monotonic()
        p_cfg = config.providers.wizzair
        if not p_cfg.enabled:
            return ProviderResult(
                status=ProviderStatus(name=self.name, enabled=False, ok=True, duration_sec=0.0)
            )
        if not weekend_pairs:
            return ProviderResult(
                status=ProviderStatus(name=self.name, enabled=True, ok=True, duration_sec=0.0)
            )

        session = build_session("https://www.wizzair.com")
        known_airports = known_airports or {}

        try:
            api_url = self._discover_api_url(session, p_cfg.timeout_sec)
            airports, destinations, origin_coords = self._fetch_routes(
                session=session,
                api_url=api_url,
                origin=config.origin,
                excluded=config.excluded_destinations,
                known_airports=known_airports,
                timeout_sec=p_cfg.timeout_sec,
            )
        except Exception as exc:
            elapsed = round(time.monotonic() - started, 2)
            logger.warning("Wizz Air initialization failed: %s", exc)
            return ProviderResult(
                status=ProviderStatus(
                    name=self.name,
                    enabled=True,
                    ok=False,
                    error=str(exc),
                    duration_sec=elapsed,
                )
            )

        min_date = min(p[0] for p in weekend_pairs)
        max_date = max(p[1] for p in weekend_pairs)
        chunks = _chunk_date_range(min_date, max_date, max(7, min(p_cfg.chunk_days, 42)))
        tasks = [(dest, c_start, c_end) for dest in destinations for c_start, c_end in chunks]

        out_by_dest_date: dict[tuple[str, date], FlightLeg] = {}
        in_by_dest_date: dict[tuple[str, date], FlightLeg] = {}
        lock = threading.Lock()
        rate_limited = threading.Event()
        consecutive_429 = 0
        total_pauses = 0
        errors: list[str] = []

        def _query_chunk(task: tuple[str, date, date]) -> None:
            nonlocal consecutive_429, total_pauses
            if rate_limited.is_set():
                return
            dest, c_start, c_end = task
            delay = p_cfg.request_delay_sec + (
                random.uniform(0.0, p_cfg.request_jitter_sec) if p_cfg.request_jitter_sec > 0 else 0.0
            )
            if delay > 0:
                time.sleep(delay)

            payload = {
                "flightList": [
                    {
                        "departureStation": config.origin,
                        "arrivalStation": dest,
                        "from": c_start.isoformat(),
                        "to": c_end.isoformat(),
                    },
                    {
                        "departureStation": dest,
                        "arrivalStation": config.origin,
                        "from": c_start.isoformat(),
                        "to": c_end.isoformat(),
                    },
                ],
                "priceType": "regular",
                "adultCount": 1,
                "childCount": 0,
                "infantCount": 0,
            }

            resp = None
            for attempt in range(p_cfg.max_rate_limit_retries + 1):
                if rate_limited.is_set():
                    return
                resp = session.post(
                    f"{api_url}/search/timetable", json=payload, timeout=p_cfg.timeout_sec
                )
                is_rl = resp.status_code in (403, 429, 503) or "rate-limit" in resp.headers
                if not is_rl:
                    break

                should_retry = False
                with lock:
                    if (
                        attempt < p_cfg.max_rate_limit_retries
                        and total_pauses < p_cfg.max_rate_limit_pauses
                    ):
                        total_pauses += 1
                        should_retry = True
                    else:
                        consecutive_429 += 1
                        if consecutive_429 >= 3 or total_pauses >= p_cfg.max_rate_limit_pauses:
                            rate_limited.set()

                if should_retry:
                    wait_sec = p_cfg.rate_limit_backoff_sec * (attempt + 1)
                    logger.info(
                        "Wizz Air rate-limit (HTTP %s) за %s (%s..%s); изчакване %.0fs (%d/%d).",
                        resp.status_code,
                        dest,
                        c_start,
                        c_end,
                        wait_sec,
                        total_pauses,
                        p_cfg.max_rate_limit_pauses,
                    )
                    time.sleep(wait_sec)
                    continue
                raise RuntimeError(f"HTTP {resp.status_code} (rate-limit/anti-bot)")

            assert resp is not None
            resp.raise_for_status()
            with lock:
                consecutive_429 = 0

            data = resp.json()
            dest_info = airports[dest]
            dest_max = config.max_price_for_country(dest_info.country)
            est_dur = estimate_flight_duration_minutes(
                origin_coords[0], origin_coords[1], dest_info.lat, dest_info.lon
            )

            parsed_out = self._parse_timetable_legs(
                entries=data.get("outboundFlights") or [],
                is_outbound=True,
                dest_info=dest_info,
                est_duration=est_dur,
                currency=currency,
                good_times=config.good_times,
                max_price_eur=dest_max,
            )
            parsed_in = self._parse_timetable_legs(
                entries=data.get("returnFlights") or [],
                is_outbound=False,
                dest_info=dest_info,
                est_duration=est_dur,
                currency=currency,
                good_times=config.good_times,
                max_price_eur=dest_max,
            )

            with lock:
                for leg in parsed_out:
                    key = (dest, leg.departure_dt.date())
                    if key not in out_by_dest_date or leg.price_eur < out_by_dest_date[key].price_eur:
                        out_by_dest_date[key] = leg
                for leg in parsed_in:
                    key = (dest, leg.departure_dt.date())
                    if key not in in_by_dest_date or leg.price_eur < in_by_dest_date[key].price_eur:
                        in_by_dest_date[key] = leg

        with ThreadPoolExecutor(max_workers=max(1, p_cfg.max_workers)) as pool:
            futures = [pool.submit(_query_chunk, t) for t in tasks]
            for fut in as_completed(futures):
                try:
                    fut.result()
                except Exception as exc:
                    errors.append(str(exc))

        offers: list[RoundTripOffer] = []
        for out_d, in_d in weekend_pairs:
            nights = (in_d - out_d).days
            for dest in destinations:
                out_leg = out_by_dest_date.get((dest, out_d))
                in_leg = in_by_dest_date.get((dest, in_d))
                if not out_leg or not in_leg:
                    continue
                if out_leg.price_eur <= 0 or in_leg.price_eur <= 0:
                    continue
                dest_info = airports[dest]
                dest_max = config.max_price_for_country(dest_info.country)
                total_eur = round(out_leg.price_eur + in_leg.price_eur, 2)
                if total_eur <= 0 or total_eur > dest_max:
                    continue
                eff_hours = compute_effective_hours(out_leg.arrival_dt, in_leg.departure_dt, dest_info.timezone)
                rt_url = wizzair_roundtrip_booking_url(config.origin, dest, out_d, in_d)
                offers.append(
                    RoundTripOffer(
                        outbound=out_leg,
                        inbound=in_leg,
                        destination_info=dest_info,
                        total_price_eur=total_eur,
                        nights=nights,
                        workdays_needed=count_workdays(out_d, in_d),
                        effective_hours_at_destination=eff_hours,
                        effective_hours_estimated=True,
                        category=DealCategory.NORMAL,
                        booking_urls=[("Резервирай в Wizz Air", rt_url)],
                        sources=[self.name],
                        holiday_names=trip_holiday_names(out_d, in_d),
                    )
                )

        elapsed = round(time.monotonic() - started, 2)
        err_msg = None
        ok = True
        if rate_limited.is_set():
            err_msg = "Wizz Air временно ограничи заявките (rate-limit); показани са наличните данни"
            ok = True
        elif errors:
            err_msg = f"{len(errors)}/{len(tasks)} заявки неуспешни ({errors[0]})"
            ok = len(errors) < len(tasks)

        out_legs = list(out_by_dest_date.values())
        in_legs = list(in_by_dest_date.values())
        return ProviderResult(
            offers=offers,
            outbound_legs=out_legs,
            inbound_legs=in_legs,
            airports=airports,
            status=ProviderStatus(
                name=self.name,
                enabled=True,
                ok=ok,
                offers_found=len(offers),
                legs_found=len(out_legs) + len(in_legs),
                error=err_msg,
                duration_sec=elapsed,
            ),
        )

    def _discover_api_url(self, session, timeout_sec: int) -> str:
        resp = session.get(
            WIZZ_HOME_URL,
            headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"},
            timeout=timeout_sec,
        )
        resp.raise_for_status()
        match = _API_URL_RE.search(resp.text)
        if not match:
            raise RuntimeError("Could not extract Wizz Air dynamic apiUrl from homepage HTML")
        return match.group(0)

    def _fetch_routes(
        self,
        session,
        api_url: str,
        origin: str,
        excluded: set[str],
        known_airports: dict[str, AirportInfo],
        timeout_sec: int,
    ) -> tuple[dict[str, AirportInfo], list[str], tuple[float | None, float | None]]:
        resp = session.get(f"{api_url}/asset/map?languageCode=en-gb", timeout=timeout_sec)
        resp.raise_for_status()
        cities = resp.json().get("cities") or []

        by_iata = {str(c.get("iata") or "").upper(): c for c in cities if c.get("iata")}
        origin_city = by_iata.get(origin.upper())
        if not origin_city:
            raise RuntimeError(f"Origin {origin} not found in Wizz Air route map")

        origin_coords = (origin_city.get("latitude"), origin_city.get("longitude"))
        airports: dict[str, AirportInfo] = {}
        destinations: list[str] = []

        for conn in origin_city.get("connections") or []:
            dest = str(conn.get("iata") or "").upper()
            if not dest or dest in excluded:
                continue
            c_meta = by_iata.get(dest) or {}
            if c_meta.get("isFakeStation"):
                continue
            country = str(c_meta.get("countryName") or "").strip()
            city_name = str(c_meta.get("shortName") or dest).strip()
            known = known_airports.get(dest)
            tz = known.timezone if known and known.timezone else _COUNTRY_TIMEZONES.get(country)
            airports[dest] = AirportInfo(
                iata=dest,
                name=known.name if known else city_name,
                city=known.city if known else city_name,
                country=known.country if known and known.country else country,
                timezone=tz,
                lat=c_meta.get("latitude"),
                lon=c_meta.get("longitude"),
            )
            destinations.append(dest)

        return airports, sorted(set(destinations)), origin_coords

    def _parse_timetable_legs(
        self,
        entries: list[dict],
        is_outbound: bool,
        dest_info: AirportInfo,
        est_duration: int,
        currency: CurrencyConverter,
        good_times: GoodTimesConfig,
        max_price_eur: float,
    ) -> list[FlightLeg]:
        legs: list[FlightLeg] = []
        for entry in entries:
            if entry.get("priceType") != "price":
                continue
            price_obj = entry.get("price") or {}
            amount = price_obj.get("amount")
            cur_code = price_obj.get("currencyCode")
            if amount is None or float(amount) <= 0 or not cur_code:
                continue

            dep_strings = entry.get("departureDates") or []
            if not dep_strings:
                continue

            price_eur = currency.to_eur(float(amount), str(cur_code))
            if price_eur <= 0 or price_eur > max_price_eur:
                continue

            dep_dt, alt_times = _pick_best_departure(dep_strings)
            origin_code = str(entry.get("departureStation") or "").upper()
            dest_code = str(entry.get("arrivalStation") or "").upper()
            dep_tz = ORIGIN_TIMEZONE if is_outbound else dest_info.timezone
            arr_tz = dest_info.timezone if is_outbound else ORIGIN_TIMEZONE
            arr_dt = estimate_arrival_dt(dep_dt, est_duration, dep_tz, arr_tz)

            legs.append(
                FlightLeg(
                    airline="Wizz Air",
                    flight_number=None,
                    origin=origin_code,
                    destination=dest_code,
                    departure_dt=dep_dt,
                    arrival_dt=arr_dt,
                    arrival_estimated=True,
                    duration_minutes=est_duration,
                    price_eur=price_eur,
                    original_price=float(amount),
                    original_currency=str(cur_code),
                    booking_url=wizzair_oneway_booking_url(origin_code, dest_code, dep_dt.date()),
                    provider=self.name,
                    alt_departure_times=alt_times,
                )
            )
        return legs
