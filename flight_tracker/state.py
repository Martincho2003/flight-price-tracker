"""Persistent state management for seen flight offers, price drops, and completed schedule slots."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from flight_tracker.models import NotificationReason, RoundTripOffer

logger = logging.getLogger(__name__)

STATE_VERSION = 2


@dataclass
class StateStore:
    """Tracks previously notified flight offers and completed cron execution slots."""

    path: Path
    completed_slots: set[str] = field(default_factory=set)
    offers: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> StateStore:
        """Load state from JSON file, returning an empty store if missing or unreadable."""
        if not path.exists():
            return cls(path=path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if raw.get("version") != STATE_VERSION:
                logger.info(
                    "State file %s has version %s (expected %s); resetting state.",
                    path,
                    raw.get("version"),
                    STATE_VERSION,
                )
                return cls(path=path)
            slots = set(raw.get("completed_slots") or [])
            offers = dict(raw.get("offers") or {})
            return cls(path=path, completed_slots=slots, offers=offers)
        except Exception as exc:
            logger.warning("Could not read state file %s (%s); starting fresh.", path, exc)
            return cls(path=path)

    def save(self) -> None:
        """Persist current state to disk as formatted UTF-8 JSON."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": STATE_VERSION,
            "completed_slots": sorted(self.completed_slots),
            "offers": self.offers,
        }
        tmp_path = self.path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(self.path)

    def prune_expired(self, today: date) -> int:
        """Remove offers whose outbound date has already passed and old schedule slot keys."""
        today_iso = today.isoformat()
        expired_keys = [
            key
            for key, entry in self.offers.items()
            if str(entry.get("outbound_date", "")) < today_iso
        ]
        for key in expired_keys:
            del self.offers[key]

        cutoff_date = (today - timedelta(days=3)).isoformat()
        self.completed_slots = {
            slot for slot in self.completed_slots if slot[:10] >= cutoff_date
        }
        return len(expired_keys)

    def filter_notifiable_offers(
        self,
        offers: list[RoundTripOffer],
        min_drop_eur: float,
        min_drop_pct: float,
        force_send: bool = False,
    ) -> list[RoundTripOffer]:
        """Return only new offers or offers whose official price dropped meaningfully."""
        notifiable: list[RoundTripOffer] = []
        for offer in offers:
            key = offer.unique_key()
            prev = self.offers.get(key)
            if prev is None:
                offer.notification_reason = NotificationReason.NEW
                offer.previous_price_eur = None
                notifiable.append(offer)
                continue

            old_price = float(prev.get("price_eur", offer.total_price_eur))
            drop_eur = round(old_price - offer.total_price_eur, 2)
            drop_pct = (drop_eur / old_price * 100.0) if old_price > 0 else 0.0

            if drop_eur > 0 and (drop_eur >= min_drop_eur or drop_pct >= min_drop_pct):
                offer.notification_reason = NotificationReason.PRICE_DROP
                offer.previous_price_eur = old_price
                notifiable.append(offer)
            elif force_send:
                offer.notification_reason = NotificationReason.FORCED
                offer.previous_price_eur = old_price if drop_eur > 0 else None
                notifiable.append(offer)

        return notifiable

    def record_notified(self, offers: list[RoundTripOffer], now_iso: str) -> None:
        """Record notified offers and their latest official prices in state."""
        for offer in offers:
            key = offer.unique_key()
            existing = self.offers.get(key)
            first_seen = existing.get("first_seen", now_iso) if existing else now_iso
            self.offers[key] = {
                "price_eur": offer.total_price_eur,
                "first_seen": first_seen,
                "last_notified": now_iso,
                "outbound_date": offer.outbound.departure_dt.date().isoformat(),
            }

    def record_slot(self, slot_key: str) -> None:
        """Mark a schedule slot (YYYY-MM-DDTHH in Europe/Sofia) as executed."""
        self.completed_slots.add(slot_key)
