"""Demo sources: invented data read from the `demo/` folder. No keys, no network.

The ledger is a CSV in the Kraken Pro export format, so the demo runs the same parsing and FIFO code as a
real run. Prices and wallet balances come from two small JSON files.
"""
from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from ..app.ports import Sources
from ..domain.models import Holding
from . import kraken

DEMO_DIR = Path(__file__).resolve().parents[2] / "demo"


def _read(directory: Path, name: str) -> dict:
    return json.loads((directory / name).read_text(encoding="utf-8"))


def demo_config(directory: Path = DEMO_DIR) -> dict:
    config = _read(directory, "config.json")
    config["kraken_csv_dir"] = str(directory / "kraken")  # so the demo works from any working folder
    return config


def demo_now(directory: Path = DEMO_DIR) -> datetime:
    """The demo always runs "as of" the same moment, so its output never changes."""
    return datetime.fromisoformat(_read(directory, "prices.json")["as_of"])


def demo_sources(directory: Path = DEMO_DIR) -> Sources:
    prices = _read(directory, "prices.json")
    wallets = _read(directory, "wallets.json")

    def holdings(chain: str) -> list[Holding]:
        return [Holding(h["symbol"], Decimal(str(h["units"])), h["where"], h["group"], h.get("coingecko"), h.get("note", ""))
                for h in wallets.get(chain, [])]

    return Sources(
        exchange=lambda config: kraken.load_from_csv(config, complete=True),
        contracts=lambda ids: {},
        prices_eur=lambda ids: ({i: Decimal(str(p)) for i, p in prices["prices_eur"].items() if i in ids}, prices["source"]),
        evm=lambda config, contracts, warnings, failures: holdings("evm"),
        solana=lambda config, contracts, warnings, failures: holdings("solana"),
        bitcoin=lambda config, warnings, failures: holdings("bitcoin"),
    )
