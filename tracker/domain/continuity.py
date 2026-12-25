"""What to do when a source does not answer: keep its last known balance.

Pure: takes today's failures and the previous report. Without this, an RPC that is down would make that
balance vanish from the total and leave a false drop in the history.
"""
from __future__ import annotations

from decimal import Decimal

Failure = tuple[str, str | None]  # (where, symbol); symbol None = nothing could be read from that place


def last_known_balance(failures: list[Failure], previous: dict | None) -> tuple[list[dict], list[dict]]:
    """Returns (positions recovered from the previous report, failed sources).

    Each recovered position carries `carried_since`: the date of the last day it was really read.
    If the previous report was already carrying it, that date is kept and not yesterday's.
    """
    previous_date = (previous or {}).get("date")
    rows = list((previous or {}).get("positions", [])) + list((previous or {}).get("dust", []))
    whole_places = {where for where, symbol in failures if symbol is None}

    recovered: list[dict] = []
    failed: list[dict] = []
    seen: set[Failure] = set()
    for where, symbol in failures:
        if (where, symbol) in seen or (symbol is not None and where in whole_places):
            continue  # repeated, or already covered by the failure of the whole place
        seen.add((where, symbol))
        own: list[dict] = []
        for r in rows:
            if r.get("where") != where or (symbol is not None and r.get("symbol") != symbol):
                continue
            own.append({
                "symbol": r["symbol"],
                "units": Decimal(str(r["units"])),
                "where": where,
                "group": r.get("group") or r["symbol"],
                "coingecko": r.get("coingecko"),
                "carried_since": r.get("carried_since") or previous_date,
            })
        recovered += own
        dates = [o["carried_since"] for o in own if o["carried_since"]]
        failed.append({"where": where, "symbol": symbol, "since": min(dates) if dates else None,
                       "positions": len(own)})
    return recovered, failed
