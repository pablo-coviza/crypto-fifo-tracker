"""FIFO per asset: the first units in are the first units out.

FIFO follows every unit that is yours, whether it sits on Kraken or in a wallet of your own: moving crypto
from Kraken to your wallet is not a sale and leaves the lots untouched. At the end the lots are reconciled
with the balances actually read.

This is the mechanical calculation, not tax advice. FIFO is how crypto gains are worked out in Spain; check
which method applies where you pay tax.
"""
from __future__ import annotations

from datetime import datetime, tzinfo
from decimal import Decimal
from zoneinfo import ZoneInfo

from .models import FifoResult, Lot, Transaction

ZERO = Decimal(0)
DEFAULT_TAX_TZ = ZoneInfo("Europe/Madrid")


def _u(units: Decimal) -> str:
    """Units for a warning: plain digits, no trailing zeros ("0.505", never "0.50500000" or "5E-1")."""
    return format(units.normalize(), "f")


def tax_year(date: datetime, tz: tzinfo = DEFAULT_TAX_TZ) -> int:
    """Tax year of a transaction: the calendar year in the taxpayer's time zone.

    Kraken reports dates in UTC: a sale on 31 December at 23:30 UTC is already 1 January in Madrid.
    A date without time zone is taken as it is."""
    if date.tzinfo is not None:
        date = date.astimezone(tz)
    return date.year


def compute_fifo(asset: str, transactions: list[Transaction], tax_tz: tzinfo = DEFAULT_TAX_TZ) -> FifoResult:
    res = FifoResult(asset=asset)
    txs = sorted((t for t in transactions if t.asset == asset), key=lambda t: t.date)
    outside = ZERO  # units withdrawn to own wallets that have not come back to Kraken yet
    for t in txs:
        if t.kind == "buy":
            if t.units <= 0:
                res.warnings.append(f"{t.date:%Y-%m-%d} buy with units <= 0, ignored ({t.ref})")
                continue
            res.lots.append(Lot(t.date, t.units, t.cost_eur / t.units, "buy"))
            res.units += t.units
            res.total_cost_eur += t.cost_eur
            res.invested_eur += t.cost_eur
            res.fees_eur += t.fee_eur
        elif t.kind == "income":
            # staking, rewards: they come in at cost 0 (and are taxed as income when received)
            res.lots.append(Lot(t.date, t.units, ZERO, "income"))
            res.units += t.units
            res.income_units += t.units
        elif t.kind in ("sell", "fee") or (t.kind == "withdrawal" and t.swap):
            # a sale, or the leg handed over in a crypto-to-crypto swap: those units stop being yours
            _consume(res, t, tax_tz)
        elif t.kind == "withdrawal":
            # Transfer to a wallet of your own: the units are still yours, so the lots and their cost stay.
            # Only the network fee is lost: it leaves from the oldest lots and is booked at what it cost to buy.
            fee_cost, _, _ = _take_from_oldest(res, t.fee_units)
            res.fees_eur += fee_cost + t.fee_eur
            outside += abs(t.units) - t.fee_units
        elif t.kind == "deposit":
            units = t.units
            if not t.swap:
                # With units outside Kraken, whatever arrives is first taken as their return: they already have a lot.
                returning = min(outside, units)
                outside -= returning
                units -= returning
            if units > 0:
                # crypto arriving from elsewhere (or the leg received in a swap): unknown cost
                res.lots.append(Lot(t.date, units, ZERO, "unknown"))
                res.units += units
                res.unknown_cost_units += units
                res.warnings.append(f"{t.date:%Y-%m-%d} {_u(units)} {asset} arrived with no known cost")
        else:
            res.warnings.append(f"{t.date:%Y-%m-%d} kind '{t.kind}' not handled ({t.ref})")
    return res


def _take_from_oldest(res: FifoResult, units: Decimal) -> tuple[Decimal, bool, Decimal]:
    """Take units out of the oldest lots.

    Returns (cost of what left, whether units of unknown cost were touched, units that were not in the lots)."""
    pending = units
    cost = ZERO
    no_cost = False
    while pending > 0 and res.lots:
        lot = res.lots[0]
        used = min(lot.units, pending)
        cost += used * lot.unit_cost_eur
        if lot.origin == "unknown":
            res.unknown_cost_units -= used
            no_cost = True
        if lot.origin == "income":
            res.income_units -= used
        lot.units -= used
        pending -= used
        if lot.units == 0:
            res.lots.pop(0)
    res.units -= units  # may go negative: reconcile_with_balance corrects it with the real balance
    res.total_cost_eur -= cost
    if not res.lots:
        res.total_cost_eur = ZERO  # no lots, no cost left: avoids rounding residue such as -1e-26
    return cost, no_cost or pending > 0, pending


def _consume(res: FifoResult, t: Transaction, tax_tz: tzinfo) -> None:
    consumed_cost, no_cost, pending = _take_from_oldest(res, abs(t.units))
    if pending > 0:
        # More is sold or handed over than was ever bought: earlier transactions are missing from the history.
        res.warnings.append(
            f"{t.date:%Y-%m-%d} {t.kind} of {_u(abs(t.units))} {t.asset}: {_u(pending)} missing "
            f"from the history (earlier buys not exported)"
        )
    if t.kind == "sell":
        result = t.cost_eur - consumed_cost
        year = tax_year(t.date, tax_tz)
        res.realized_eur += result
        res.realized_by_tax_year[year] = res.realized_by_tax_year.get(year, ZERO) + result
        if no_cost:
            res.tax_years_to_review.add(year)  # the result is overstated: part of the cost is not on record
        res.fees_eur += t.fee_eur
    elif t.kind == "withdrawal":
        res.fees_eur += t.fee_eur


def reconcile_with_balance(res: FifoResult, real_balance: Decimal, tolerance: Decimal = ZERO) -> None:
    """Reconcile the lots with the units that really exist across Kraken and the wallets read.

    - More balance than lots: the history starts with an existing balance, or crypto arrived that is not on
      record. The difference comes in as a lot of unknown cost, at the front.
    - Less balance than lots: those units left without a sale on Kraken (network fees, swaps or on-chain
      payments) or sit in a wallet that is not being read. They leave from the oldest lots. Below
      `tolerance` there is no warning: it is dust.
    """
    diff = real_balance - res.units
    if diff > 0:
        date = res.lots[0].date if res.lots else None
        lot = Lot(date, diff, ZERO, "unknown")  # type: ignore[arg-type]
        res.lots.insert(0, lot)
        res.units += diff
        res.unknown_cost_units += diff
        res.warnings.append(f"{_u(diff)} {res.asset} in the balance with no buys in the history: unknown cost")
    elif diff < 0:
        missing = -diff
        _take_from_oldest(res, missing)
        if missing > tolerance:
            res.warnings.append(
                f"{_u(missing)} {res.asset} from the history are no longer in the balances read: taken from the oldest "
                f"lots (network fees, swaps or on-chain payments, or a wallet missing from config.json)"
            )
