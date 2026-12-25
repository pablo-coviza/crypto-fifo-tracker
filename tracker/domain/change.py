"""Change of the total value against earlier days. Pure: takes the rows of the history.

It is change in value, not return: on a day when money is added, the total goes up by the contribution.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

# If the row of that day is missing (the daily run did not happen), how many more days back it is fine to look.
# For "yesterday" there is no margin: a gap is better than calling "yesterday" a figure from two days ago.
TOLERANCE_DAYS = {1: 0, 7: 2, 30: 3}


def changes(history: list[dict], day: str, total, periods: tuple[int, ...] = (1, 7, 30)) -> dict[str, dict | None]:
    """{"1": {"date": "2026-11-30", "total_eur": 1200.0, "eur": 15.5, "pct": 1.29}, "7": {...}, "30": None}"""
    today = date.fromisoformat(day)
    total = Decimal(str(total))
    totals: dict[date, Decimal] = {}
    for row in history:
        try:
            totals[date.fromisoformat(row["date"])] = Decimal(str(row["total_eur"]))
        except (KeyError, TypeError, ValueError, ArithmeticError):
            continue  # incomplete or badly written row: it does not count

    out: dict[str, dict | None] = {}
    for period in periods:
        target = today - timedelta(days=period)
        reference = None
        for back in range(TOLERANCE_DAYS.get(period, 0) + 1):
            candidate = target - timedelta(days=back)
            if totals.get(candidate, Decimal(0)) > 0:
                reference = candidate
                break
        if reference is None:
            out[str(period)] = None
            continue
        base = totals[reference]
        out[str(period)] = {"date": reference.isoformat(), "total_eur": base,
                            "eur": total - base, "pct": (total - base) / base * 100}
    return out
