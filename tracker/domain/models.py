"""Domain model: no external dependencies, no network."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class Holding:
    """Units of an asset in one specific place."""
    symbol: str           # BTC, ETH, WBTC, USDC, JitoSOL...
    units: Decimal
    where: str            # "Kraken", "Hot wallet (arbitrum-one)", "Solana wallet (solana)"
    group: str            # exposure: BTC, ETH, SOL, STABLE, EUR, OTHER...
    coingecko: str | None = None   # price id; None = no price
    note: str = ""        # "wrapped (custodial)", "liquid staking", "unknown mint"...
    carried_since: str | None = None   # date of the last known balance when the source did not answer today


@dataclass
class Transaction:
    """One ledger movement, already normalised (one refid = one transaction)."""
    date: datetime
    kind: str             # buy, sell, income (staking), withdrawal, deposit, fee
    asset: str            # BTC, ETH, SOL...
    units: Decimal        # net of the fee paid in the asset (positive when coming in)
    cost_eur: Decimal     # EUR that went out (buy) or came in (sell), fee included
    fee_eur: Decimal      # total fee in EUR (the part paid in EUR plus the part paid in crypto, valued)
    ref: str = ""
    swap: bool = False    # leg of a crypto-to-crypto swap: the ledger has no EUR value for it
    fee_units: Decimal = Decimal(0)  # on a withdrawal, the network fee paid in the asset itself


@dataclass
class Lot:
    date: datetime
    units: Decimal
    unit_cost_eur: Decimal   # cost per unit, fee included
    origin: str = "buy"      # buy, income (cost 0), unknown


@dataclass
class FifoResult:
    asset: str
    lots: list[Lot] = field(default_factory=list)
    units: Decimal = Decimal(0)
    total_cost_eur: Decimal = Decimal(0)
    unknown_cost_units: Decimal = Decimal(0)
    fees_eur: Decimal = Decimal(0)
    invested_eur: Decimal = Decimal(0)       # sum of the buys (fee included)
    realized_eur: Decimal = Decimal(0)       # gain or loss already realised by sells
    realized_by_tax_year: dict[int, Decimal] = field(default_factory=dict)  # the same result, per tax year
    tax_years_to_review: set[int] = field(default_factory=set)  # years with sells of units of unknown cost
    estimated_income_eur: Decimal = Decimal(0)  # staking and similar, valued at today's price
    income_units: Decimal = Decimal(0)
    warnings: list[str] = field(default_factory=list)

    @property
    def average_cost_eur(self) -> Decimal | None:
        with_cost = self.units - self.unknown_cost_units
        if with_cost <= 0:
            return None
        return self.total_cost_eur / with_cost
