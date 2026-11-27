"""Optional aggregator discovery scaffold (disabled by default).

Per project requirements (task.txt section 3), aggregator sources such as Google Flights,
Kiwi, or Skyscanner may only be used to *discover* candidate routes/dates; displayed prices
and booking links MUST always come from the airline's official website.
"""

from __future__ import annotations

import logging
from datetime import date

from flight_tracker.config import AppConfig
from flight_tracker.currency import CurrencyConverter
from flight_tracker.models import AirportInfo, ProviderStatus
from flight_tracker.providers.base import FlightProvider, ProviderResult

logger = logging.getLogger(__name__)


class GoogleFlightsDiscoveryProvider(FlightProvider):
    """Discovery-only scaffold; emits no unverified aggregator offers or links."""

    name = "Google Flights (discovery)"

    def fetch_weekend_deals(
        self,
        config: AppConfig,
        weekend_pairs: list[tuple[date, date]],
        currency: CurrencyConverter,
        known_airports: dict[str, AirportInfo] | None = None,
    ) -> ProviderResult:
        if not config.providers.google_flights.enabled:
            return ProviderResult(
                status=ProviderStatus(name=self.name, enabled=False, ok=True, duration_sec=0.0)
            )

        logger.info(
            "Google Flights discovery provider is enabled, but direct official airline "
            "verification is required before emitting deals; returning 0 unverified offers."
        )
        return ProviderResult(
            status=ProviderStatus(name=self.name, enabled=True, ok=True, offers_found=0)
        )
