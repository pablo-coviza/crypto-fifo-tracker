"""When a source does not answer, the adapter notes it in `failures` so the report keeps its last known balance."""
from decimal import Decimal as D

from tracker.adapters._http import brief
from tracker.adapters.bitcoin import bitcoin_holdings
from tracker.adapters.evm import evm_holdings
from tracker.adapters.solana import solana_holdings

CONFIG = {
    "groups": {"USDC": "STABLE"},
    "wallets": {
        "evm": [{"name": "Hot wallet", "address": "0xabc"}, {"name": "Not filled in", "address": ""}],
        "solana": [{"name": "Solana wallet", "address": "So1"}],
        "bitcoin": [{"name": "Hardware wallet", "address": "bc1q"}],
    },
    "evm_networks": {
        "ethereum": {"rpc": "https://eth", "native": "ethereum", "native_symbol": "ETH"},
        "base": {"rpc": "https://base", "native": "ethereum", "native_symbol": "ETH"},
    },
    "evm_tokens": ["usd-coin"],
    "solana_tokens": ["usd-coin"],
}
CONTRACTS = {"usd-coin": {"symbol": "USDC", "platforms": {
    "ethereum": {"contract": "0xusdc-eth", "decimals": 6},
    "base": {"contract": "0xusdc-base", "decimals": 6},
    "solana": {"contract": "MintUSDC", "decimals": 6},
}}}


class FakeEvm:
    def __init__(self, networks_down=(), broken_contracts=()):
        self.networks_down, self.broken_contracts = networks_down, broken_contracts

    def native(self, rpc, address):
        if rpc in self.networks_down:
            raise RuntimeError("no answer")
        return D("0.5")

    def token(self, rpc, contract, address, decimals):
        if contract in self.broken_contracts:
            raise RuntimeError("unreadable answer")
        return D("10")


def test_evm_a_network_that_is_down_is_noted_whole_and_the_others_are_read():
    warnings, failures = [], []
    out = evm_holdings(CONFIG, CONTRACTS, FakeEvm(networks_down=("https://base",)), warnings, failures)
    assert failures == [("Hot wallet (base)", None)]
    assert {(h.symbol, h.where) for h in out} == {("ETH", "Hot wallet (ethereum)"), ("USDC", "Hot wallet (ethereum)")}
    assert len(warnings) == 1 and "Hot wallet (base)" in warnings[0]


def test_evm_a_broken_token_is_noted_with_its_symbol():
    warnings, failures = [], []
    out = evm_holdings(CONFIG, CONTRACTS, FakeEvm(broken_contracts=("0xusdc-eth",)), warnings, failures)
    assert failures == [("Hot wallet (ethereum)", "USDC")]
    assert ("ETH", "Hot wallet (ethereum)") in {(h.symbol, h.where) for h in out}   # the native coin was read
    assert ("USDC", "Hot wallet (ethereum)") not in {(h.symbol, h.where) for h in out}


def test_evm_works_without_a_list_of_failures():
    assert evm_holdings(CONFIG, CONTRACTS, FakeEvm(networks_down=("https://eth", "https://base")), []) == []


def test_evm_a_wallet_without_an_address_is_skipped():
    out = evm_holdings(CONFIG, CONTRACTS, FakeEvm(), [], [])
    assert {h.where.split(" (")[0] for h in out} == {"Hot wallet"}


class FakeSolana:
    def __init__(self, tokens_broken=False):
        self.tokens_broken = tokens_broken

    def sol(self, address):
        return D("0.03")

    def tokens(self, address):
        if self.tokens_broken:
            raise RuntimeError("429 Too Many Requests")
        return [("MintUSDC", D("2.4")), ("MintOfSomethingElse", D("7"))]


def test_solana_a_half_read_leaves_no_partial_balances():
    # SOL was read but the tokens were not: everything is dropped, so yesterday's balance is never mixed with half of today's
    warnings, failures = [], []
    out = solana_holdings(CONFIG, CONTRACTS, FakeSolana(tokens_broken=True), warnings, failures)
    assert out == []
    assert failures == [("Solana wallet (solana)", None)]


def test_solana_a_full_read_notes_no_failures():
    warnings, failures = [], []
    out = solana_holdings(CONFIG, CONTRACTS, FakeSolana(), warnings, failures)
    assert [(h.symbol, h.units, h.group) for h in out[:2]] == [("SOL", D("0.03"), "SOL"), ("USDC", D("2.4"), "STABLE")]
    assert failures == [] and warnings == []


def test_solana_a_token_that_is_not_in_the_config_is_listed_without_a_price():
    (_, _, unknown) = solana_holdings(CONFIG, CONTRACTS, FakeSolana(), [], [])
    assert unknown.symbol == "MintOf…" and unknown.group == "OTHER" and unknown.coingecko is None
    assert unknown.note == "unknown mint MintOfSomethingElse"


class SessionDown:
    def get(self, url, timeout=None):
        raise ConnectionError("HTTPSConnectionPool(host='blockstream.info', port=443): Max retries exceeded " + "x" * 400)


class BlockstreamSession:
    def get(self, url, timeout=None):
        class Answer:
            def raise_for_status(self):
                pass

            def json(self):
                return {"chain_stats": {"funded_txo_sum": 7_000_000, "spent_txo_sum": 2_000_000},
                        "mempool_stats": {"funded_txo_sum": 0, "spent_txo_sum": 20_000}}
        return Answer()


def test_bitcoin_an_address_that_is_down_is_noted_and_the_warning_is_short():
    warnings, failures = [], []
    assert bitcoin_holdings(CONFIG, warnings, session=SessionDown(), failures=failures) == []
    assert failures == [("Hardware wallet (bitcoin)", None)]
    assert len(warnings[0]) < 220   # the network error carries hundreds of characters


def test_bitcoin_the_balance_is_confirmed_plus_mempool():
    (h,) = bitcoin_holdings(CONFIG, [], session=BlockstreamSession())
    assert (h.symbol, h.units, h.where) == ("BTC", D("0.0498"), "Hardware wallet (bitcoin)")


def test_brief_trims_and_removes_line_breaks():
    assert brief(RuntimeError("one\n  two")) == "one two"
    assert len(brief(RuntimeError("x" * 500))) == 140
    assert brief(RuntimeError("")) == "RuntimeError"
