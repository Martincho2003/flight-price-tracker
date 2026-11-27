"""Weekend date-pair generation and DST-aware schedule verification."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flight_tracker.config import GoodTimesConfig

# Valid (outbound_weekday, inbound_weekday) -> exact number of nights.
# Monday=0 .. Sunday=6. All combinations include Saturday (5) and Sunday (6) plus 1-2 workdays.
VALID_WEEKEND_PAIRS: dict[tuple[int, int], int] = {
    (3, 6): 3,  # Четвъртък -> Неделя (3 нощувки, 2 раб. дни)
    (4, 6): 2,  # Петък -> Неделя (2 нощувки, 1 раб. ден)
    (4, 0): 3,  # Петък -> Понеделник (3 нощувки, 2 раб. дни)
    (5, 0): 2,  # Събота -> Понеделник (2 нощувки, 1 раб. ден)
    (5, 1): 3,  # Събота -> Вторник (3 нощувки, 2 раб. дни)
}


def is_valid_weekend_pair(out_date: date, in_date: date) -> bool:
    """Return True if (out_date, in_date) is a 2-3 night weekend stay with 1-2 workdays."""
    nights = (in_date - out_date).days
    expected = VALID_WEEKEND_PAIRS.get((out_date.weekday(), in_date.weekday()))
    return expected is not None and nights == expected


def generate_weekend_pairs(start_date: date, end_date: date) -> list[tuple[date, date]]:
    """Generate all valid (outbound_date, inbound_date) pairs within [start_date, end_date]."""
    pairs: list[tuple[date, date]] = []
    cur = start_date
    while cur <= end_date:
        for nights in (2, 3):
            ret = cur + timedelta(days=nights)
            if ret <= end_date and is_valid_weekend_pair(cur, ret):
                pairs.append((cur, ret))
        cur += timedelta(days=1)
    return pairs


def should_run_now(
    now_utc: datetime,
    target_hours: list[int],
    tz_name: str,
    completed_slots: set[str],
    delay_tolerance_minutes: int = 0,
) -> tuple[bool, str | None]:
    """Check whether `now_utc` matches an uncompleted scheduled slot in `tz_name`.

    Handles both exact-hour hits (e.g. 08:04 EET/EEST) and delayed GitHub Actions
    cron starts that land early in the following hour (within `delay_tolerance_minutes`).
    """
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    local_dt = now_utc.astimezone(ZoneInfo(tz_name))
    targets = set(target_hours)

    if local_dt.hour in targets:
        slot_key = f"{local_dt.date().isoformat()}T{local_dt.hour:02d}"
        if slot_key not in completed_slots:
            return True, slot_key
        return False, None

    # Handle GitHub Actions cron delay spilling into the next hour
    if delay_tolerance_minutes > 0 and local_dt.minute <= delay_tolerance_minutes:
        prev_dt = local_dt - timedelta(hours=1)
        if prev_dt.hour in targets:
            prev_slot = f"{prev_dt.date().isoformat()}T{prev_dt.hour:02d}"
            if prev_slot not in completed_slots:
                return True, prev_slot

    return False, None


def is_good_outbound(dep_dt: datetime, cfg: GoodTimesConfig) -> bool:
    """Return True if outbound departure satisfies 'very good' time criteria.

    - Thursday (3) or Saturday (5): early morning (05:00 - 10:00)
    - Friday (4): early morning (05:00 - 10:00) OR after-work evening (>= 17:00)
    """
    wd = dep_dt.weekday()
    t = dep_dt.time()
    is_early = cfg.outbound_early_start <= t <= cfg.outbound_early_end
    if wd == 4:
        is_fri_eve = cfg.friday_evening_start <= t <= cfg.friday_evening_end
        return is_early or is_fri_eve
    if wd in (3, 5):
        return is_early
    return False


def is_good_return(dep_dt: datetime, cfg: GoodTimesConfig) -> bool:
    """Return True if return departure is late (>= 17:00)."""
    t = dep_dt.time()
    return cfg.return_late_start <= t <= cfg.return_late_end
