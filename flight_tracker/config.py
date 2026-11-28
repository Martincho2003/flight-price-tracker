"""Configuration loading and validation from YAML and environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from typing import Any

import yaml


def _parse_hhmm(value: str) -> time:
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time format '{value}', expected HH:MM")
    return time(hour=int(parts[0]), minute=int(parts[1]))


@dataclass(slots=True)
class GoodTimesConfig:
    """Configurable local-time windows defining 'very good' flight times."""

    outbound_early_start: time = time(5, 0)
    outbound_early_end: time = time(10, 0)
    friday_evening_start: time = time(17, 0)
    friday_evening_end: time = time(23, 59)
    return_late_start: time = time(17, 0)
    return_late_end: time = time(23, 59)


@dataclass(slots=True)
class NotificationsConfig:
    """Anti-spam thresholds and state persistence path."""

    min_price_drop_eur: float = 2.0
    min_price_drop_pct: float = 5.0
    state_file: Path = Path("data/seen_flights.json")


@dataclass(slots=True)
class ScheduleConfig:
    """Timezone-aware execution schedule settings."""

    timezone: str = "Europe/Sofia"
    target_hours: list[int] = field(default_factory=lambda: [8, 10, 18, 21])
    early_window_minutes: int = 10
    delay_tolerance_minutes: int = 0


@dataclass(slots=True)
class ProviderConfig:
    """Runtime settings for an individual flight provider."""

    enabled: bool = True
    max_workers: int = 4
    request_delay_sec: float = 0.1
    request_jitter_sec: float = 0.0
    rate_limit_backoff_sec: float = 25.0
    max_rate_limit_retries: int = 2
    max_rate_limit_pauses: int = 6
    timeout_sec: int = 15
    chunk_days: int = 40


@dataclass(slots=True)
class ProvidersConfig:
    """All provider toggles and mixed-carrier combination settings."""

    combine_mixed_carriers: bool = True
    ryanair: ProviderConfig = field(
        default_factory=lambda: ProviderConfig(enabled=True, max_workers=4, request_delay_sec=0.05)
    )
    wizzair: ProviderConfig = field(
        default_factory=lambda: ProviderConfig(
            enabled=True,
            max_workers=1,
            request_delay_sec=0.9,
            request_jitter_sec=0.35,
            rate_limit_backoff_sec=25.0,
            max_rate_limit_retries=2,
            max_rate_limit_pauses=6,
            chunk_days=40,
        )
    )
    google_flights: ProviderConfig = field(default_factory=lambda: ProviderConfig(enabled=False))


@dataclass(slots=True)
class SmtpConfig:
    """SMTP delivery settings loaded strictly from environment variables."""

    host: str
    port: int
    user: str
    password: str
    recipient: str
    from_name: str = "Flight Tracker SOF"


@dataclass(slots=True)
class AppConfig:
    """Top-level application configuration."""

    origin: str = "SOF"
    max_price_eur: float = 40.0
    max_price_by_country_eur: dict[str, float] = field(default_factory=dict)
    min_days_ahead: int = 3
    lookahead_days: int = 180
    direct_only: bool = True
    excluded_destinations: set[str] = field(default_factory=set)
    good_times: GoodTimesConfig = field(default_factory=GoodTimesConfig)
    notifications: NotificationsConfig = field(default_factory=NotificationsConfig)
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    providers: ProvidersConfig = field(default_factory=ProvidersConfig)

    def max_price_for_country(self, country: str | None) -> float:
        """Return the round-trip EUR ceiling for a destination country (or the default)."""
        if country:
            override = self.max_price_by_country_eur.get(country.strip().lower())
            if override is not None:
                return override
        return self.max_price_eur


def _load_provider_cfg(raw: dict[str, Any] | None, defaults: ProviderConfig) -> ProviderConfig:
    if not raw:
        return defaults
    return ProviderConfig(
        enabled=bool(raw.get("enabled", defaults.enabled)),
        max_workers=int(raw.get("max_workers", defaults.max_workers)),
        request_delay_sec=float(raw.get("request_delay_sec", defaults.request_delay_sec)),
        request_jitter_sec=float(raw.get("request_jitter_sec", defaults.request_jitter_sec)),
        rate_limit_backoff_sec=float(raw.get("rate_limit_backoff_sec", defaults.rate_limit_backoff_sec)),
        max_rate_limit_retries=int(raw.get("max_rate_limit_retries", defaults.max_rate_limit_retries)),
        max_rate_limit_pauses=int(raw.get("max_rate_limit_pauses", defaults.max_rate_limit_pauses)),
        timeout_sec=int(raw.get("timeout_sec", defaults.timeout_sec)),
        chunk_days=int(raw.get("chunk_days", defaults.chunk_days)),
    )


def load_config(config_path: str | Path = "config.yaml") -> AppConfig:
    """Load application configuration from a YAML file with safe defaults."""
    path = Path(config_path)
    if not path.exists():
        return AppConfig()

    with path.open("r", encoding="utf-8") as fh:
        raw: dict[str, Any] = yaml.safe_load(fh) or {}

    gt_raw = raw.get("good_times") or {}
    good_times = GoodTimesConfig(
        outbound_early_start=_parse_hhmm(gt_raw.get("outbound_early_start", "05:00")),
        outbound_early_end=_parse_hhmm(gt_raw.get("outbound_early_end", "10:00")),
        friday_evening_start=_parse_hhmm(gt_raw.get("friday_evening_start", "17:00")),
        friday_evening_end=_parse_hhmm(gt_raw.get("friday_evening_end", "23:59")),
        return_late_start=_parse_hhmm(gt_raw.get("return_late_start", "17:00")),
        return_late_end=_parse_hhmm(gt_raw.get("return_late_end", "23:59")),
    )

    notif_raw = raw.get("notifications") or {}
    notifications = NotificationsConfig(
        min_price_drop_eur=float(notif_raw.get("min_price_drop_eur", 2.0)),
        min_price_drop_pct=float(notif_raw.get("min_price_drop_pct", 5.0)),
        state_file=Path(notif_raw.get("state_file", "data/seen_flights.json")),
    )

    sched_raw = raw.get("schedule") or {}
    schedule = ScheduleConfig(
        timezone=str(sched_raw.get("timezone", "Europe/Sofia")),
        target_hours=[int(h) for h in sched_raw.get("target_hours", [8, 10, 18, 21])],
        early_window_minutes=int(sched_raw.get("early_window_minutes", 10)),
        delay_tolerance_minutes=int(sched_raw.get("delay_tolerance_minutes", 0)),
    )

    prov_raw = raw.get("providers") or {}
    defaults = ProvidersConfig()
    providers = ProvidersConfig(
        combine_mixed_carriers=bool(prov_raw.get("combine_mixed_carriers", True)),
        ryanair=_load_provider_cfg(prov_raw.get("ryanair"), defaults.ryanair),
        wizzair=_load_provider_cfg(prov_raw.get("wizzair"), defaults.wizzair),
        google_flights=_load_provider_cfg(prov_raw.get("google_flights"), defaults.google_flights),
    )

    excluded = {str(x).strip().upper() for x in (raw.get("excluded_destinations") or []) if str(x).strip()}
    country_limits = {
        str(k).strip().lower(): float(v)
        for k, v in (raw.get("max_price_by_country_eur") or {}).items()
        if str(k).strip()
    }

    return AppConfig(
        origin=str(raw.get("origin", "SOF")).strip().upper(),
        max_price_eur=float(raw.get("max_price_eur", 40.0)),
        max_price_by_country_eur=country_limits,
        min_days_ahead=int(raw.get("min_days_ahead", 3)),
        lookahead_days=int(raw.get("lookahead_days", 180)),
        direct_only=bool(raw.get("direct_only", True)),
        excluded_destinations=excluded,
        good_times=good_times,
        notifications=notifications,
        schedule=schedule,
        providers=providers,
    )


def _load_dotenv_if_present(dotenv_path: Path = Path(".env")) -> None:
    """Populate os.environ from a local .env file without overriding existing env vars."""
    if not dotenv_path.exists():
        return
    for line in dotenv_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, val = stripped.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def load_smtp_config() -> SmtpConfig:
    """Load SMTP credentials from environment variables (or local .env)."""
    _load_dotenv_if_present()
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
    port = int(os.environ.get("SMTP_PORT", "587").strip())
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()
    recipient = os.environ.get("RECIPIENT_EMAIL", "").strip()
    from_name = os.environ.get("SMTP_FROM_NAME", "Flight Tracker SOF").strip()

    missing = [
        name
        for name, val in [
            ("SMTP_USER", user),
            ("SMTP_PASSWORD", password),
            ("RECIPIENT_EMAIL", recipient),
        ]
        if not val
    ]
    if missing:
        raise RuntimeError(f"Missing required SMTP environment variables: {', '.join(missing)}")

    return SmtpConfig(
        host=host,
        port=port,
        user=user,
        password=password,
        recipient=recipient,
        from_name=from_name,
    )
