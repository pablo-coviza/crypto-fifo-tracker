"""Command line.

    python -m tracker.main --config config.json --out output    # your own data
    python -m tracker.main --demo                               # invented data, no keys, no network
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from .adapters import demo, live
from .app import build_report
from .app.dashboard import generate_dashboard

DEMO_OUT = "demo-output"


def run_demo(out_dir: str) -> dict:
    """The demo always produces the same report: fixed date, fixed prices, a fresh output folder."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(demo.DEMO_DIR / "history.csv", out / "history.csv")
    config = demo.demo_config()
    report = build_report.build(config, demo.demo_sources(), history=build_report.read_history(out_dir),
                                now=demo.demo_now())
    report["demo"] = True
    build_report.save(report, out_dir)
    generate_dashboard(report, out_dir, config.get("tradingview_symbols"))
    return report


def run(config_path: str, out_dir: str, dashboard: bool = True) -> dict:
    with open(config_path, encoding="utf-8") as f:
        config = json.load(f)
    # what the previous run left behind: the report (in case a source fails today) and the history (for the change)
    report = build_report.build(config, live.live_sources(), previous=build_report.read_report(out_dir),
                                history=build_report.read_history(out_dir))
    build_report.save(report, out_dir)
    if dashboard:
        generate_dashboard(report, out_dir, config.get("tradingview_symbols"))
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Read-only tracker of crypto holdings with FIFO cost basis")
    p.add_argument("--config", default="config.json", help="your configuration (default: config.json)")
    p.add_argument("--out", default=None, help="output folder (default: output, or demo-output with --demo)")
    p.add_argument("--no-dashboard", action="store_true", help="write the JSON and CSV files only")
    p.add_argument("--demo", action="store_true", help="run on the invented data in demo/: no keys, no network")
    args = p.parse_args(argv)

    if args.demo:
        out_dir = args.out or DEMO_OUT
        report = run_demo(out_dir)
    else:
        out_dir = args.out or "output"
        if not Path(args.config).exists():
            print(f"{args.config} not found. Copy config.example.json to config.json and fill it in, "
                  f"or try the demo: python -m tracker.main --demo", file=sys.stderr)
            return 2
        report = run(args.config, out_dir, dashboard=not args.no_dashboard)

    print(f"Total: {report['total_eur']:,.2f} EUR  (core {report['core_pct']:.1f}% · satellite {report['satellite_pct']:.1f}% · outside {report['outside_pct']:.1f}%)")
    for g, row in report["groups"].items():
        target = f"target {row['target']:.0f}%" if row["target"] is not None else "no target"
        print(f"  {g:6} {row['value_eur']:>10,.2f} EUR  {row['weight']:5.1f}%  {target}")
    for c in report["failed_sources"]:
        which = c["where"] + (f" ({c['symbol']})" if c["symbol"] else "")
        print(f"No answer: {which}; " + (f"keeping the balance of {c['since']}" if c["positions"] else "there was no known balance"))
    if report["warnings"]:
        print("Warnings:")
        for w in report["warnings"]:
            print("  -", w)
    opened = "" if args.no_dashboard and not args.demo else f" (open {out_dir}/dashboard.html)"
    print(f"Written to {out_dir}/{opened}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
