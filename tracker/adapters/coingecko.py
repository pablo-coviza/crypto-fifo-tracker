"""CoinGecko (public API, no key): prices in EUR and contract addresses per network."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from decimal import Decimal

import requests

API = "https://api.coingecko.com/api/v3"
CONTRACTS_CACHE = "data/coingecko_contracts.json"


class CoinGecko:
    def __init__(self, session: requests.Session | None = None):
        self.s = session or requests.Session()
        self.s.headers["accept"] = "application/json"

    def _get(self, path: str, params: dict | None = None, attempts: int = 4) -> dict:
        for i in range(attempts):
            try:
                r = self.s.get(API + path, params=params, timeout=30)
            except requests.RequestException as e:
                if i == attempts - 1:
                    raise
                wait = 10 * (i + 1)
                print(f"CoinGecko: no answer at {path} ({type(e).__name__}): waiting {wait}s", flush=True)
                time.sleep(wait)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                wait = 30 * (i + 1)
                print(f"CoinGecko {r.status_code} at {path}: waiting {wait}s", flush=True)
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError(f"CoinGecko: no valid answer at {path} after {attempts} attempts")

    def prices_eur(self, ids: list[str]) -> tuple[dict[str, Decimal], str]:
        ids = sorted(set(i for i in ids if i))
        if not ids:
            return {}, ""
        data = self._get("/simple/price", {"ids": ",".join(ids), "vs_currencies": "eur", "include_last_updated_at": "true"})
        prices = {k: Decimal(str(v["eur"])) for k, v in data.items() if "eur" in v}
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        return prices, f"CoinGecko, {now}"

    def contracts(self, ids: list[str], cache: str = CONTRACTS_CACHE) -> dict[str, dict]:
        """{id: {"symbol": "WBTC", "platforms": {"arbitrum-one": {"contract": "0x..", "decimals": 8}}}}
        Cached in a file: contract addresses do not change."""
        data: dict[str, dict] = {}
        if os.path.exists(cache):
            with open(cache, encoding="utf-8") as f:
                data = json.load(f)
        missing = [i for i in dict.fromkeys(ids) if i not in data]
        for cid in missing:
            try:
                c = self._get(f"/coins/{cid}", {"localization": "false", "tickers": "false", "market_data": "false",
                                               "community_data": "false", "developer_data": "false", "sparkline": "false"})
            except Exception as e:  # noqa: BLE001
                print(f"CoinGecko: could not read the contracts of {cid} ({e}); it will be retried on the next run", flush=True)
                continue
            platforms = {}
            for network, info in (c.get("detail_platforms") or {}).items():
                if info.get("contract_address"):
                    platforms[network] = {"contract": info["contract_address"], "decimals": info.get("decimal_place")}
            data[cid] = {"symbol": (c.get("symbol") or cid).upper(), "platforms": platforms}
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with open(cache, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            time.sleep(6)
        return data
