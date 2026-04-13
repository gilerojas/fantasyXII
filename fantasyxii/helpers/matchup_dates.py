"""
ESPN matchup period → calendar bounds (aligned with MalliHub matchupDates.ts).
"""

from __future__ import annotations

# Precise ISO start/end dates for each matchup period (from ESPN schedule)
MATCHUP_ISO_BOUNDS: dict[int, tuple[str, str]] = {
    1: ("2026-03-25", "2026-04-05"),
    2: ("2026-04-06", "2026-04-12"),
    3: ("2026-04-13", "2026-04-19"),
    4: ("2026-04-20", "2026-04-26"),
    5: ("2026-04-27", "2026-05-03"),
    6: ("2026-05-04", "2026-05-10"),
    7: ("2026-05-11", "2026-05-17"),
    8: ("2026-05-18", "2026-05-24"),
    9: ("2026-05-25", "2026-05-31"),
    10: ("2026-06-01", "2026-06-07"),
    11: ("2026-06-08", "2026-06-14"),
    12: ("2026-06-15", "2026-06-21"),
    13: ("2026-06-22", "2026-06-28"),
    14: ("2026-06-29", "2026-07-05"),
    15: ("2026-07-06", "2026-07-19"),
    16: ("2026-07-20", "2026-07-26"),
    17: ("2026-07-27", "2026-08-02"),
    18: ("2026-08-03", "2026-08-09"),
    19: ("2026-08-10", "2026-08-16"),
    20: ("2026-08-17", "2026-08-23"),
    21: ("2026-08-24", "2026-08-30"),
}


def matchup_date_range(matchup: int) -> tuple[str, str]:
    if matchup not in MATCHUP_ISO_BOUNDS:
        raise ValueError(f"Unknown matchup period: {matchup}")
    return MATCHUP_ISO_BOUNDS[matchup]


def dates_inclusive(start: str, end: str) -> list[str]:
    """YYYY-MM-DD strings from start through end (inclusive), capped at today UTC date."""
    from datetime import date, datetime, timedelta

    s = datetime.strptime(start, "%Y-%m-%d").date()
    e = datetime.strptime(end, "%Y-%m-%d").date()
    today = date.today()
    if e > today:
        e = today
    out: list[str] = []
    cur = s
    while cur <= e:
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out
