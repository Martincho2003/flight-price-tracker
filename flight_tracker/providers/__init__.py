"""Flight data providers package."""

from flight_tracker.providers.aggregators import GoogleFlightsDiscoveryProvider
from flight_tracker.providers.base import FlightProvider, ProviderResult
from flight_tracker.providers.ryanair import RyanairProvider
from flight_tracker.providers.wizzair import WizzAirProvider

__all__ = [
    "FlightProvider",
    "ProviderResult",
    "RyanairProvider",
    "WizzAirProvider",
    "GoogleFlightsDiscoveryProvider",
]
