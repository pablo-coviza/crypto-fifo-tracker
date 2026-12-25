from datetime import datetime, timezone
from decimal import Decimal as D
from zoneinfo import ZoneInfo

from tracker.domain.fifo import compute_fifo, reconcile_with_balance, tax_year
from tracker.domain.models import Transaction


def tx(kind, units, cost, day, fee="0", asset="BTC"):
    return Transaction(datetime(2025, 1, day), kind, asset, D(units), D(cost), D(fee), f"r{day}")


def test_buys_add_up_cost_and_fees():
    r = compute_fifo("BTC", [tx("buy", "0.001", "80", 1, "0.3"), tx("buy", "0.002", "170", 2, "0.4")])
    assert r.units == D("0.003")
    assert r.total_cost_eur == D("250")
    assert r.average_cost_eur == D("250") / D("0.003")
    assert r.fees_eur == D("0.7")
    assert r.invested_eur == D("250")


def test_sell_consumes_fifo_and_computes_the_realized_result():
    r = compute_fifo("BTC", [
        tx("buy", "0.001", "50", 1),     # 50,000 EUR/BTC
        tx("buy", "0.001", "70", 2),     # 70,000 EUR/BTC
        tx("sell", "-0.0015", "120", 3),  # sold at 80,000 EUR/BTC
    ])
    # it consumes the whole first lot (50) and half of the second (35) = 85 of cost
    assert r.units == D("0.0005")
    assert r.total_cost_eur == D("35")
    assert r.realized_eur == D("120") - D("85")


def test_withdrawal_to_an_own_wallet_keeps_the_lots_and_their_cost():
    r = compute_fifo("ETH", [tx("buy", "1", "2000", 1, asset="ETH"), tx("withdrawal", "-0.4", "0", 2, "1.5", asset="ETH")])
    assert r.units == D("1")            # still mine, on Kraken or in my wallet
    assert r.realized_eur == 0
    assert r.total_cost_eur == D("2000")
    assert r.fees_eur == D("1.5")


def test_staking_income_comes_in_at_zero_cost():
    r = compute_fifo("SOL", [tx("buy", "1", "100", 1, asset="SOL"), tx("income", "0.01", "0", 2, asset="SOL")])
    assert r.units == D("1.01")
    assert r.total_cost_eur == D("100")
    assert r.income_units == D("0.01")


def test_a_balance_older_than_the_history_becomes_unknown_cost():
    r = compute_fifo("BTC", [tx("buy", "0.001", "80", 1)])
    reconcile_with_balance(r, D("0.021"))
    assert r.units == D("0.021")
    assert r.unknown_cost_units == D("0.02")
    assert r.average_cost_eur == D("80000")  # only over the units with a cost
    assert r.warnings


def test_selling_more_than_the_lots_warns():
    r = compute_fifo("BTC", [tx("buy", "0.001", "80", 1), tx("sell", "-0.002", "160", 2)])
    assert any("missing" in w for w in r.warnings)
    assert r.units == D("-0.001")


def test_selling_everything_leaves_the_cost_at_exactly_zero():
    # 21.37 / 0.12345678 is not exact: a residue of -1e-26 was left as cost and the dashboard drew a gain of -100 %
    cost, units = D("21.37"), D("0.12345678")
    assert units * (cost / units) - cost == D("1e-26")   # the case really has the rounding residue
    r = compute_fifo("AAVE", [tx("buy", "0.12345678", "21.37", 1, asset="AAVE"),
                              tx("sell", "-0.12345678", "12.8", 2, asset="AAVE")])
    assert r.units == 0 and not r.lots
    assert r.total_cost_eur == 0
    assert abs(r.realized_eur - (D("12.8") - D("21.37"))) < D("1e-20")  # the residue stays far below a cent


def test_the_realized_result_is_split_by_tax_year():
    utc = timezone.utc
    r = compute_fifo("BTC", [
        Transaction(datetime(2025, 3, 1, tzinfo=utc), "buy", "BTC", D("0.002"), D("100"), D(0), "b1"),
        Transaction(datetime(2025, 6, 1, tzinfo=utc), "sell", "BTC", D("-0.001"), D("70"), D(0), "s1"),
        Transaction(datetime(2026, 2, 1, tzinfo=utc), "sell", "BTC", D("-0.001"), D("40"), D(0), "s2"),
    ])
    assert r.realized_by_tax_year == {2025: D("20"), 2026: D("-10")}
    assert r.realized_eur == D("10")
    assert not r.tax_years_to_review


def test_the_tax_year_is_the_year_in_the_tax_time_zone():
    utc = timezone.utc
    assert tax_year(datetime(2026, 12, 31, 22, 30, tzinfo=utc)) == 2026
    assert tax_year(datetime(2026, 12, 31, 23, 30, tzinfo=utc)) == 2027  # already 00:30 on 1 January in Madrid
    assert tax_year(datetime(2026, 12, 31, 23, 30)) == 2026               # without a time zone it is taken as it is
    assert tax_year(datetime(2026, 12, 31, 23, 30, tzinfo=utc), utc) == 2026
    assert tax_year(datetime(2027, 1, 1, 3, 0, tzinfo=utc), ZoneInfo("America/New_York")) == 2026


def test_a_sale_near_midnight_lands_in_the_year_of_the_tax_time_zone():
    utc = timezone.utc
    txs = [
        Transaction(datetime(2026, 3, 1, tzinfo=utc), "buy", "BTC", D("0.001"), D("50"), D(0), "b1"),
        Transaction(datetime(2026, 12, 31, 23, 30, tzinfo=utc), "sell", "BTC", D("-0.001"), D("80"), D(0), "s1"),
    ]
    assert compute_fifo("BTC", txs).realized_by_tax_year == {2027: D("30")}
    assert compute_fifo("BTC", txs, utc).realized_by_tax_year == {2026: D("30")}


def test_selling_units_of_unknown_cost_flags_the_tax_year_for_review():
    r = compute_fifo("BTC", [tx("deposit", "0.001", "0", 1), tx("sell", "-0.001", "80", 2)])
    assert r.realized_by_tax_year == {2025: D("80")}  # overstated: the cost is not on record
    assert r.tax_years_to_review == {2025}


# ---------- transfers to own wallets ----------

def withdrawal(units, fee_units, day, asset="BTC", swap=False):
    return Transaction(datetime(2025, 1, day), "withdrawal", asset, D(units), D(0), D(0), f"w{day}",
                       swap=swap, fee_units=D(fee_units))


def test_moving_everything_to_an_own_wallet_keeps_the_average_cost():
    r = compute_fifo("BTC", [
        tx("buy", "0.03", "1800", 1, "5"),             # 60,000 EUR/BTC
        tx("buy", "0.02", "1400", 2, "2"),
        withdrawal("-0.05", "0.0002", 10),             # 0.0498 arrive; 0.0002 are the network fee
    ])
    reconcile_with_balance(r, D("0.0498"))             # what is read in the wallet
    assert r.units == D("0.0498")
    assert r.unknown_cost_units == 0
    assert r.total_cost_eur == D("3188")               # 3,200 minus the 12 EUR that the 0.0002 BTC of the fee cost
    assert r.fees_eur == D("19")                       # 5 + 2 from the buys and 12 for the network fee, at cost
    assert r.average_cost_eur == D("3188") / D("0.0498")
    assert r.realized_eur == 0 and not r.warnings


def test_what_comes_back_from_the_wallet_creates_no_new_lot():
    r = compute_fifo("ETH", [
        tx("buy", "1", "2000", 1, asset="ETH"),
        withdrawal("-0.4", "0", 2, asset="ETH"),
        tx("deposit", "0.3", "0", 3, asset="ETH"),
    ])
    assert r.units == D("1") and len(r.lots) == 1
    assert r.unknown_cost_units == 0 and not r.warnings


def test_a_deposit_larger_than_what_was_outside_leaves_the_rest_with_unknown_cost():
    r = compute_fifo("ETH", [
        tx("buy", "1", "2000", 1, asset="ETH"),
        withdrawal("-0.4", "0", 2, asset="ETH"),
        tx("deposit", "0.5", "0", 3, asset="ETH"),   # 0.4 come back; 0.1 are new
    ])
    assert r.units == D("1.1")
    assert r.unknown_cost_units == D("0.1")
    assert r.total_cost_eur == D("2000")
    assert any("0.1 ETH arrived with no known cost" in w for w in r.warnings)


def test_a_deposit_with_nothing_outside_still_comes_in_with_unknown_cost():
    r = compute_fifo("ETH", [tx("deposit", "0.003", "0", 1, asset="ETH")])
    assert r.unknown_cost_units == D("0.003") and r.warnings


def test_the_leg_handed_over_in_a_swap_does_consume_lots():
    r = compute_fifo("BTC", [tx("buy", "0.002", "100", 1), withdrawal("-0.001", "0", 2, swap=True)])
    assert r.units == D("0.001")
    assert r.total_cost_eur == D("50")
    assert r.realized_eur == 0                         # there is no EUR value to work out a result with


def test_the_leg_received_in_a_swap_is_not_taken_for_a_return():
    received = Transaction(datetime(2025, 1, 3), "deposit", "SOL", D("0.5"), D(0), D(0), "p1", swap=True)
    r = compute_fifo("SOL", [tx("buy", "1", "100", 1, asset="SOL"), withdrawal("-1", "0", 2, asset="SOL"), received])
    assert r.units == D("1.5")
    assert r.unknown_cost_units == D("0.5")            # even with units outside, this is a buy paid in another crypto


def test_what_is_no_longer_in_the_balances_leaves_from_the_oldest_lots():
    r = compute_fifo("SOL", [
        tx("buy", "1", "100", 1, asset="SOL"),
        tx("buy", "1", "200", 2, asset="SOL"),
        withdrawal("-1", "0", 3, asset="SOL"),
    ])
    reconcile_with_balance(r, D("1.5"))                # 0.5 SOL were spent on-chain from the wallet
    assert r.units == D("1.5")
    assert r.total_cost_eur == D("250")                # the 100 EUR lot loses half
    assert any("0.5 SOL from the history are no longer" in w and "config.json" in w for w in r.warnings)


def test_a_dust_difference_is_taken_without_a_warning():
    r = compute_fifo("SOL", [tx("buy", "2", "300", 1, asset="SOL")])
    reconcile_with_balance(r, D("1.9995"), tolerance=D("0.001"))
    assert r.units == D("1.9995")
    assert r.total_cost_eur == D("300") - D("0.0005") * D("150")
    assert not r.warnings


def test_a_wallet_missing_from_the_config_takes_everything_out_and_warns():
    # Everything is withdrawn and the new address is not in config.json yet: the balance read is zero
    r = compute_fifo("BTC", [tx("buy", "0.03", "1800", 1), withdrawal("-0.03", "0", 2)])
    reconcile_with_balance(r, D("0"))
    assert r.units == 0 and r.total_cost_eur == 0 and not r.lots
    assert any("config.json" in w for w in r.warnings)


def test_warnings_write_units_without_trailing_zeros():
    r = compute_fifo("SOL", [tx("buy", "2.00000000", "300", 1, asset="SOL")])
    reconcile_with_balance(r, D("1.49500000"))
    assert any(w.startswith("0.505 SOL ") for w in r.warnings)
