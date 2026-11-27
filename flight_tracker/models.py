"""Core domain models for flight legs, round-trip offers, and provider status."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class DealCategory(str, Enum):
    """Categorization of a round-trip offer based on flight departure times."""

    VERY_GOOD = "very_good"
    NORMAL = "normal"


class NotificationReason(str, Enum):
    """Why an offer was selected for email notification."""

    NEW = "new"
    PRICE_DROP = "price_drop"
    FORCED = "forced"


@dataclass(slots=True)
class AirportInfo:
    """Metadata for a destination airport."""

    iata: str
    name: str
    city: str
    country: str
    timezone: str | None = None
    lat: float | None = None
    lon: float | None = None


@dataclass(slots=True)
class FlightLeg:
    """Single direct flight leg (outbound or inbound) from an official airline source."""

    airline: str
    flight_number: str | None
    origin: str
    destination: str
    departure_dt: datetime
    arrival_dt: datetime | None
    arrival_estimated: bool
    duration_minutes: int | None
    price_eur: float
    original_price: float
    original_currency: str
    booking_url: str
    provider: str
    alt_departure_times: list[str] = field(default_factory=list)


@dataclass(slots=True)
class RoundTripOffer:
    """A valid weekend round-trip deal under the configured price ceiling."""

    outbound: FlightLeg
    inbound: FlightLeg
    destination_info: AirportInfo
    total_price_eur: float
    nights: int
    workdays_needed: int
    effective_hours_at_destination: float | None
    effective_hours_estimated: bool
    category: DealCategory
    booking_urls: list[tuple[str, str]]
    sources: list[str]
    holiday_names: list[str] = field(default_factory=list)
    notification_reason: NotificationReason | None = None
    previous_price_eur: float | None = None

    def unique_key(self) -> str:
        """Return a deterministic identifier used to track seen deals and price drops."""
        dest_key = self.outbound.destination.upper()
        out_dt = self.outbound.departure_dt.strftime("%Y-%m-%dT%H:%M")
        in_dt = self.inbound.departure_dt.strftime("%Y-%m-%dT%H:%M")
        return (
            f"{self.outbound.origin.upper()}-{dest_key}|"
            f"{self.outbound.airline.lower()}:{out_dt}|"
            f"{self.inbound.airline.lower()}:{in_dt}"
        )


@dataclass(slots=True)
class ProviderStatus:
    """Execution health summary for an individual data provider."""

    name: str
    enabled: bool
    ok: bool
    offers_found: int = 0
    legs_found: int = 0
    error: str | None = None
    duration_sec: float = 0.0
