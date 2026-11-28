"""CLI entry point and orchestration pipeline for the weekend flight tracker."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from flight_tracker.classifier import pair_mixed_carriers, process_offers
from flight_tracker.config import AppConfig, load_config, load_smtp_config
from flight_tracker.currency import CurrencyConverter
from flight_tracker.emailer import build_email_bodies, send_email
from flight_tracker.models import AirportInfo, FlightLeg, ProviderStatus, RoundTripOffer
from flight_tracker.providers import (
    GoogleFlightsDiscoveryProvider,
    RyanairProvider,
    WizzAirProvider,
)
from flight_tracker.schedule import generate_weekend_pairs, should_run_now
from flight_tracker.state import StateStore

logger = logging.getLogger("flight_tracker")


def _configure_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Следене на евтини директни уикенд полети от София (SOF)."
    )
    parser.add_argument("--config", default="config.yaml", help="Път до config.yaml")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Изпълнява търсенето и записва HTML преглед, без да праща имейл и без да променя историята.",
    )
    parser.add_argument(
        "--preview-html",
        default=None,
        help="Път за запис на HTML преглед (по подразбиране preview_email.html при --dry-run).",
    )
    parser.add_argument(
        "--force-send",
        action="store_true",
        help="Изпраща всички намерени оферти независимо от историята (за тестове).",
    )
    parser.add_argument(
        "--check-schedule",
        action="store_true",
        help="Проверява дали текущият час в Europe/Sofia съвпада с целевите слотове (8, 10, 18, 21).",
    )
    parser.add_argument(
        "--lookahead-days",
        type=int,
        default=None,
        help="Временно презаписва lookahead_days от конфигурацията.",
    )
    parser.add_argument("--verbose", action="store_true", help="Подробно логване.")
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> int:
    """Execute the full flight tracking workflow and return process exit code."""
    cfg: AppConfig = load_config(args.config)
    if args.lookahead_days is not None:
        cfg.lookahead_days = args.lookahead_days

    sofia_tz = ZoneInfo(cfg.schedule.timezone)
    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone(sofia_tz)

    state = StateStore.load(cfg.notifications.state_file)
    pruned = state.prune_expired(now_local.date())
    if pruned:
        logger.info("Изчистени %d минали оферти от историята.", pruned)

    slot_key: str | None = None
    if args.check_schedule:
        due, slot_key = should_run_now(
            now_utc=now_utc,
            target_hours=cfg.schedule.target_hours,
            tz_name=cfg.schedule.timezone,
            completed_slots=state.completed_slots,
            delay_tolerance_minutes=cfg.schedule.delay_tolerance_minutes,
            early_window_minutes=cfg.schedule.early_window_minutes,
        )
        if not due:
            logger.info(
                "Текущият час в %s е %s — извън целевите слотове %s или вече изпълнен. Пропускане.",
                cfg.schedule.timezone,
                now_local.strftime("%Y-%m-%d %H:%M"),
                cfg.schedule.target_hours,
            )
            return 0
        logger.info("Потвърден график за слот %s (%s).", slot_key, now_local.strftime("%H:%M %Z"))

    start_date = now_local.date() + timedelta(days=cfg.min_days_ahead)
    end_date = now_local.date() + timedelta(days=cfg.lookahead_days)
    weekend_pairs = generate_weekend_pairs(start_date, end_date)
    overrides_str = ""
    if cfg.max_price_by_country_eur:
        parts = [f"{k.title()}: {v:.2f} EUR" for k, v in sorted(cfg.max_price_by_country_eur.items())]
        overrides_str = f" ({', '.join(parts)})"
    logger.info(
        "Търсене от %s за %d уикенд комбинации (%s .. %s), макс. %.2f EUR%s.",
        cfg.origin,
        len(weekend_pairs),
        start_date,
        end_date,
        cfg.max_price_eur,
        overrides_str,
    )

    currency = CurrencyConverter(fetch_live=True)
    known_airports: dict[str, AirportInfo] = {}
    all_offers: list[RoundTripOffer] = []
    all_out_legs: list[FlightLeg] = []
    all_in_legs: list[FlightLeg] = []
    statuses: list[ProviderStatus] = []

    providers = [
        RyanairProvider(),
        WizzAirProvider(),
        GoogleFlightsDiscoveryProvider(),
    ]

    for provider in providers:
        res = provider.fetch_weekend_deals(
            config=cfg,
            weekend_pairs=weekend_pairs,
            currency=currency,
            known_airports=known_airports,
        )
        statuses.append(res.status)
        for iata, info in res.airports.items():
            if iata not in known_airports or (info.timezone and not known_airports[iata].timezone):
                known_airports[iata] = info
        all_offers.extend(res.offers)
        all_out_legs.extend(res.outbound_legs)
        all_in_legs.extend(res.inbound_legs)
        if res.status.enabled:
            logger.info(
                "Провайдър %s: ok=%s, оферти=%d, отсечки=%d, време=%.2fs%s",
                res.status.name,
                res.status.ok,
                res.status.offers_found,
                res.status.legs_found,
                res.status.duration_sec,
                f" | {res.status.error}" if res.status.error else "",
            )

    if cfg.providers.combine_mixed_carriers and all_out_legs and all_in_legs:
        mixed = pair_mixed_carriers(
            outbound_legs=all_out_legs,
            inbound_legs=all_in_legs,
            weekend_pairs=weekend_pairs,
            max_price_eur=cfg.max_price_eur,
            airports=known_airports,
            max_price_by_country_eur=cfg.max_price_by_country_eur,
        )
        if mixed:
            logger.info("Комбинирани двупосочни оферти с различни авиокомпании: %d", len(mixed))
            all_offers.extend(mixed)

    processed = process_offers(
        all_offers,
        cfg.good_times,
        cfg.max_price_eur,
        max_price_by_country_eur=cfg.max_price_by_country_eur,
    )
    logger.info("Общо валидни уникални уикенд оферти в бюджета: %d", len(processed))

    notifiable = state.filter_notifiable_offers(
        offers=processed,
        min_drop_eur=cfg.notifications.min_price_drop_eur,
        min_drop_pct=cfg.notifications.min_price_drop_pct,
        force_send=args.force_send,
    )
    logger.info("Оферти за известяване (нови или поевтинели): %d", len(notifiable))

    if not notifiable:
        logger.info("Няма нови или поевтинели оферти — имейл няма да се изпраща.")
        if not args.dry_run:
            if slot_key:
                state.record_slot(slot_key)
            state.save()
        return 0

    subject, html_body, text_body = build_email_bodies(
        offers=notifiable,
        provider_statuses=statuses,
        checked_at=now_local,
    )

    preview_path = args.preview_html or ("preview_email.html" if args.dry_run else None)
    if preview_path:
        Path(preview_path).write_text(html_body, encoding="utf-8")
        logger.info("Записан HTML преглед в %s", preview_path)

    if args.dry_run:
        print("\n" + "=" * 70)
        print(f"DRY RUN — ТЕМА: {subject}")
        print("=" * 70)
        print(text_body)
        logger.info("--dry-run активен: имейл не е изпратен и %s не е променен.", cfg.notifications.state_file)
        return 0

    smtp_cfg = load_smtp_config()
    send_email(subject=subject, html_body=html_body, text_body=text_body, smtp_cfg=smtp_cfg)
    logger.info("Имейлът е изпратен успешно до %s.", smtp_cfg.recipient)

    state.record_notified(notifiable, now_local.isoformat())
    if slot_key:
        state.record_slot(slot_key)
    state.save()
    logger.info("Историята е обновена в %s.", cfg.notifications.state_file)
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI main entry point."""
    args = parse_args(argv)
    _configure_logging(verbose=args.verbose)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
