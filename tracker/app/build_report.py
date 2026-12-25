"""Use case: build the holdings report from the sources it is given."""
from __future__ import annotations

import csv
import json
import os
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from ..domain import allocation, change, continuity, fifo
from ..domain.models import FifoResult, Holding
from .ports import Sources

ONE_TO_ONE = {"WBTC": "BTC", "CBBTC": "BTC", "WETH": "ETH"}
DEFAULT_TAX_TIMEZONE = "Europe/Madrid"


def _plain(x):
    """Decimals and dates into plain JSON values."""
    if isinstance(x, Decimal):
        return float(x)
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, datetime):
        return x.strftime("%Y-%m-%d")
    return x


def _price_ids(config: dict, contracts: dict[str, dict]) -> dict[str, str]:
    """Symbol -> CoinGecko id. Used to price a balance recovered from a report that did not store the id."""
    ids = {sym: info["coingecko"] for sym, info in config["assets"].items() if info.get("coingecko")}
    for cid, c in contracts.items():
        ids.setdefault(c["symbol"], cid)
    for network in config.get("evm_networks", {}).values():
        ids.setdefault(network["native_symbol"], network["native"])
    return ids


def build(config: dict, sources: Sources, previous: dict | None = None, history: list[dict] | None = None,
          now: datetime | None = None) -> dict:
    """`previous` is the report of the previous run (to keep the balance of a source that is down) and
    `history` the rows of history.csv (for the change against earlier days). Both are optional."""
    warnings: list[str] = []
    failures: list[continuity.Failure] = []
    groups_cfg = {k.upper(): v for k, v in config.get("groups", {}).items()}
    tax_tz = ZoneInfo(config.get("tax_timezone", DEFAULT_TAX_TIMEZONE))

    # 1. Exchange
    exchange = sources.exchange(config)
    transactions = exchange.transactions
    warnings += [f"Kraken: {w}" for w in exchange.warnings]

    # 2. Contract addresses
    token_ids = list(config.get("evm_tokens", [])) + list(config.get("solana_tokens", []))
    contracts = sources.contracts(token_ids) if token_ids else {}

    # 3. Holdings
    holdings: list[Holding] = []
    for sym, qty in exchange.balances.items():
        if qty <= 0:
            continue
        info = config["assets"].get(sym, {})
        cid = None if info.get("fiat") else info.get("coingecko")
        group = sym if sym in config["targets"] else groups_cfg.get(sym, "OTHER" if cid is None and not info.get("fiat") else sym)
        if info.get("fiat"):
            group = sym
        holdings.append(Holding(sym, qty, "Kraken", group, cid, "" if cid or info.get("fiat") else "no price id in config"))
    holdings += sources.evm(config, contracts, warnings, failures)
    holdings += sources.solana(config, contracts, warnings, failures)
    holdings += sources.bitcoin(config, warnings, failures)

    # 3b. Sources that did not answer today: their last known balance is kept, at today's price
    recovered, failed_sources = continuity.last_known_balance(failures, previous)
    ids = _price_ids(config, contracts)
    for r in recovered:
        holdings.append(Holding(r["symbol"], r["units"], r["where"], r["group"], r["coingecko"] or ids.get(r["symbol"]),
                                f"last known balance ({r['carried_since']})", r["carried_since"]))

    price_ids = {h.coingecko for h in holdings if h.coingecko} | {i["coingecko"] for i in config["assets"].values() if i.get("coingecko")}
    prices, price_source = sources.prices_eur(sorted(price_ids))

    # 4. Valuation
    dust_limit = Decimal(str(config.get("dust_eur", 0.5)))
    positions, dust = [], []
    value_by_group: dict[str, Decimal] = defaultdict(Decimal)
    units_1to1: dict[str, Decimal] = defaultdict(Decimal)
    where_by_group: dict[str, set[str]] = defaultdict(set)
    for h in holdings:
        if h.symbol == "EUR":
            price = Decimal(1)
        else:
            price = prices.get(h.coingecko) if h.coingecko else None
        value = h.units * price if price is not None else None
        row = {"symbol": h.symbol, "units": h.units, "where": h.where, "group": h.group,
               "price_eur": price, "value_eur": value, "note": h.note, "coingecko": h.coingecko}
        if h.carried_since:
            row["carried_since"] = h.carried_since
        if value is None:
            warnings.append(f"{h.symbol} at {h.where}: no price, left out of the weights")
            positions.append(row)
            continue
        if value < dust_limit:
            dust.append(row)
            continue
        positions.append(row)
        value_by_group[h.group] += value
        where_by_group[h.group].add(h.where.split(" (")[0])
        base = ONE_TO_ONE.get(h.symbol, h.symbol)
        if base == h.group:
            units_1to1[h.group] += h.units

    weights = allocation.weights(value_by_group, config["targets"], config.get("band_pp"))

    # 5. FIFO for each asset with a target
    fifos: dict[str, FifoResult] = {}
    for asset in config["targets"]:
        r = fifo.compute_fifo(asset, transactions, tax_tz)
        price = prices.get(config["assets"].get(asset, {}).get("coingecko", ""))
        total_units = units_1to1.get(asset, Decimal(0))
        if total_units or r.units:
            # dust is not part of the balance: a difference worth less than `dust_eur` deserves no warning
            fifo.reconcile_with_balance(r, total_units, dust_limit / price if price else Decimal(0))
        if price is not None:
            r.estimated_income_eur = r.income_units * price
        fifos[asset] = r
        warnings += [f"FIFO {asset}: {w}" for w in r.warnings]

    # 5b. Result of the sells per tax year, for every asset sold (with or without a target)
    realized: dict[str, dict] = {}

    def _year(year: int) -> dict:
        return realized.setdefault(str(year), {"total_eur": Decimal(0), "by_asset": {}, "review": [], "unvalued_swaps": 0})

    for asset in sorted({t.asset for t in transactions if t.kind == "sell"}):
        r = fifos.get(asset) or fifo.compute_fifo(asset, transactions, tax_tz)
        for year, amount in sorted(r.realized_by_tax_year.items()):
            block = _year(year)
            block["by_asset"][asset] = amount
            block["total_eur"] += amount
            if year in r.tax_years_to_review:
                block["review"].append(asset)
    swaps: dict[int, set[str]] = defaultdict(set)
    for t in transactions:
        if t.swap:
            swaps[fifo.tax_year(t.date, tax_tz)].add(t.ref)
    for year, refs in swaps.items():
        _year(year)["unvalued_swaps"] = len(refs)

    groups_out = {}
    for g, w in weights["groups"].items():
        price = prices.get(config["assets"].get(g, {}).get("coingecko", "")) if g in config["assets"] else None
        row = dict(w, price_eur=price, units=units_1to1.get(g), where=sorted(where_by_group.get(g, [])))
        r = fifos.get(g)
        if r is not None:
            with_cost = r.units - r.unknown_cost_units
            # closed position (everything sold): there is no unrealised gain to show, only the realised result
            value_with_cost = with_cost * price if price is not None and with_cost > 0 else None
            row["fifo"] = {
                "units": r.units,
                "unknown_cost_units": r.unknown_cost_units,
                "total_cost_eur": r.total_cost_eur,
                "average_cost_eur": r.average_cost_eur,
                "invested_eur": r.invested_eur,
                "fees_eur": r.fees_eur,
                "fees_pct": (r.fees_eur / r.invested_eur * 100) if r.invested_eur else None,
                "unrealized_eur": (value_with_cost - r.total_cost_eur) if value_with_cost is not None else None,
                "unrealized_pct": ((value_with_cost - r.total_cost_eur) / r.total_cost_eur * 100) if value_with_cost is not None and r.total_cost_eur else None,
                "realized_eur": r.realized_eur,
                "realized_by_tax_year": {str(y): v for y, v in sorted(r.realized_by_tax_year.items())},
                "income_units": r.income_units,
                "estimated_income_eur": r.estimated_income_eur,
                "lots": [{"date": lot.date, "units": lot.units, "unit_cost_eur": lot.unit_cost_eur, "origin": lot.origin} for lot in r.lots],
            }
        groups_out[g] = row

    now = now or datetime.now(timezone.utc)
    day = now.strftime("%Y-%m-%d")
    report = {
        "date": day,
        "generated": now.isoformat(timespec="minutes"),
        "price_source": price_source,
        "kraken_source": exchange.source,
        "total_eur": weights["total_eur"],
        "core_pct": weights["core_pct"],
        "satellite_pct": weights["satellite_pct"],
        "outside_pct": weights["outside_pct"],
        "core_target_pct": weights["core_target_pct"],
        "band_pp": config.get("band_pp"),
        "tax_timezone": str(tax_tz),
        "change": change.changes(history or [], day, weights["total_eur"]),
        "failed_sources": failed_sources,
        "realized": realized,
        "groups": groups_out,
        "positions": sorted(positions, key=lambda p: -(p["value_eur"] or 0)),
        "dust": dust,
        "total_fees_eur": sum(r.fees_eur for r in fifos.values()),
        "total_invested_eur": sum(r.invested_eur for r in fifos.values()),
        "warnings": warnings,
    }
    return _plain(report)


def positions_summary(report: dict) -> dict:
    """A short file with one line per asset, handy to paste into a spreadsheet or feed to another tool."""
    assets = {}
    for g, row in report["groups"].items():
        if row["block"] == "outside" and not row["value_eur"]:
            continue
        entry = {"where": " + ".join(row["where"]) or "no position"}
        if row.get("units") and row.get("price_eur"):
            entry["units"] = row["units"]
            entry["price_eur"] = row["price_eur"]
        else:
            entry["value_eur"] = row["value_eur"]
        assets[g] = entry
    return {"date": report["date"], "price_source": report["price_source"], "assets": assets}


def read_report(out_dir: str) -> dict | None:
    """The report.json already in the folder (from the previous run), or None if there is none or it cannot be read."""
    try:
        with open(os.path.join(out_dir, "report.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def read_history(out_dir: str) -> list[dict]:
    path = os.path.join(out_dir, "history.csv")
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save(report: dict, out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    with open(os.path.join(out_dir, "positions.json"), "w", encoding="utf-8") as f:
        json.dump(positions_summary(report), f, indent=2, ensure_ascii=False)
    # history: one row per day (a second run on the same day replaces the row)
    path = os.path.join(out_dir, "history.csv")
    columns = ["date", "total_eur"] + sorted(report["groups"])
    rows: dict[str, dict] = {}
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                rows[r["date"]] = r
            columns = sorted(set(columns) | set(next(iter(rows.values())).keys() if rows else set()),
                             key=lambda c: (c not in ("date", "total_eur"), c))
    new = {"date": report["date"], "total_eur": round(report["total_eur"], 2)}
    for g, row in report["groups"].items():
        new[g] = round(row["value_eur"], 2)
    rows[report["date"]] = new
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for day in sorted(rows):
            w.writerow({c: rows[day].get(c, "") for c in columns})
