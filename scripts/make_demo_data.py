"""Regenerates the invented data in demo/: Kraken ledger, prices, wallet balances and history.

Everything here is made up. Prices are round numbers chosen to look plausible, not market data, and the
ledger tells a small story on purpose: monthly buys, a couple of sales in different tax years, staking
rewards, transfers to own wallets and one crypto-to-crypto swap, so that every part of the report has
something to show.

Run it from the repository root:

    python scripts/make_demo_data.py

The output is deterministic. tests/test_demo.py checks that the files in demo/ match what this script writes.
"""
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

AS_OF = datetime(2026, 12, 1, 7, 0, tzinfo=timezone.utc)
MONTHS = [(2025, m) for m in range(6, 13)] + [(2026, m) for m in range(1, 12)]   # June 2025 to November 2026
MONTHLY_PRICE = {   # invented price of each monthly buy, in EUR
    "BTC": [58000, 61000, 57500, 63000, 67000, 72000, 69000, 75000, 81000, 78000, 74000, 70500, 66000, 69500, 73000, 77000, 71000, 68000],
    "ETH": [2100, 2250, 2050, 2300, 2500, 2700, 2600, 2850, 3050, 2900, 2700, 2550, 2350, 2450, 2600, 2750, 2500, 2400],
    "SOL": [95, 110, 100, 120, 135, 150, 140, 160, 175, 165, 150, 140, 125, 132, 145, 155, 138, 130],
}
MONTHLY_EUR = {"BTC": D("150"), "ETH": D("60"), "SOL": D("40")}
FEE_RATE = D("0.004")
PRICES_TODAY = {   # invented prices on the demo date, by CoinGecko id
    "bitcoin": 70000, "ethereum": 2450, "solana": 134, "chainlink": 14.2, "aave": 180, "dogecoin": 0.11,
    "usd-coin": 0.92, "tether": 0.92, "jito-staked-sol": 162,
}
WALLETS = {
    "evm": [
        {"symbol": "ETH", "units": "0.02", "where": "Hot wallet (arbitrum-one)", "group": "ETH", "coingecko": "ethereum"},
        {"symbol": "USDC", "units": "40", "where": "Hot wallet (arbitrum-one)", "group": "STABLE", "coingecko": "usd-coin"},
        {"symbol": "ETH", "units": "0.0002", "where": "Hot wallet (base)", "group": "ETH", "coingecko": "ethereum"},
    ],
    "solana": [
        {"symbol": "SOL", "units": "1.495", "where": "Solana wallet (solana)", "group": "SOL", "coingecko": "solana"},
        {"symbol": "JITOSOL", "units": "0.41", "where": "Solana wallet (solana)", "group": "SOL", "coingecko": "jito-staked-sol",
         "note": "liquid staking"},
        {"symbol": "USDC", "units": "25", "where": "Solana wallet (solana)", "group": "STABLE", "coingecko": "usd-coin"},
    ],
    "bitcoin": [
        {"symbol": "BTC", "units": "0.02", "where": "Hardware wallet (bitcoin)", "group": "BTC", "coingecko": "bitcoin"},
    ],
}
COLUMNS = ["txid", "refid", "time", "type", "subtype", "aclass", "subclass", "asset", "wallet", "amount", "fee", "balance", "feecurrency"]
HISTORY_DAYS = 120


def fmt(d: D) -> str:
    text = format(d, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


class Ledger:
    """Writes rows the way Kraken Pro exports them, keeping the running balance of each asset."""

    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.balances: dict[str, D] = defaultdict(D)
        self._refs = 0

    def _ref(self, prefix: str) -> str:
        self._refs += 1
        return f"{prefix}DEMO-{self._refs:04d}"

    def _row(self, refid: str, when: datetime, kind: str, asset: str, amount, fee="0", subtype: str = "", feecurrency: str = "") -> None:
        amount, fee = D(str(amount)), D(str(fee))
        self.balances[asset] += amount - fee
        self.rows.append({
            "txid": f"LDEMO-{len(self.rows) + 1:05d}", "refid": refid, "time": when.strftime("%Y-%m-%d %H:%M:%S"),
            "type": kind, "subtype": subtype, "aclass": "currency", "subclass": "fiat" if asset == "EUR" else "crypto",
            "asset": asset, "wallet": "spot / main", "amount": fmt(amount), "fee": fmt(fee),
            "balance": fmt(self.balances[asset]), "feecurrency": feecurrency,
        })

    def deposit_eur(self, when: datetime, eur) -> None:
        self._row(self._ref("F"), when, "deposit", "EUR", eur)

    def buy(self, when: datetime, asset: str, eur, price) -> None:
        eur = D(str(eur))
        units = (eur / D(str(price))).quantize(D("0.00000001"), rounding=ROUND_DOWN)
        ref = self._ref("T")
        self._row(ref, when, "trade", "EUR", -eur, (eur * FEE_RATE).quantize(D("0.01")), "tradespot", "EUR")
        self._row(ref, when, "trade", asset, units, 0, "tradespot")

    def sell(self, when: datetime, asset: str, units, price) -> None:
        units = D(str(units))
        eur = (units * D(str(price))).quantize(D("0.01"))
        ref = self._ref("T")
        self._row(ref, when, "trade", asset, -units, 0, "tradespot")
        self._row(ref, when, "trade", "EUR", eur, (eur * FEE_RATE).quantize(D("0.01")), "tradespot", "EUR")

    def instant_buy(self, when: datetime, asset: str, eur, fee, price) -> None:
        eur = D(str(eur))
        units = (eur / D(str(price))).quantize(D("0.00000001"), rounding=ROUND_DOWN)
        ref = self._ref("T")
        self._row(ref, when, "spend", "EUR", -eur, fee, feecurrency="EUR")
        self._row(ref, when, "receive", asset, units, 0)

    def reward(self, when: datetime, asset: str, units) -> None:
        self._row(self._ref("S"), when, "earn", asset, units, 0, "reward")

    def withdraw(self, when: datetime, asset: str, units, network_fee) -> None:
        self._row(self._ref("W"), when, "withdrawal", asset, -D(str(units)), network_fee, feecurrency=asset)

    def swap(self, when: datetime, give: str, give_units, get: str, get_units, fee_units) -> None:
        ref = self._ref("T")
        self._row(ref, when, "trade", give, -D(str(give_units)), 0, "tradespot")
        self._row(ref, when, "trade", get, get_units, fee_units, "tradespot", get)


def at(year: int, month: int, day: int, hour: int = 8, minute: int = 0, second: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)


def build_ledger() -> Ledger:
    events: list[tuple[datetime, str, tuple]] = []
    for i, (year, month) in enumerate(MONTHS):
        events.append((at(year, month, 3, 9), "deposit_eur", (252,)))
        for n, asset in enumerate(("BTC", "ETH", "SOL")):
            events.append((at(year, month, 5, 8, 0, 20 * n), "buy", (asset, MONTHLY_EUR[asset], MONTHLY_PRICE[asset][i])))
    events += [
        (at(2025, 6, 20, 18, 0), "deposit_eur", (100,)),
        (at(2025, 6, 20, 18, 30), "instant_buy", ("BTC", "99.01", "0.99", 58800)),
        (at(2025, 9, 11, 17, 0), "deposit_eur", (121,)),
        (at(2025, 9, 12, 10, 15), "buy", ("LINK", 120, 12)),
        (at(2025, 10, 19, 17, 0), "deposit_eur", (151,)),
        (at(2025, 10, 20, 10, 40), "buy", ("AAVE", 150, 150)),
        (at(2025, 12, 15, 14, 0), "sell", ("LINK", 4, "18.5")),
        (at(2026, 2, 1, 0, 10), "reward", ("SOL", "0.004")),
        (at(2026, 5, 1, 0, 10), "reward", ("SOL", "0.004")),
        (at(2026, 5, 9, 11, 0), "withdraw", ("ETH", "0.02", "0.0005")),
        (at(2026, 6, 18, 16, 45), "withdraw", ("BTC", "0.02", "0.00015")),
        (at(2026, 7, 22, 9, 20), "withdraw", ("SOL", "2", "0.01")),
        (at(2026, 8, 1, 0, 10), "reward", ("SOL", "0.004")),
        (at(2026, 8, 14, 13, 5), "swap", ("ETH", "0.05", "LINK", "8.5", "0.034")),
        (at(2026, 9, 30, 12, 0), "sell", ("AAVE", 1, 135)),
        (at(2026, 10, 10, 17, 0), "deposit_eur", (31,)),
        (at(2026, 10, 11, 10, 5), "buy", ("DOGE", 30, "0.12")),
        (at(2026, 11, 1, 0, 10), "reward", ("SOL", "0.004")),
    ]
    ledger = Ledger()
    for when, method, args in sorted(events, key=lambda e: e[0]):
        getattr(ledger, method)(when, *args)
    assert all(b >= 0 for b in ledger.balances.values()), "a balance went negative"
    return ledger


def _triangle(x: int, period: int) -> D:
    """A triangle wave between -1 and 1. Exact decimal arithmetic, so the files come out the same on any machine."""
    t = D(x % period) / D(period)
    return 4 * t - 1 if t < D("0.5") else 3 - 4 * t


def history_factor(days_ago: int) -> D:
    """An invented curve: how the total of `days_ago` days back compares with today's."""
    k = days_ago
    return (1 + D("0.07") * _triangle(k + 16, 86) - D("0.022") * _triangle(k + 3, 17)
            + D("0.008") * _triangle(k, 7) - D("0.0009") * k)


def write_demo(demo: Path) -> tuple[Ledger, float]:
    """Writes the four data files into `demo` (config.json is kept by hand and must already be there)."""
    (demo / "kraken").mkdir(parents=True, exist_ok=True)

    ledger = build_ledger()
    with open(demo / "kraken" / "ledger.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, quoting=csv.QUOTE_ALL, lineterminator="\n")
        writer.writeheader()
        writer.writerows(ledger.rows)

    prices = {"as_of": AS_OF.isoformat(), "source": "Demo prices (invented)", "prices_eur": PRICES_TODAY}
    (demo / "prices.json").write_text(json.dumps(prices, indent=2) + "\n", encoding="utf-8")
    (demo / "wallets.json").write_text(json.dumps(WALLETS, indent=2) + "\n", encoding="utf-8")

    # The history is scaled to today's total, so the tracker runs once on the files just written.
    from tracker.adapters import demo as demo_adapter
    from tracker.app import build_report

    report = build_report.build(demo_adapter.demo_config(demo), demo_adapter.demo_sources(demo), now=AS_OF)
    total = report["total_eur"]
    with open(demo / "history.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["date", "total_eur"])
        for k in range(HISTORY_DAYS, 0, -1):
            day = (AS_OF - timedelta(days=k)).strftime("%Y-%m-%d")
            writer.writerow([day, str((D(str(total)) * history_factor(k)).quantize(D("0.01")))])
    return ledger, total


def main() -> None:
    ledger, total = write_demo(ROOT / "demo")
    print(f"demo/ written: {len(ledger.rows)} ledger rows, total {total:,.2f} EUR on {AS_OF:%Y-%m-%d}")
    for asset, balance in sorted(ledger.balances.items()):
        print(f"  Kraken {asset:5} {fmt(balance)}")


if __name__ == "__main__":
    main()
