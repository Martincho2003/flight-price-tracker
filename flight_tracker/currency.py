"""Currency conversion to EUR with live ECB/FX fetch and static fallback rates."""

from __future__ import annotations

import logging
from typing import Mapping

import requests

logger = logging.getLogger(__name__)

# Units of currency per 1 EUR (static fallback when FX APIs are unreachable).
STATIC_RATES_PER_EUR: dict[str, float] = {
    "EUR": 1.0,
    "BGN": 1.95583,
    "BAM": 1.95583,
    "GBP": 0.85,
    "PLN": 4.30,
    "HUF": 400.0,
    "CHF": 0.94,
    "RON": 4.97,
    "CZK": 25.2,
    "SEK": 11.4,
    "DKK": 7.46,
    "NOK": 11.7,
    "AED": 3.98,
    "USD": 1.08,
    "TRY": 37.0,
    "ILS": 4.0,
    "GEL": 2.95,
    "AMD": 420.0,
    "SAR": 4.05,
    "JOD": 0.77,
    "ALL": 99.0,
    "RSD": 117.0,
    "MKD": 61.5,
    "ISK": 149.0,
    "MDL": 19.3,
}


class CurrencyConverter:
    """Converts airline ticket prices from local currencies to EUR."""

    def __init__(self, rates: Mapping[str, float] | None = None, fetch_live: bool = True) -> None:
        self._rates: dict[str, float] = dict(STATIC_RATES_PER_EUR)
        if rates:
            for code, val in rates.items():
                if val > 0:
                    self._rates[code.upper()] = float(val)
        elif fetch_live:
            self._refresh_live_rates()

    def _refresh_live_rates(self) -> None:
        endpoints = (
            ("https://api.frankfurter.app/latest?from=EUR", "rates"),
            ("https://open.er-api.com/v6/latest/EUR", "rates"),
        )
        for url, key in endpoints:
            try:
                resp = requests.get(url, timeout=8)
                resp.raise_for_status()
                payload = resp.json()
                rates = payload.get(key)
                if isinstance(rates, dict) and rates:
                    for code, val in rates.items():
                        if isinstance(val, (int, float)) and val > 0:
                            self._rates[code.upper()] = float(val)
                    # Keep Bulgarian Lev peg exact
                    self._rates["BGN"] = 1.95583
                    logger.debug("Loaded %d live EUR exchange rates from %s", len(rates), url)
                    return
            except Exception as exc:
                logger.debug("Could not fetch FX rates from %s: %s", url, exc)
        logger.info("Using built-in fallback EUR exchange rates.")

    def to_eur(self, amount: float, currency: str) -> float:
        """Convert an amount in `currency` to EUR rounded to 2 decimal places."""
        code = (currency or "EUR").strip().upper()
        if code == "EUR":
            return round(float(amount), 2)
        rate = self._rates.get(code)
        if not rate or rate <= 0:
            raise ValueError(f"Unsupported currency code for EUR conversion: {code}")
        return round(float(amount) / rate, 2)
