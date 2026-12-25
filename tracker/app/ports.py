"""Ports: what the use case needs from the outside world, with no idea of who provides it.

`tracker.adapters.live` wires the real sources (Kraken, CoinGecko, public RPCs) and `tracker.adapters.demo`
wires files with invented data. Tests pass plain functions.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, NamedTuple

from ..domain.continuity import Failure
from ..domain.models import Holding, Transaction


class ExchangeData(NamedTuple):
    balances: dict[str, Decimal]       # symbol -> units held on the exchange
    transactions: list[Transaction]    # the whole ledger, normalised
    warnings: list[str]
    source: str                        # human label: "Kraken API (read-only)", "Kraken Pro CSV, last entry ..."


@dataclass(frozen=True)
class Sources:
    """The five things the report is built from. Wallet readers append to `warnings` and `failures`
    whatever they could not read, so the report can keep the last known balance of that place."""
    exchange: Callable[[dict], ExchangeData]
    contracts: Callable[[list[str]], dict[str, dict]]
    prices_eur: Callable[[list[str]], tuple[dict[str, Decimal], str]]
    evm: Callable[[dict, dict[str, dict], list[str], list[Failure]], list[Holding]]
    solana: Callable[[dict, dict[str, dict], list[str], list[Failure]], list[Holding]]
    bitcoin: Callable[[dict, list[str], list[Failure]], list[Holding]]
