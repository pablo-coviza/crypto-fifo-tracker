"""Kraken: balances and ledger, through the API (read-only) or from a CSV exported from Kraken Pro.

The API key only needs the permissions "Query Funds" and "Query ledger entries".
It is read from the environment variables KRAKEN_API_KEY and KRAKEN_API_SECRET. It never goes in the code.
"""
from __future__ import annotations

import base64
import csv
import glob
import hashlib
import hmac
import os
import time
import urllib.parse
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal

import requests

from ..app.ports import ExchangeData
from ..domain.models import Transaction

API = "https://api.kraken.com"
INTERNAL_SUFFIXES = (".S", ".F", ".M", ".B", ".HOLD", ".P")
TRANSIENT_ERRORS = ("Rate limit", "EService:Unavailable", "EService:Busy")  # waiting fixes them


def normalize_asset(code: str, code_map: dict[str, str]) -> str:
    c = code.upper()
    for suffix in INTERNAL_SUFFIXES:
        if c.endswith(suffix):
            c = c[: -len(suffix)]
    return code_map.get(c, c)


def build_code_map(config_assets: dict) -> dict[str, str]:
    """Kraken code -> symbol used in the config ("XXBT" -> "BTC")."""
    code_map = {}
    for symbol, info in config_assets.items():
        for code in info.get("kraken", []):
            code_map[code.upper()] = symbol
    return code_map


# ---------- reading ----------

def read_csvs(directory: str) -> list[dict]:
    """Joins every Kraken Pro ledger CSV in the folder and drops duplicates by txid."""
    rows: dict[str, dict] = {}
    for path in sorted(glob.glob(os.path.join(directory, "*.csv"))):
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if not row.get("txid"):
                    continue
                row["time"] = datetime.strptime(row["time"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                rows[row["txid"]] = row
    return list(rows.values())


class KrakenApi:
    def __init__(self, key: str, secret: str, session: requests.Session | None = None):
        self.key, self.secret = key, secret
        self.s = session or requests.Session()

    def _private(self, method: str, data: dict | None = None, attempts: int = 3) -> dict:
        """Only used for queries (Balance, Ledgers): repeating them changes nothing in the account.
        Each attempt carries its own nonce and its own signature, which is what Kraken demands."""
        path = f"/0/private/{method}"
        for i in range(attempts):
            last = i == attempts - 1
            payload = dict(data or {})
            payload["nonce"] = str(int(time.time() * 1000))
            post = urllib.parse.urlencode(payload)
            sha = hashlib.sha256((payload["nonce"] + post).encode()).digest()
            signature = hmac.new(base64.b64decode(self.secret), path.encode() + sha, hashlib.sha512).digest()
            headers = {"API-Key": self.key, "API-Sign": base64.b64encode(signature).decode()}
            try:
                r = self.s.post(API + path, data=payload, headers=headers, timeout=30)
                r.raise_for_status()
                body = r.json()
            except (requests.RequestException, ValueError) as e:
                if last:
                    raise
                print(f"Kraken {method}: no answer ({type(e).__name__}); retrying", flush=True)
                time.sleep(10 * (i + 1))
                continue
            errors = body.get("error") or []
            if errors and not last and any(t in e for e in errors for t in TRANSIENT_ERRORS):
                print(f"Kraken {method}: {errors}; retrying", flush=True)
                time.sleep(10 * (i + 1))
                continue
            if errors:
                raise RuntimeError(f"Kraken {method}: {errors}")
            return body["result"]
        raise RuntimeError(f"Kraken {method}: no answer after {attempts} attempts")

    def balances(self) -> dict[str, Decimal]:
        return {k: Decimal(v) for k, v in self._private("Balance").items()}

    def ledger(self) -> list[dict]:
        """The whole ledger, 50 entries at a time, paging by offset.

        `count` ends the loop when Kraken sends it; without it, an empty page does. A page that brings nothing
        new means the offset is being ignored: better to stop with an error than to build FIFO on half a history."""
        rows: dict[str, dict] = {}
        ofs = 0
        while True:
            res = self._private("Ledgers", {"ofs": ofs})
            page = res.get("ledger") or {}
            if page and all(txid in rows for txid in page):
                raise RuntimeError("Kraken Ledgers: the same page came back twice, the offset is not being honoured")
            for txid, e in page.items():
                e = dict(e)
                e["txid"] = txid
                e["time"] = datetime.fromtimestamp(float(e["time"]), tz=timezone.utc)
                e.setdefault("feecurrency", e["asset"])
                rows[txid] = e
            total = res.get("count")
            ofs += len(page)
            if not page or (total is not None and ofs >= int(total)):
                break
            time.sleep(3)  # Kraken call limit (Ledgers costs 2 points)
        return list(rows.values())


# ---------- normalising into transactions ----------

def balances_from_csv(rows: list[dict], code_map: dict[str, str]) -> dict[str, Decimal]:
    """Last balance per (asset, wallet), added up per asset."""
    last: dict[tuple[str, str], tuple[datetime, Decimal]] = {}
    for r in rows:
        key = (r["asset"], r.get("wallet", ""))
        if key not in last or r["time"] >= last[key][0]:
            last[key] = (r["time"], Decimal(r["balance"]))
    balances: dict[str, Decimal] = defaultdict(Decimal)
    for (asset, _), (_, balance) in last.items():
        balances[normalize_asset(asset, code_map)] += balance
    return dict(balances)


def balances_from_api(api_balances: dict[str, Decimal], code_map: dict[str, str]) -> dict[str, Decimal]:
    balances: dict[str, Decimal] = defaultdict(Decimal)
    for code, qty in api_balances.items():
        balances[normalize_asset(code, code_map)] += qty
    return {k: v for k, v in balances.items() if v != 0}


def to_transactions(rows: list[dict], code_map: dict[str, str], fiat: str = "EUR") -> tuple[list[Transaction], list[str]]:
    """Groups the ledger entries by refid and turns them into buys, sells, income, withdrawals and deposits."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["refid"] or r["txid"]].append(r)

    transactions: list[Transaction] = []
    warnings: list[str] = []
    for ref, legs in groups.items():
        date = min(leg["time"] for leg in legs)
        kinds = {leg["type"] for leg in legs}
        norm = [
            dict(leg, symbol=normalize_asset(leg["asset"], code_map), amount=Decimal(leg["amount"]),
                 fee=Decimal(leg["fee"] or 0), feecurrency=normalize_asset(leg.get("feecurrency") or leg["asset"], code_map))
            for leg in legs
        ]
        fiats = [leg for leg in norm if leg["symbol"] == fiat]
        cryptos = [leg for leg in norm if leg["symbol"] != fiat]

        if kinds & {"trade", "spend", "receive"}:
            if fiats and cryptos:
                eur = sum(abs(leg["amount"]) for leg in fiats)
                fee_eur = sum(leg["fee"] for leg in norm if leg["feecurrency"] == fiat)
                for c in cryptos:
                    gross = c["amount"]
                    fee_c = c["fee"] if c["feecurrency"] == c["symbol"] else Decimal(0)
                    price = eur / abs(gross) if gross else Decimal(0)
                    fee = fee_eur + fee_c * price
                    if gross > 0:
                        transactions.append(Transaction(date, "buy", c["symbol"], gross - fee_c, eur + fee_eur, fee, ref))
                    else:
                        transactions.append(Transaction(date, "sell", c["symbol"], gross - fee_c, eur - fee_eur, fee, ref))
            elif cryptos and not fiats:
                # crypto-to-crypto swap: the ledger has no EUR value for it
                warnings.append(f"{date:%Y-%m-%d} crypto-to-crypto swap ({ref}) with no EUR value: "
                                f"treated as a withdrawal plus a deposit of unknown cost")
                for c in cryptos:
                    kind = "withdrawal" if c["amount"] < 0 else "deposit"
                    transactions.append(Transaction(date, kind, c["symbol"], c["amount"] - c["fee"], Decimal(0), Decimal(0), ref, swap=True))
            continue

        for leg in norm:
            if leg["symbol"] == fiat:
                continue  # EUR deposits and withdrawals: cash is read from the balance
            t, sub = leg["type"], (leg.get("subtype") or "").lower()
            if t == "deposit" and leg["amount"] > 0:
                transactions.append(Transaction(date, "deposit", leg["symbol"], leg["amount"] - leg["fee"], Decimal(0), Decimal(0), ref))
            elif t == "withdrawal" and leg["amount"] < 0:
                # the units going out include the network fee; it is kept apart because it is the only thing lost
                fee_units = leg["fee"] if leg["feecurrency"] == leg["symbol"] else Decimal(0)
                transactions.append(Transaction(date, "withdrawal", leg["symbol"], leg["amount"] - leg["fee"], Decimal(0), Decimal(0), ref,
                                                fee_units=fee_units))
            elif t in ("staking", "earn", "reward") and leg["amount"] > 0 and sub in ("", "reward", "autostake"):
                transactions.append(Transaction(date, "income", leg["symbol"], leg["amount"] - leg["fee"], Decimal(0), Decimal(0), ref))
            elif t in ("transfer", "earn", "staking"):
                continue  # internal moves between Kraken wallets (spot <-> earn): the net balance is the same
            else:
                warnings.append(f"{date:%Y-%m-%d} entry '{t}/{sub}' of {leg['amount']} {leg['symbol']} not handled ({ref})")
    return transactions, warnings


def load_from_api(config: dict, key: str, secret: str) -> ExchangeData:
    code_map = build_code_map(config["assets"])
    api = KrakenApi(key, secret)
    rows = api.ledger()
    balances = balances_from_api(api.balances(), code_map)
    transactions, warnings = to_transactions(rows, code_map)
    if not rows:
        warnings.append("no data (the account has no ledger entries)")
    return ExchangeData(balances, transactions, warnings, "Kraken API (read-only)")


def load_from_csv(config: dict, complete: bool = False) -> ExchangeData:
    """`complete` says the CSV holds the whole history up to today, so the stale-balance warning is not needed."""
    code_map = build_code_map(config["assets"])
    directory = config.get("kraken_csv_dir", "data/kraken")
    rows = read_csvs(directory)
    balances = balances_from_csv(rows, code_map)
    last = max((r["time"] for r in rows), default=None)
    source = f"Kraken Pro CSV, last entry {last:%Y-%m-%d}" if last else "Kraken Pro CSV (empty)"
    transactions, warnings = to_transactions(rows, code_map)
    if rows and not complete:
        warnings.insert(0, f"no API key: the Kraken balances are those of the CSV as of {last:%Y-%m-%d}, not today's; "
                           f"later buys do not count until you set KRAKEN_API_KEY and KRAKEN_API_SECRET")
    if not rows:
        warnings.append(f"no data (no API key and no CSV in {directory})")
    return ExchangeData(balances, transactions, warnings, source)


def load(config: dict) -> ExchangeData:
    """The API when the keys are set; otherwise the CSV files."""
    key, secret = os.environ.get("KRAKEN_API_KEY"), os.environ.get("KRAKEN_API_SECRET")
    if key and secret:
        return load_from_api(config, key, secret)
    return load_from_csv(config)
