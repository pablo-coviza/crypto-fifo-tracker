from decimal import Decimal as D

from tracker.domain.continuity import last_known_balance

HARDWARE = "Hardware wallet (bitcoin)"
SOLANA = "Solana wallet (solana)"
HOT = "Hot wallet (ethereum)"

PREVIOUS = {
    "date": "2026-11-30",
    "positions": [
        {"symbol": "BTC", "units": 0.05, "where": HARDWARE, "group": "BTC", "coingecko": "bitcoin"},
        {"symbol": "USDC", "units": 25, "where": SOLANA, "group": "STABLE"},
        # this one was already being carried: the Solana RPC has been down since the 27th
        {"symbol": "SOL", "units": 1.495, "where": SOLANA, "group": "SOL", "carried_since": "2026-11-27"},
        {"symbol": "ETH", "units": 0.5, "where": HOT, "group": "ETH"},
        {"symbol": "USDC", "units": 10, "where": HOT, "group": "STABLE"},
    ],
    "dust": [{"symbol": "JITOSOL", "units": 0.003, "where": SOLANA, "group": "SOL"}],
}


def test_a_place_that_is_down_recovers_all_its_positions_dust_included():
    recovered, failed = last_known_balance([(SOLANA, None)], PREVIOUS)
    assert {r["symbol"] for r in recovered} == {"USDC", "SOL", "JITOSOL"}
    assert all(r["where"] == SOLANA for r in recovered)
    by_symbol = {r["symbol"]: r for r in recovered}
    assert by_symbol["USDC"]["carried_since"] == "2026-11-30"
    assert by_symbol["SOL"]["carried_since"] == "2026-11-27"  # the date of the last real read is kept
    assert failed == [{"where": SOLANA, "symbol": None, "since": "2026-11-27", "positions": 3}]


def test_the_units_come_back_exact():
    (r,), _ = last_known_balance([(HARDWARE, None)], PREVIOUS)
    assert r["units"] == D("0.05")
    assert r["coingecko"] == "bitcoin" and r["group"] == "BTC"


def test_a_token_that_is_down_recovers_only_that_token():
    recovered, failed = last_known_balance([(HOT, "USDC")], PREVIOUS)
    assert [(r["symbol"], r["units"]) for r in recovered] == [("USDC", D("10"))]
    assert failed[0]["positions"] == 1


def test_the_failure_of_the_whole_place_absorbs_those_of_its_tokens_and_the_repeated_ones():
    failures = [(HOT, "USDC"), (HOT, None), (HOT, None)]
    recovered, failed = last_known_balance(failures, PREVIOUS)
    assert sorted(r["symbol"] for r in recovered) == ["ETH", "USDC"]  # once each, not twice
    assert len(failed) == 1 and failed[0]["symbol"] is None


def test_without_a_previous_report_no_balance_is_made_up():
    recovered, failed = last_known_balance([(SOLANA, None)], None)
    assert recovered == []
    assert failed == [{"where": SOLANA, "symbol": None, "since": None, "positions": 0}]


def test_a_place_with_no_balance_in_the_previous_report():
    recovered, failed = last_known_balance([("Hot wallet (polygon-pos)", None)], PREVIOUS)
    assert recovered == [] and failed[0]["positions"] == 0 and failed[0]["since"] is None


def test_without_failures_there_is_nothing_to_recover():
    assert last_known_balance([], PREVIOUS) == ([], [])
