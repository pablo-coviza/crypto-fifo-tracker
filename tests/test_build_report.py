"""The whole use case with the sources replaced by plain functions: no network and no keys."""
import copy
import json
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

import pytest

from tracker.app import build_report
from tracker.app.dashboard import generate_dashboard
from tracker.app.ports import ExchangeData, Sources
from tracker.domain.models import Holding, Transaction

ROOT = Path(__file__).resolve().parent.parent
UTC = timezone.utc
NOW = datetime(2026, 12, 1, 6, 45, tzinfo=UTC)
PRICES = {"bitcoin": D("40000"), "ethereum": D("1500"), "solana": D("50"), "usd-coin": D("0.9"),
          "aave": D("85"), "chainlink": D("12"), "dogecoin": D("0.1"), "jito-staked-sol": D("70")}
CONTRACTS = {"usd-coin": {"symbol": "USDC", "platforms": {}}, "jito-staked-sol": {"symbol": "JITOSOL", "platforms": {}}}
HARDWARE = "Hardware wallet (bitcoin)"
SOLANA = "Solana wallet (solana)"


@pytest.fixture
def config():
    """The example config shipped with the repository: these tests also keep it valid."""
    return json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))


def sources(balances, transactions=(), evm=None, solana=None, bitcoin=None) -> Sources:
    """Replaces the five sources. Each wallet double gets the list of failures, like the real adapter."""
    nothing = lambda failures: []  # noqa: E731
    evm, solana, bitcoin = evm or nothing, solana or nothing, bitcoin or nothing
    return Sources(
        exchange=lambda config: ExchangeData(balances, list(transactions), [], "Test Kraken"),
        contracts=lambda ids: CONTRACTS,
        prices_eur=lambda ids: ({i: PRICES[i] for i in ids if i in PRICES}, "Test prices"),
        evm=lambda config, contracts, warnings, failures: evm(failures),
        solana=lambda config, contracts, warnings, failures: solana(failures),
        bitcoin=lambda config, warnings, failures: bitcoin(failures),
    )


def down(where):
    def double(failures):
        failures.append((where, None))
        return []
    return double


def test_a_source_that_is_down_keeps_its_last_balance_and_the_total_does_not_sink(config):
    # Most of the BTC is in the hardware wallet, and today neither the Bitcoin API nor the Solana RPC answers
    src = sources({"BTC": D("0.01")}, bitcoin=down(HARDWARE), solana=down(SOLANA))
    previous = {"date": "2026-11-30", "positions": [
        {"symbol": "BTC", "units": 0.02, "where": HARDWARE, "group": "BTC", "coingecko": "bitcoin"},
        {"symbol": "USDC", "units": 10, "where": SOLANA, "group": "STABLE"},  # old report: no price id stored
    ], "dust": [{"symbol": "JITOSOL", "units": 0.005, "where": SOLANA, "group": "SOL"}]}

    report = build_report.build(config, src, previous=previous, now=NOW)

    assert report["total_eur"] == pytest.approx(0.03 * 40000 + 10 * 0.9)   # without the carry-over: 400 EUR, not 1,209
    assert report["groups"]["BTC"]["units"] == pytest.approx(0.03)
    assert {(c["where"], c["since"], c["positions"]) for c in report["failed_sources"]} == {
        (HARDWARE, "2026-11-30", 1), (SOLANA, "2026-11-30", 2)}
    hardware = next(p for p in report["positions"] if p["where"] == HARDWARE)
    assert hardware["carried_since"] == "2026-11-30" and "last known balance" in hardware["note"]
    usdc = next(p for p in report["positions"] if p["symbol"] == "USDC")
    assert usdc["value_eur"] == pytest.approx(9.0)                          # the price is found through the symbol
    assert [p["symbol"] for p in report["dust"]] == ["JITOSOL"]             # dust is carried too, for tomorrow
    assert not any("no price" in w for w in report["warnings"])


def test_the_carry_over_chains_and_keeps_the_date_of_the_last_real_read(config):
    src = sources({"BTC": D("0.01")}, bitcoin=down(HARDWARE))
    yesterday = {"date": "2026-11-30", "positions": [
        {"symbol": "BTC", "units": 0.02, "where": HARDWARE, "group": "BTC", "coingecko": "bitcoin"}], "dust": []}
    today = build_report.build(config, src, previous=yesterday, now=NOW)
    tomorrow = build_report.build(config, src, previous=today, now=datetime(2026, 12, 2, 6, 45, tzinfo=UTC))
    assert tomorrow["failed_sources"] == [{"where": HARDWARE, "symbol": None, "since": "2026-11-30", "positions": 1}]
    assert tomorrow["total_eur"] == pytest.approx(0.03 * 40000)


def test_without_failures_the_report_carries_nothing(config):
    src = sources({"BTC": D("0.01")}, solana=lambda failures: [Holding("SOL", D("2"), SOLANA, "SOL", "solana")])
    report = build_report.build(config, src, previous={"date": "2026-11-30", "positions": [], "dust": []}, now=NOW)
    assert report["failed_sources"] == []
    assert all("carried_since" not in p for p in report["positions"])
    assert report["total_eur"] == pytest.approx(400 + 100)


def tx(date, kind, asset, units, eur, ref, swap=False):
    return Transaction(date, kind, asset, D(units), D(eur), D("0"), ref, swap=swap)


def test_realized_result_per_tax_year_and_closed_positions(config):
    transactions = [
        tx(datetime(2025, 5, 1, tzinfo=UTC), "buy", "BTC", "0.01", "500", "b-btc"),
        tx(datetime(2026, 9, 1, tzinfo=UTC), "buy", "AAVE", "0.12345678", "21.37", "b-aave"),
        tx(datetime(2026, 11, 15, tzinfo=UTC), "sell", "AAVE", "-0.12345678", "12.8", "s-aave"),
        # DOGE has no target in the config, but its sale counts for the tax year all the same
        tx(datetime(2026, 7, 1, tzinfo=UTC), "buy", "DOGE", "100", "40", "b-doge"),
        tx(datetime(2026, 10, 1, tzinfo=UTC), "sell", "DOGE", "-100", "55", "s-doge"),
        # a swap of BTC for SOL: two legs with the same reference and no EUR value
        tx(datetime(2026, 8, 1, tzinfo=UTC), "withdrawal", "BTC", "-0.001", "0", "swap-1", swap=True),
        tx(datetime(2026, 8, 1, tzinfo=UTC), "deposit", "SOL", "0.08", "0", "swap-1", swap=True),
    ]
    src = sources({"BTC": D("0.009"), "SOL": D("0.08")}, transactions)

    report = build_report.build(config, src, now=NOW)

    block = report["realized"]["2026"]
    assert block["by_asset"]["AAVE"] == pytest.approx(12.8 - 21.37)
    assert block["by_asset"]["DOGE"] == pytest.approx(15.0)
    assert block["total_eur"] == pytest.approx(12.8 - 21.37 + 15.0)
    assert block["unvalued_swaps"] == 1 and block["review"] == []
    assert list(report["realized"]) == ["2026"]              # BTC was never sold: 2025 does not appear

    aave = report["groups"]["AAVE"]["fifo"]                    # closed position
    assert aave["total_cost_eur"] == 0
    assert aave["unrealized_eur"] is None and aave["unrealized_pct"] is None
    assert aave["realized_by_tax_year"] == {"2026": pytest.approx(12.8 - 21.37)}

    btc = report["groups"]["BTC"]["fifo"]                      # open position: it keeps its unrealized gain
    assert btc["unrealized_eur"] == pytest.approx(0.009 * 40000 - 450)


def test_the_tax_time_zone_of_the_config_decides_the_year_of_a_sale(config):
    transactions = [
        tx(datetime(2026, 3, 1, tzinfo=UTC), "buy", "BTC", "0.001", "50", "b1"),
        tx(datetime(2026, 12, 31, 23, 30, tzinfo=UTC), "sell", "BTC", "-0.001", "80", "s1"),   # 00:30 on 1 January in Madrid
    ]
    madrid = build_report.build(config, sources({}, transactions), now=NOW)
    assert list(madrid["realized"]) == ["2027"] and madrid["tax_timezone"] == "Europe/Madrid"
    in_utc = build_report.build(dict(config, tax_timezone="UTC"), sources({}, transactions), now=NOW)
    assert list(in_utc["realized"]) == ["2026"] and in_utc["tax_timezone"] == "UTC"


def to_the_hardware_wallet(failures):
    return [Holding("BTC", D("0.0498"), HARDWARE, "BTC", "bitcoin")]


BUYS_AND_WITHDRAWAL = [
    Transaction(datetime(2025, 5, 1, tzinfo=UTC), "buy", "BTC", D("0.03"), D("1800"), D("5"), "b1"),
    Transaction(datetime(2025, 6, 1, tzinfo=UTC), "buy", "BTC", D("0.02"), D("1400"), D("2"), "b2"),
    Transaction(datetime(2026, 1, 10, tzinfo=UTC), "withdrawal", "BTC", D("-0.05"), D("0"), D("0"), "w1",
                fee_units=D("0.0002")),
]


def test_btc_moved_to_the_hardware_wallet_keeps_its_average_cost_and_gain(config):
    src = sources({}, BUYS_AND_WITHDRAWAL, bitcoin=to_the_hardware_wallet)   # nothing is left on Kraken
    report = build_report.build(config, src, now=NOW)
    btc = report["groups"]["BTC"]
    assert btc["where"] == ["Hardware wallet"] and btc["units"] == pytest.approx(0.0498)
    assert btc["fifo"]["unknown_cost_units"] == 0
    assert btc["fifo"]["total_cost_eur"] == pytest.approx(3188)
    assert btc["fifo"]["average_cost_eur"] == pytest.approx(3188 / 0.0498)
    assert btc["fifo"]["unrealized_eur"] == pytest.approx(0.0498 * 40000 - 3188)
    assert not any("FIFO BTC" in w for w in report["warnings"])


def test_if_the_new_wallet_is_not_in_the_config_the_report_says_so(config):
    src = sources({}, BUYS_AND_WITHDRAWAL)                             # nobody reads the wallet: balance zero
    report = build_report.build(config, src, now=NOW)
    assert report["groups"]["BTC"]["value_eur"] == 0
    assert any("FIFO BTC" in w and "config.json" in w for w in report["warnings"])


def test_a_dust_difference_raises_no_warning(config):
    # 0.00001 BTC are missing (0.40 EUR at 40,000 EUR/BTC), below the 0.50 EUR of dust_eur
    transactions = [Transaction(datetime(2025, 5, 1, tzinfo=UTC), "buy", "BTC", D("0.03"), D("1800"), D("5"), "b1")]
    report = build_report.build(config, sources({"BTC": D("0.02999")}, transactions), now=NOW)
    assert not any("FIFO BTC" in w for w in report["warnings"])
    assert report["groups"]["BTC"]["fifo"]["units"] == pytest.approx(0.02999)


def test_weights_blocks_and_the_tolerance_band(config):
    config = dict(config, band_pp=5)
    balances = {"BTC": D("0.02"), "ETH": D("0.1"), "EUR": D("50"), "DOGE": D("500")}   # 800 + 150 + 50 + 50 = 1,050 EUR
    report = build_report.build(config, sources(balances), now=NOW)
    assert report["total_eur"] == pytest.approx(1050)
    btc, eth = report["groups"]["BTC"], report["groups"]["ETH"]
    assert btc["weight"] == pytest.approx(800 / 1050 * 100) and btc["block"] == "core"
    assert btc["alert"] is True                              # 76 % against a target of 50 %: outside the 5 pp band
    assert eth["deviation_pp"] == pytest.approx(150 / 1050 * 100 - 25) and eth["alert"] is True
    assert report["groups"]["SOL"]["alert"] is True          # nothing held against a target of 15 %
    assert report["groups"]["LINK"]["alert"] is False        # 5 pp away from its target: on the edge, not outside
    assert report["groups"]["EUR"]["block"] == "outside" and report["groups"]["EUR"]["target"] is None
    assert report["groups"]["OTHER"]["value_eur"] == pytest.approx(50)   # DOGE is mapped to OTHER in the config
    assert report["core_pct"] + report["satellite_pct"] + report["outside_pct"] == pytest.approx(100)
    assert report["core_target_pct"] == 90


def test_a_holding_without_a_price_is_listed_but_left_out_of_the_weights(config):
    unknown = lambda failures: [Holding("Mint12…", D("3"), SOLANA, "OTHER", None, "unknown mint Mint123456")]  # noqa: E731
    report = build_report.build(config, sources({"BTC": D("0.01")}, solana=unknown), now=NOW)
    assert report["total_eur"] == pytest.approx(400)
    assert any(p["symbol"] == "Mint12…" and p["value_eur"] is None for p in report["positions"])
    assert any("no price" in w for w in report["warnings"])


def test_the_change_comes_from_the_history(config):
    history = [{"date": "2026-11-30", "total_eur": "380"}, {"date": "2026-11-24", "total_eur": "500"}]
    report = build_report.build(config, sources({"BTC": D("0.01")}), history=history, now=NOW)
    assert report["date"] == "2026-12-01"
    assert report["change"]["1"]["pct"] == pytest.approx((400 - 380) / 380 * 100)
    assert report["change"]["7"]["eur"] == pytest.approx(-100)
    assert report["change"]["30"] is None


def test_the_report_is_saved_and_the_dashboard_is_generated(config, tmp_path):
    report = build_report.build(config, sources({"BTC": D("0.01")}, bitcoin=down(HARDWARE)), now=NOW)
    report["warnings"].append("error with HTML inside: </script><b>x")
    build_report.save(report, str(tmp_path))
    generate_dashboard(report, str(tmp_path))

    assert build_report.read_report(str(tmp_path))["failed_sources"][0]["where"] == HARDWARE
    assert build_report.read_history(str(tmp_path))[0]["date"] == "2026-12-01"
    summary = json.loads((tmp_path / "positions.json").read_text(encoding="utf-8"))
    assert summary["assets"]["BTC"] == {"where": "Kraken", "units": 0.01, "price_eur": 40000.0}

    template = (ROOT / "tracker" / "app" / "dashboard_template.html").read_text(encoding="utf-8")
    standalone = (tmp_path / "dashboard-standalone.html").read_text(encoding="utf-8")
    browser = (tmp_path / "dashboard.html").read_text(encoding="utf-8")
    for page in (standalone, browser):
        assert "/*__REPORT__*/" not in page and "<!--__TRADINGVIEW__-->" not in page and "<!--__FONTS__-->" not in page
    assert standalone.count("</script>") == template.count("</script>")   # the warning does not close the tag early
    # the standalone page asks nothing of third parties: no web fonts and no external scripts
    assert "fonts.googleapis.com" not in standalone and "<script type=" not in standalone
    assert "fonts.googleapis.com" in browser and "s3.tradingview.com" in browser


def test_a_second_run_on_the_same_day_replaces_the_row_of_the_history(config, tmp_path):
    first = build_report.build(config, sources({"BTC": D("0.01")}), now=NOW)
    build_report.save(first, str(tmp_path))
    second = build_report.build(config, sources({"BTC": D("0.02")}), now=NOW)
    build_report.save(second, str(tmp_path))
    later = build_report.build(config, sources({"BTC": D("0.02"), "ETH": D("1")}), now=datetime(2026, 12, 2, 6, 45, tzinfo=UTC))
    build_report.save(later, str(tmp_path))
    rows = build_report.read_history(str(tmp_path))
    assert [(r["date"], r["total_eur"]) for r in rows] == [("2026-12-01", "800.0"), ("2026-12-02", "2300.0")]
    assert list(rows[0])[:2] == ["date", "total_eur"]


def test_read_report_without_a_file_or_with_a_broken_file(tmp_path):
    assert build_report.read_report(str(tmp_path)) is None
    (tmp_path / "report.json").write_text("{this is not json", encoding="utf-8")
    assert build_report.read_report(str(tmp_path)) is None
    assert build_report.read_history(str(tmp_path)) == []


def test_the_build_does_not_change_the_config_it_is_given(config):
    before = copy.deepcopy(config)
    build_report.build(config, sources({"BTC": D("0.01")}), now=NOW)
    assert config == before
