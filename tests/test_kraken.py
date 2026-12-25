import base64
from datetime import datetime, timezone
from decimal import Decimal as D

import pytest
import requests

from tracker.adapters import kraken
from tracker.adapters.kraken import KrakenApi, balances_from_csv, build_code_map, normalize_asset, to_transactions

CODE_MAP = build_code_map({"BTC": {"kraken": ["XXBT", "XBT", "BTC"]}, "EUR": {"kraken": ["ZEUR", "EUR"]}})
T = datetime(2025, 1, 15, 9, 30, 0, tzinfo=timezone.utc)


def row(txid, refid, kind, asset, amount, fee, balance, feecurrency="", t=T, subtype=""):
    return {"txid": txid, "refid": refid, "time": t, "type": kind, "subtype": subtype, "asset": asset,
            "wallet": "spot / main", "amount": amount, "fee": fee, "balance": balance, "feecurrency": feecurrency}


def test_trade_with_the_fee_paid_in_btc():
    rows = [
        row("L1", "TQ1", "trade", "EUR", "-100.0", "0.0", "0.0"),
        row("L2", "TQ1", "trade", "BTC", "0.00125000", "0.00000500", "0.02000000", "BTC"),
    ]
    txs, warnings = to_transactions(rows, CODE_MAP)
    assert not warnings
    (t,) = txs
    assert t.kind == "buy" and t.asset == "BTC"
    assert t.units == D("0.001245")               # net of the fee in BTC
    assert t.cost_eur == D("100")
    assert abs(t.fee_eur - D("0.4")) < D("0.001")  # 0.000005 BTC at 80,000 EUR/BTC


def test_instant_buy_with_spend_and_receive():
    rows = [
        row("L1", "TS1", "spend", "EUR", "-99.01", "0.99", "0.0", "EUR"),
        row("L2", "TS1", "receive", "BTC", "0.0011", "0.0", "0.0211"),
    ]
    (t,), warnings = to_transactions(rows, CODE_MAP)
    assert t.kind == "buy"
    assert t.units == D("0.0011")
    assert t.cost_eur == D("100.00")
    assert t.fee_eur == D("0.99")


def test_a_sale_for_euros_nets_the_fee_from_the_proceeds():
    rows = [
        row("L1", "TQ2", "trade", "BTC", "-0.001", "0.0", "0.019"),
        row("L2", "TQ2", "trade", "EUR", "80.0", "0.32", "79.68", "EUR"),
    ]
    (t,), warnings = to_transactions(rows, CODE_MAP)
    assert t.kind == "sell" and t.units == D("-0.001")
    assert t.cost_eur == D("79.68") and t.fee_eur == D("0.32")
    assert warnings == []


def test_a_eur_deposit_creates_no_transaction():
    (txs, warnings) = to_transactions([row("L1", "F1", "deposit", "EUR", "100.0", "0.0", "100.0")], CODE_MAP)
    assert txs == [] and warnings == []


def test_kraken_codes():
    assert normalize_asset("XXBT", CODE_MAP) == "BTC"
    assert normalize_asset("ZEUR", CODE_MAP) == "EUR"
    assert normalize_asset("ETH2.S", CODE_MAP) == "ETH2"


def test_balances_from_csv_take_the_last_balance():
    rows = [
        row("L1", "A", "trade", "BTC", "0.001", "0", "0.001", t=datetime(2025, 1, 1, tzinfo=timezone.utc)),
        row("L2", "B", "trade", "BTC", "0.001", "0", "0.002", t=datetime(2025, 2, 1, tzinfo=timezone.utc)),
        row("L3", "C", "deposit", "EUR", "5", "0", "5", t=datetime(2025, 3, 1, tzinfo=timezone.utc)),
    ]
    assert balances_from_csv(rows, CODE_MAP) == {"BTC": D("0.002"), "EUR": D("5")}


def test_a_crypto_to_crypto_swap_is_flagged():
    rows = [
        row("L1", "TP1", "trade", "BTC", "-0.0001", "0", "0.01"),
        row("L2", "TP1", "trade", "SOL", "0.08", "0", "0.08"),
    ]
    txs, warnings = to_transactions(rows, CODE_MAP)
    assert [(t.kind, t.asset) for t in txs] == [("withdrawal", "BTC"), ("deposit", "SOL")]
    assert all(t.swap for t in txs)
    assert any("swap" in w for w in warnings)


def test_a_buy_with_euros_is_not_a_swap():
    rows = [
        row("L1", "TQ1", "trade", "EUR", "-100.0", "0.0", "0.0"),
        row("L2", "TQ1", "trade", "BTC", "0.0012", "0", "0.0012"),
    ]
    (t,), _ = to_transactions(rows, CODE_MAP)
    assert not t.swap


def test_a_withdrawal_keeps_the_network_fee_apart():
    rows = [row("L1", "W1", "withdrawal", "BTC", "-0.0498", "0.0002", "0.0", "BTC")]
    (t,), warnings = to_transactions(rows, CODE_MAP)
    assert t.kind == "withdrawal" and not t.swap
    assert t.units == D("-0.05")                  # what leaves Kraken
    assert t.fee_units == D("0.0002")             # the only thing lost: the rest reaches the wallet
    assert warnings == []


def test_staking_rewards_are_income_and_internal_moves_are_ignored():
    rows = [
        row("L1", "S1", "earn", "SOL", "0.004", "0", "1.004", subtype="reward"),
        row("L2", "S2", "earn", "SOL", "-1", "0", "0.004", subtype="allocation"),   # spot -> earn wallet
        row("L3", "S3", "transfer", "SOL", "1", "0", "1.004"),
    ]
    txs, warnings = to_transactions(rows, CODE_MAP)
    assert [(t.kind, t.units) for t in txs] == [("income", D("0.004"))]
    assert warnings == []


def test_an_entry_of_an_unknown_type_is_reported_not_guessed():
    txs, warnings = to_transactions([row("L1", "X1", "margin", "BTC", "0.001", "0", "0.001")], CODE_MAP)
    assert txs == []
    assert len(warnings) == 1 and "not handled" in warnings[0]


# ---------- loading from CSV files ----------

HEADER = '"txid","refid","time","type","subtype","aclass","subclass","asset","wallet","amount","fee","balance","feecurrency"\n'
CSV_ROWS = (
    '"L1","F1","2025-01-14 09:00:00","deposit","","currency","fiat","EUR","spot / main","100","0","100",""\n'
    '"L2","T1","2025-01-15 09:30:00","trade","tradespot","currency","fiat","EUR","spot / main","-100","0","0","EUR"\n'
    '"L3","T1","2025-01-15 09:30:00","trade","tradespot","currency","crypto","BTC","spot / main","0.00125","0","0.00125",""\n'
)


def csv_config(tmp_path):
    (tmp_path / "ledger.csv").write_text(HEADER + CSV_ROWS, encoding="utf-8")
    (tmp_path / "ledger-copy.csv").write_text(HEADER + CSV_ROWS, encoding="utf-8")   # the same export twice
    return {"assets": {"BTC": {"kraken": ["XXBT", "XBT", "BTC"]}, "EUR": {"fiat": True, "kraken": ["ZEUR", "EUR"]}},
            "kraken_csv_dir": str(tmp_path)}


def test_load_from_csv_reads_every_file_once_and_warns_that_balances_may_be_old(tmp_path):
    data = kraken.load_from_csv(csv_config(tmp_path))
    assert data.balances == {"EUR": D("0"), "BTC": D("0.00125")}
    assert [(t.kind, t.asset, t.cost_eur) for t in data.transactions] == [("buy", "BTC", D("100"))]   # no duplicates
    assert data.source == "Kraken Pro CSV, last entry 2025-01-15"
    assert len(data.warnings) == 1 and data.warnings[0].startswith("no API key")


def test_a_complete_csv_needs_no_warning(tmp_path):
    assert kraken.load_from_csv(csv_config(tmp_path), complete=True).warnings == []


def test_an_empty_folder_says_there_is_no_data(tmp_path):
    data = kraken.load_from_csv({"assets": {}, "kraken_csv_dir": str(tmp_path)})
    assert data.balances == {} and data.transactions == []
    assert data.source == "Kraken Pro CSV (empty)" and "no data" in data.warnings[0]


def test_load_uses_the_csv_when_there_are_no_keys(tmp_path, monkeypatch):
    monkeypatch.delenv("KRAKEN_API_KEY", raising=False)
    monkeypatch.delenv("KRAKEN_API_SECRET", raising=False)
    assert kraken.load(csv_config(tmp_path)).source.startswith("Kraken Pro CSV")


# ---------- retries of the private API ----------

class FakeClock:
    """Stands in for the time module inside the adapter: waits do not wait, but the clock moves on."""
    def __init__(self):
        self.now = 1_800_000_000.0
        self.waits = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


class Response:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self.body


class FakeSession:
    def __init__(self, responses):
        self.responses, self.sent = list(responses), []

    def post(self, url, data=None, headers=None, timeout=None):
        self.sent.append(dict(data))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _api(session):
    return KrakenApi("key", base64.b64encode(b"secret").decode(), session=session)


def test_kraken_retries_transient_failures_with_a_new_nonce(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(kraken, "time", clock)
    session = FakeSession([
        requests.ConnectionError("no network"),
        Response({"error": ["EAPI:Rate limit exceeded"]}),
        Response({"error": [], "result": {"XXBT": "0.5"}}),
    ])
    assert _api(session)._private("Balance") == {"XXBT": "0.5"}
    nonces = [s["nonce"] for s in session.sent]
    assert len(nonces) == 3 and len(set(nonces)) == 3  # Kraken rejects a repeated nonce
    assert clock.waits == [10, 20]


def test_kraken_does_not_retry_a_key_error(monkeypatch):
    monkeypatch.setattr(kraken, "time", FakeClock())
    session = FakeSession([Response({"error": ["EAPI:Invalid key"]})])
    with pytest.raises(RuntimeError, match="Invalid key"):
        _api(session)._private("Balance")
    assert len(session.sent) == 1


def test_kraken_gives_up_on_the_third_network_failure(monkeypatch):
    monkeypatch.setattr(kraken, "time", FakeClock())
    session = FakeSession([requests.ConnectionError("no network")] * 3)
    with pytest.raises(requests.ConnectionError):
        _api(session)._private("Balance")
    assert len(session.sent) == 3


def test_the_ledger_is_read_page_by_page(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(kraken, "time", clock)
    page = lambda entries: Response({"error": [], "result": {"count": 3, "ledger": entries}})  # noqa: E731
    entry = lambda asset: {"refid": "R", "time": 1_736_933_400, "type": "trade", "subtype": "", "asset": asset,  # noqa: E731
                           "amount": "1", "fee": "0", "balance": "1"}
    session = FakeSession([page({"L1": entry("XXBT"), "L2": entry("ZEUR")}), page({"L3": entry("SOL")})])
    rows = _api(session).ledger()
    assert sorted(r["txid"] for r in rows) == ["L1", "L2", "L3"]
    assert [s.get("ofs") for s in session.sent] == [0, 2]     # the second page starts where the first ended
    assert all(r["feecurrency"] == r["asset"] for r in rows)   # the API omits it: the fee is in the entry's own asset
    assert clock.waits == [3]                                  # one pause between pages, for Kraken's call limit


def _entry(asset):
    return {"refid": "R", "time": 1_736_933_400, "type": "trade", "subtype": "", "asset": asset,
            "amount": "1", "fee": "0", "balance": "1"}


def test_without_a_count_the_ledger_ends_at_the_first_empty_page(monkeypatch):
    monkeypatch.setattr(kraken, "time", FakeClock())
    page = lambda entries: Response({"error": [], "result": {"count": None, "ledger": entries}})  # noqa: E731
    session = FakeSession([page({"L1": _entry("XXBT"), "L2": _entry("ZEUR")}), page({"L3": _entry("SOL")}), page({})])
    assert sorted(r["txid"] for r in _api(session).ledger()) == ["L1", "L2", "L3"]
    assert [s.get("ofs") for s in session.sent] == [0, 2, 3]


def test_a_repeated_page_stops_with_an_error_instead_of_a_half_history(monkeypatch):
    monkeypatch.setattr(kraken, "time", FakeClock())
    same = {"error": [], "result": {"count": 120, "ledger": {"L1": _entry("XXBT"), "L2": _entry("ZEUR")}}}
    session = FakeSession([Response(same), Response(same)])   # the offset is ignored: the first page again
    with pytest.raises(RuntimeError, match="offset is not being honoured"):
        _api(session).ledger()
