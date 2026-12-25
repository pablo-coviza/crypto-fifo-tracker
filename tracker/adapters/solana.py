"""Balances on Solana through public JSON-RPC: native SOL and SPL tokens (Token-2022 included)."""
from __future__ import annotations

from decimal import Decimal

import requests

from ..domain.models import Holding
from ._http import TIMEOUT, brief, session_with_retries

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"


class SolanaRpc:
    def __init__(self, rpc: str, session: requests.Session | None = None):
        self.rpc = rpc
        self.s = session or session_with_retries()

    def _call(self, method: str, params: list) -> dict:
        r = self.s.post(self.rpc, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=TIMEOUT)
        r.raise_for_status()
        body = r.json()
        if "error" in body:
            raise RuntimeError(f"Solana {method}: {body['error']}")
        return body["result"]

    def sol(self, address: str) -> Decimal:
        return Decimal(self._call("getBalance", [address])["value"]) / Decimal(10**9)

    def tokens(self, address: str) -> list[tuple[str, Decimal]]:
        out = []
        for program in (TOKEN_PROGRAM, TOKEN_2022):
            res = self._call("getTokenAccountsByOwner", [address, {"programId": program}, {"encoding": "jsonParsed"}])
            for account in res.get("value", []):
                info = account["account"]["data"]["parsed"]["info"]
                qty = Decimal(info["tokenAmount"]["uiAmountString"])
                if qty > 0:
                    out.append((info["mint"], qty))
        return out


def solana_holdings(config: dict, contracts: dict[str, dict], rpc: SolanaRpc, warnings: list[str],
                    failures: list[tuple[str, str | None]] | None = None) -> list[Holding]:
    """`failures` receives (where, None) for each wallet that could not be read in full."""
    failures = failures if failures is not None else []
    out: list[Holding] = []
    groups = {k.upper(): v for k, v in config.get("groups", {}).items()}
    mints = {}
    for cid in config.get("solana_tokens", []):
        platform = contracts.get(cid, {}).get("platforms", {}).get("solana")
        if platform:
            mints[platform["contract"]] = (cid, contracts[cid]["symbol"])
    for w in config["wallets"].get("solana", []):
        if not w.get("address"):
            continue
        where = f"{w['name']} (solana)"
        try:
            read: list[Holding] = []  # all or nothing: a half read is never mixed with yesterday's balance
            sol = rpc.sol(w["address"])
            if sol > 0:
                read.append(Holding("SOL", sol, where, "SOL", "solana"))
            for mint, qty in rpc.tokens(w["address"]):
                if mint in mints:
                    cid, sym = mints[mint]
                    note = "liquid staking" if sym == "JITOSOL" else ""
                    read.append(Holding(sym, qty, where, groups.get(sym, sym), cid, note))
                else:
                    read.append(Holding(mint[:6] + "…", qty, where, "OTHER", None, f"unknown mint {mint}"))
            out += read
        except Exception as e:  # noqa: BLE001
            warnings.append(f"{where}: error reading Solana ({brief(e)})")
            failures.append((where, None))
    return out
