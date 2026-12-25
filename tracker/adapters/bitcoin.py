"""Balance of Bitcoin addresses through the public Blockstream API (no key)."""
from __future__ import annotations

from decimal import Decimal

import requests

from ..domain.models import Holding
from ._http import TIMEOUT, brief, session_with_retries


def bitcoin_holdings(config: dict, warnings: list[str], session: requests.Session | None = None,
                     failures: list[tuple[str, str | None]] | None = None) -> list[Holding]:
    """`failures` receives (where, None) for each address that could not be read."""
    failures = failures if failures is not None else []
    s = session or session_with_retries()
    base = config.get("bitcoin_api", "https://blockstream.info/api").rstrip("/")
    out: list[Holding] = []
    for w in config["wallets"].get("bitcoin", []):
        if not w.get("address"):
            continue
        where = f"{w['name']} (bitcoin)"
        try:
            r = s.get(f"{base}/address/{w['address']}", timeout=TIMEOUT)
            r.raise_for_status()
            d = r.json()
            sats = 0
            for k in ("chain_stats", "mempool_stats"):
                sats += d[k]["funded_txo_sum"] - d[k]["spent_txo_sum"]
            if sats > 0:
                out.append(Holding("BTC", Decimal(sats) / Decimal(10**8), where, "BTC", "bitcoin"))
        except Exception as e:  # noqa: BLE001
            warnings.append(f"{where}: error reading Bitcoin ({brief(e)})")
            failures.append((where, None))
    return out
