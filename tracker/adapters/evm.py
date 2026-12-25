"""Balances on EVM networks through public JSON-RPC: native coin (ETH, POL) and ERC-20 tokens."""
from __future__ import annotations

from decimal import Decimal

import requests

from ..domain.models import Holding
from ._http import TIMEOUT, brief, session_with_retries

SEL_BALANCE_OF = "0x70a08231"
SEL_DECIMALS = "0x313ce567"


class EvmRpc:
    def __init__(self, session: requests.Session | None = None):
        self.s = session or session_with_retries()

    def _call(self, rpc: str, method: str, params: list) -> str:
        r = self.s.post(rpc, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=TIMEOUT)
        r.raise_for_status()
        body = r.json()
        if "error" in body:
            raise RuntimeError(f"{rpc} {method}: {body['error']}")
        return body["result"]

    def native(self, rpc: str, address: str) -> Decimal:
        wei = int(self._call(rpc, "eth_getBalance", [address, "latest"]), 16)
        return Decimal(wei) / Decimal(10**18)

    def token(self, rpc: str, contract: str, address: str, decimals: int | None) -> Decimal:
        data = SEL_BALANCE_OF + address.lower().replace("0x", "").rjust(64, "0")
        raw = self._call(rpc, "eth_call", [{"to": contract, "data": data}, "latest"])
        if raw in ("0x", None):
            return Decimal(0)
        if decimals is None:
            decimals = int(self._call(rpc, "eth_call", [{"to": contract, "data": SEL_DECIMALS}, "latest"]), 16)
        return Decimal(int(raw, 16)) / Decimal(10**decimals)


def evm_holdings(config: dict, contracts: dict[str, dict], rpc: EvmRpc, warnings: list[str],
                 failures: list[tuple[str, str | None]] | None = None) -> list[Holding]:
    """`failures` receives what could not be read: (where, None) if the network does not answer, (where, symbol) if one token fails."""
    failures = failures if failures is not None else []
    out: list[Holding] = []
    groups = {k.upper(): v for k, v in config.get("groups", {}).items()}
    for w in config["wallets"].get("evm", []):
        if not w.get("address"):
            continue
        for network, info in config["evm_networks"].items():
            where = f"{w['name']} ({network})"
            try:
                native = rpc.native(info["rpc"], w["address"])
            except Exception as e:  # noqa: BLE001
                warnings.append(f"{where}: no answer from the RPC ({brief(e)})")
                failures.append((where, None))
                continue
            sym = info["native_symbol"]
            if native > 0:
                out.append(Holding(sym, native, where, groups.get(sym, sym), info["native"]))
            for cid in config.get("evm_tokens", []):
                platform = contracts.get(cid, {}).get("platforms", {}).get(network)
                if not platform:
                    continue
                try:
                    qty = rpc.token(info["rpc"], platform["contract"], w["address"], platform.get("decimals"))
                except Exception as e:  # noqa: BLE001
                    warnings.append(f"{where} {cid}: error reading the token ({brief(e)})")
                    failures.append((where, contracts[cid]["symbol"]))
                    continue
                if qty > 0:
                    sym = contracts[cid]["symbol"]
                    note = "wrapped (custodial)" if sym in ("WBTC", "CBBTC") else ""
                    out.append(Holding(sym, qty, where, groups.get(sym, sym), cid, note))
    return out
