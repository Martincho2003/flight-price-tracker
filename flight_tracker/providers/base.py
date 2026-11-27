"""Shared provider interfaces, HTTP session builder, and duration helpers."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from flight_tracker.config import AppConfig
from flight_tracker.currency import CurrencyConverter
from flight_tracker.models import AirportInfo, FlightLeg, ProviderStatus, RoundTripOffer

ORIGIN_TIMEZONE = "Europe/Sofia"


@dataclass(slots=True)
class ProviderResult:
    """Output returned by a flight provider run."""

    offers: list[RoundTripOffer] = field(default_factory=list)
    outbound_legs: list[FlightLeg] = field(default_factory=list)
    inbound_legs: list[FlightLeg] = field(default_factory=list)
    airports: dict[str, AirportInfo] = field(default_factory=dict)
    status: ProviderStatus = field(
        default_factory=lambda: ProviderStatus(name="unknown", enabled=False, ok=True)
    )


class FlightProvider(ABC):
    """Base interface implemented by every flight provider module."""

    name: str = "base"

    @abstractmethod
    def fetch_weekend_deals(
        self,
        config: AppConfig,
        weekend_pairs: list[tuple[date, date]],
        currency: CurrencyConverter,
        known_airports: dict[str, AirportInfo] | None = None,
    ) -> ProviderResult:
        """Fetch direct weekend deals and legs from the provider."""


def build_session(origin_url: str = "https://www.google.com") -> requests.Session:
    """Create a requests Session with HTTP retries and browser-like headers."""
    session = requests.Session()
    retry = Retry(
        total=2,
        backoff_factor=0.6,
        status_forcelist=(500, 502, 504),
        allowed_methods=("GET", "POST"),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Origin": origin_url,
            "Referer": f"{origin_url}/",
        }
    )
    return session


def compute_flight_duration_minutes(
    dep_local: datetime,
    arr_local: datetime,
    dep_tz_name: str | None,
    arr_tz_name: str | None,
) -> int | None:
    """Compute exact flight duration in minutes using local airport timezones."""
    try:
        if dep_tz_name and arr_tz_name:
            dep_aware = dep_local.replace(tzinfo=ZoneInfo(dep_tz_name))
            arr_aware = arr_local.replace(tzinfo=ZoneInfo(arr_tz_name))
            minutes = int((arr_aware - dep_aware).total_seconds() // 60)
            if 20 <= minutes <= 900:
                return minutes
    except Exception:
        pass
    return None


def compute_effective_hours(
    outbound_arr: datetime | None,
    inbound_dep: datetime,
    dest_tz_name: str | None,
) -> float | None:
    """Compute hours spent at the destination between outbound arrival and inbound departure."""
    if outbound_arr is None:
        return None
    try:
        if dest_tz_name:
            tz = ZoneInfo(dest_tz_name)
            arr_aware = outbound_arr.replace(tzinfo=tz)
            dep_aware = inbound_dep.replace(tzinfo=tz)
            hours = (dep_aware - arr_aware).total_seconds() / 3600.0
        else:
            hours = (inbound_dep - outbound_arr).total_seconds() / 3600.0
        return round(max(hours, 0.0), 1)
    except Exception:
        hours = (inbound_dep - outbound_arr).total_seconds() / 3600.0
        return round(max(hours, 0.0), 1)


def estimate_flight_duration_minutes(
    lat1: float | None,
    lon1: float | None,
    lat2: float | None,
    lon2: float | None,
) -> int:
    """Estimate block flight duration in minutes from great-circle airport coordinates."""
    if None in (lat1, lon1, lat2, lon2):
        return 140
    r_km = 6371.0
    p1 = math.radians(float(lat1))
    p2 = math.radians(float(lat2))
    dp = math.radians(float(lat2) - float(lat1))
    dl = math.radians(float(lon2) - float(lon1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    dist_km = 2 * r_km * math.asin(math.sqrt(a))
    minutes = int(round(35 + dist_km / 12.8))
    return max(45, min(minutes, 420))


def estimate_arrival_dt(
    dep_local: datetime,
    duration_minutes: int,
    dep_tz_name: str | None,
    arr_tz_name: str | None,
) -> datetime:
    """Estimate local arrival datetime given departure local datetime and block duration."""
    if dep_tz_name and arr_tz_name:
        try:
            dep_aware = dep_local.replace(tzinfo=ZoneInfo(dep_tz_name))
            arr_aware = dep_aware + timedelta(minutes=duration_minutes)
            return arr_aware.astimezone(ZoneInfo(arr_tz_name)).replace(tzinfo=None)
        except Exception:
            pass
    return dep_local + timedelta(minutes=duration_minutes)
