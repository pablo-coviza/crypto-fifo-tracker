"""The real sources: Kraken, CoinGecko and the public RPCs of each network."""
from __future__ import annotations

from ..app.ports import Sources
from . import bitcoin, evm, kraken, solana
from .coingecko import CoinGecko


def live_sources() -> Sources:
    cg = CoinGecko()
    return Sources(
        exchange=kraken.load,
        contracts=cg.contracts,
        prices_eur=cg.prices_eur,
        evm=lambda config, contracts, warnings, failures: evm.evm_holdings(config, contracts, evm.EvmRpc(), warnings, failures),
        solana=lambda config, contracts, warnings, failures: solana.solana_holdings(
            config, contracts, solana.SolanaRpc(config["solana_rpc"]), warnings, failures),
        bitcoin=lambda config, warnings, failures: bitcoin.bitcoin_holdings(config, warnings, failures=failures),
    )
