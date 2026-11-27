"""Official Bulgarian public holidays (including Orthodox Easter & Monday substitutions)."""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache


def orthodox_easter(year: int) -> date:
    """Compute Gregorian date of Orthodox Easter using Meeus's Julian algorithm."""
    a = year % 4
    b = year % 7
    c = year % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    month = (d + e + 114) // 31
    day = ((d + e + 114) % 31) + 1
    julian_date = date(year, month, day)
    # Julian -> Gregorian offset for 1900..2099 is 13 days; generalized century formula:
    century = year // 100
    offset = century - (century // 4) - 2
    return julian_date + timedelta(days=offset)


_FIXED_HOLIDAYS: list[tuple[int, int, str]] = [
    (1, 1, "Нова година"),
    (3, 3, "Освобождението на България"),
    (5, 1, "Ден на труда"),
    (5, 6, "Гергьовден"),
    (5, 24, "Ден на светите братя Кирил и Методий, на българската азбука, просвета и култура"),
    (9, 6, "Съединението на България"),
    (9, 22, "Независимостта на България"),
    (12, 24, "Бъдни вечер"),
    (12, 25, "Рождество Христово"),
    (12, 26, "Рождество Христово (втори ден)"),
]


@lru_cache(maxsize=16)
def get_bg_holidays(year: int) -> dict[date, str]:
    """Return all non-working official Bulgarian holidays in `year`, including observed Mondays."""
    holidays: dict[date, str] = {}

    # 1. Fixed holidays
    fixed_dates: list[tuple[date, str]] = []
    for month, day, name in _FIXED_HOLIDAYS:
        d = date(year, month, day)
        holidays[d] = name
        fixed_dates.append((d, name))

    # 2. Orthodox Easter (Good Friday through Easter Monday)
    easter = orthodox_easter(year)
    easter_days = [
        (easter - timedelta(days=2), "Велики петък"),
        (easter - timedelta(days=1), "Велика събота"),
        (easter, "Великден"),
        (easter + timedelta(days=1), "Светли понеделник"),
    ]
    for d, name in easter_days:
        if d.year == year:
            holidays[d] = name

    # 3. Bulgarian Labor Code substitution:
    # When an official holiday falls on Sat/Sun (other than Easter Sat/Sun),
    # the first following non-holiday workday becomes a non-working day.
    for d, name in fixed_dates:
        if d.weekday() in (5, 6):
            sub = d + timedelta(days=1)
            while sub.weekday() in (5, 6) or sub in holidays:
                sub += timedelta(days=1)
            if sub.year == year:
                holidays[sub] = f"Почивен ден ({name})"

    return holidays


def trip_holiday_names(start_date: date, end_date: date) -> list[str]:
    """Return unique Bulgarian holiday names falling within [start_date, end_date]."""
    names: list[str] = []
    seen: set[str] = set()
    cur = start_date
    while cur <= end_date:
        holiday = get_bg_holidays(cur.year).get(cur)
        if holiday and holiday not in seen:
            seen.add(holiday)
            names.append(holiday)
        cur += timedelta(days=1)
    return names


def count_workdays(start_date: date, end_date: date) -> int:
    """Count working days (Mon-Fri excluding Bulgarian public holidays) in [start_date, end_date]."""
    count = 0
    cur = start_date
    while cur <= end_date:
        if cur.weekday() < 5 and cur not in get_bg_holidays(cur.year):
            count += 1
        cur += timedelta(days=1)
    return count
