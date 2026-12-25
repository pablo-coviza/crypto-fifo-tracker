"""The command line: what a first-time user sees."""
import json
from decimal import Decimal as D

from tracker import main as cli
from tracker.app.ports import ExchangeData, Sources


def test_without_a_config_it_explains_what_to_do(tmp_path, capsys):
    code = cli.main(["--config", str(tmp_path / "config.json"), "--out", str(tmp_path / "out")])
    assert code == 2
    message = capsys.readouterr().err
    assert "config.example.json" in message and "--demo" in message
    assert not (tmp_path / "out").exists()


def test_a_run_with_your_own_config_reuses_what_the_previous_run_left(tmp_path, monkeypatch, capsys):
    config = {"targets": {"BTC": {"block": "core", "weight": 100}},
              "assets": {"BTC": {"coingecko": "bitcoin", "kraken": ["XXBT"]}},
              "wallets": {}, "evm_networks": {}, "solana_rpc": "https://example.invalid"}
    (tmp_path / "config.json").write_text(json.dumps(config), encoding="utf-8")
    prices = {"bitcoin": D("40000")}
    fake = Sources(
        exchange=lambda config: ExchangeData({"BTC": D("0.01")}, [], [], "Test Kraken"),
        contracts=lambda ids: {},
        prices_eur=lambda ids: ({i: prices[i] for i in ids if i in prices}, "Test prices"),
        evm=lambda config, contracts, warnings, failures: [],
        solana=lambda config, contracts, warnings, failures: [],
        bitcoin=lambda config, warnings, failures: [],
    )
    monkeypatch.setattr(cli.live, "live_sources", lambda: fake)
    out = tmp_path / "out"

    assert cli.main(["--config", str(tmp_path / "config.json"), "--out", str(out), "--no-dashboard"]) == 0
    assert not (out / "dashboard.html").exists()
    assert "Total: 400.00 EUR" in capsys.readouterr().out

    prices["bitcoin"] = D("44000")
    assert cli.main(["--config", str(tmp_path / "config.json"), "--out", str(out)]) == 0
    assert (out / "dashboard.html").exists()
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["total_eur"] == 440 and "demo" not in report
    assert len((out / "history.csv").read_text(encoding="utf-8").splitlines()) == 2   # header + one row: same day
