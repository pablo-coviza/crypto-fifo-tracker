from decimal import Decimal as D

from tracker.domain.change import changes

H = [
    {"date": "2026-11-01", "total_eur": "2500"},
    {"date": "2026-11-24", "total_eur": "2000"},
    {"date": "2026-11-30", "total_eur": "2080"},
]
NONE = {"1": None, "7": None, "30": None}


def test_change_against_yesterday_a_week_and_a_month():
    c = changes(H, "2026-12-01", "2100")
    assert c["1"]["date"] == "2026-11-30"
    assert c["1"]["eur"] == D("20")
    assert round(c["1"]["pct"], 2) == D("0.96")
    assert c["7"]["date"] == "2026-11-24"
    assert c["30"]["date"] == "2026-11-01"
    assert round(c["30"]["pct"], 1) == D("-16.0")


def test_if_yesterday_is_missing_the_day_before_is_not_called_yesterday():
    c = changes([{"date": "2026-11-29", "total_eur": "2050"}], "2026-12-01", "2100")
    assert c["1"] is None


def test_the_week_allows_two_days_of_margin_and_no_more():
    nine_days_ago = [{"date": "2026-11-22", "total_eur": "1900"}]
    assert changes(nine_days_ago, "2026-12-01", "2100")["7"]["date"] == "2026-11-22"
    ten_days_ago = [{"date": "2026-11-21", "total_eur": "1950"}]
    assert changes(ten_days_ago, "2026-12-01", "2100")["7"] is None


def test_broken_rows_and_rows_at_zero_do_not_count():
    broken = [{"date": "2026-11-30", "total_eur": ""}, {"date": "not-a-date", "total_eur": "10"},
              {"total_eur": "10"}, {"date": "2026-11-24", "total_eur": "0"}]
    assert changes(broken, "2026-12-01", "2100") == NONE


def test_the_row_of_today_is_not_a_reference():
    c = changes(H + [{"date": "2026-12-01", "total_eur": "9999"}], "2026-12-01", "2100")
    assert c["1"]["date"] == "2026-11-30"


def test_without_history_there_is_no_change():
    assert changes([], "2026-12-01", 2100.5) == NONE
