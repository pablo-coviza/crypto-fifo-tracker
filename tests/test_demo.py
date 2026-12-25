"""The demo: invented data in demo/, run through the same code as a real run. No keys, no network."""
import importlib.util
import json
import shutil
import socket
from pathlib import Path

import pytest

from tracker import main as cli
from tracker.adapters import demo, kraken

ROOT = Path(__file__).resolve().parent.parent
DATA_FILES = ("kraken/ledger.csv", "prices.json", "wallets.json", "history.csv")


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the demo tried to open a network connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def report(tmp_path, no_network, monkeypatch):
    monkeypatch.setenv("KRAKEN_API_KEY", "a-real-key-must-not-be-used")   # even with keys set, the demo stays offline
    monkeypatch.setenv("KRAKEN_API_SECRET", "c2VjcmV0")
    assert cli.main(["--demo", "--out", str(tmp_path)]) == 0
    return json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))


def test_the_demo_runs_offline_and_writes_every_output(report, tmp_path):
    assert report["demo"] is True and report["date"] == "2026-12-01"
    assert report["price_source"] == "Demo prices (invented)"
    for name in ("report.json", "positions.json", "history.csv", "dashboard.html", "dashboard-standalone.html"):
        assert (tmp_path / name).stat().st_size > 0
    assert "fonts.googleapis.com" not in (tmp_path / "dashboard-standalone.html").read_text(encoding="utf-8")


def test_the_demo_gives_the_same_report_every_time(report, tmp_path, no_network):
    again = tmp_path / "again"
    assert cli.main(["--demo", "--out", str(again)]) == 0
    assert json.loads((again / "report.json").read_text(encoding="utf-8")) == report


def test_the_demo_has_something_to_show_in_every_part_of_the_report(report):
    groups = report["groups"]
    assert report["total_eur"] == pytest.approx(sum(g["value_eur"] for g in groups.values()))
    assert sum(g["weight"] for g in groups.values()) == pytest.approx(100)
    assert groups["BTC"]["where"] == ["Hardware wallet", "Kraken"]         # moved to an own wallet: lots kept
    assert groups["BTC"]["fifo"]["unknown_cost_units"] == 0
    assert groups["BTC"]["alert"] is True                                  # outside the tolerance band
    assert groups["LINK"]["fifo"]["unknown_cost_units"] == pytest.approx(8.466)   # received in a swap
    assert groups["SOL"]["fifo"]["income_units"] == pytest.approx(0.016)   # staking rewards
    assert groups["AAVE"]["fifo"]["unrealized_eur"] is None                # closed position
    assert sorted(report["realized"]) == ["2025", "2026"]                  # sales in two tax years
    assert report["realized"]["2026"]["unvalued_swaps"] == 1
    assert all(report["change"][period] is not None for period in ("1", "7", "30"))
    assert [p["symbol"] for p in report["dust"]] == ["ETH"]
    assert report["failed_sources"] == []
    assert any("SOL from the history are no longer in the balances read" in w for w in report["warnings"])


def test_the_demo_ledger_reconciles_with_the_balances(report):
    """Units by FIFO and units read agree for every asset whose history is complete."""
    for asset in ("BTC", "ETH", "SOL", "LINK"):
        group = report["groups"][asset]
        assert group["fifo"]["units"] == pytest.approx(group["units"])


def test_the_demo_ledger_is_read_as_a_complete_history():
    data = kraken.load_from_csv(demo.demo_config(), complete=True)
    assert len(data.transactions) > 60
    assert not any("no API key" in w for w in data.warnings)
    assert all(balance >= 0 for balance in data.balances.values())


def test_the_demo_files_are_what_the_generator_writes(tmp_path):
    """Whoever changes scripts/make_demo_data.py has to run it and commit demo/ too."""
    spec = importlib.util.spec_from_file_location("make_demo_data", ROOT / "scripts" / "make_demo_data.py")
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    shutil.copyfile(ROOT / "demo" / "config.json", tmp_path / "config.json")
    generator.write_demo(tmp_path)
    for name in DATA_FILES:
        assert (tmp_path / name).read_bytes() == (ROOT / "demo" / name).read_bytes(), f"demo/{name} is out of date"


def test_the_demo_config_and_the_example_config_have_the_same_shape():
    example = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    demo_config = json.loads((ROOT / "demo" / "config.json").read_text(encoding="utf-8"))
    assert sorted(example) == sorted(demo_config)
    for key in example:
        if key not in ("wallets", "kraken_csv_dir"):
            assert example[key] == demo_config[key], key
    assert all(w["address"] == "" for chain in example["wallets"].values() for w in chain)   # no real address in the repo
