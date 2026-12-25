"""Builds the HTML dashboard from the report. One file, data embedded, no server.

- dashboard.html: with web fonts and the free TradingView widgets (to open in a browser).
- dashboard-standalone.html: the same page with no third-party requests at all (links instead of widgets,
  system fonts). Safe to host anywhere or to open offline.
"""
from __future__ import annotations

import csv
import json
import os

DEFAULT_CHARTS = {"BTC": "KRAKEN:BTCEUR", "ETH": "KRAKEN:ETHEUR", "SOL": "KRAKEN:SOLEUR", "ETH/BTC": "KRAKEN:ETHXBT"}
FONTS = ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600'
         '&family=IBM+Plex+Mono:wght@400;500&display=swap">')


def _tradingview_widget(symbol: str) -> str:
    cfg = json.dumps({"symbol": symbol, "width": "100%", "height": 220, "locale": "en", "dateRange": "12M",
                      "colorTheme": "light", "isTransparent": True, "autosize": False, "largeChartUrl": ""})
    return (f'<div class="tv"><div class="tradingview-widget-container"><div class="tradingview-widget-container__widget"></div>'
            f'<script type="text/javascript" src="https://s3.tradingview.com/external-embedding/embed-widget-mini-symbol-overview.js" async>{cfg}</script></div></div>')


def _tradingview_link(name: str, symbol: str) -> str:
    url = "https://www.tradingview.com/chart/?symbol=" + symbol.replace(":", "%3A")
    return f'<a class="tvlink" href="{url}" target="_blank" rel="noopener">{name} <span>open in TradingView ↗</span></a>'


def _json_for_script(data) -> str:
    """JSON ready to sit inside <script>: a warning with the text of a network error may carry "</script>"
    and would close the tag too early."""
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def generate_dashboard(report: dict, out_dir: str, charts: dict[str, str] | None = None) -> None:
    """`charts` maps a label to a TradingView symbol ({"BTC": "KRAKEN:BTCEUR"}); None uses the defaults."""
    charts = charts or DEFAULT_CHARTS
    history = []
    history_path = os.path.join(out_dir, "history.csv")
    if os.path.exists(history_path):
        with open(history_path, newline="", encoding="utf-8") as f:
            history = list(csv.DictReader(f))
    here = os.path.dirname(__file__)
    with open(os.path.join(here, "dashboard_template.html"), encoding="utf-8") as f:
        template = f.read()
    base = (template
            .replace("/*__REPORT__*/null", _json_for_script(report))
            .replace("/*__HISTORY__*/null", _json_for_script(history)))
    widgets = "".join(_tradingview_widget(s) for s in charts.values())
    links = "".join(_tradingview_link(n, s) for n, s in charts.items())
    with open(os.path.join(out_dir, "dashboard.html"), "w", encoding="utf-8") as f:
        f.write(base.replace("<!--__FONTS__-->", FONTS).replace("<!--__TRADINGVIEW__-->", widgets))
    with open(os.path.join(out_dir, "dashboard-standalone.html"), "w", encoding="utf-8") as f:
        f.write(base.replace("<!--__FONTS__-->", "").replace("<!--__TRADINGVIEW__-->", '<div class="tvlinks">' + links + "</div>"))
