# Agent instructions

These instructions are for AI coding agents (Claude Code and others) working in this repository.

## What this project is

`crypto-fifo-tracker` is a read-only tracker of crypto holdings: balances from Kraken and from the user's own wallets, weights against targets, FIFO cost and realized result per tax year, and a single-file HTML dashboard. People clone it and run it with their own config, on their machine or in a private copy on GitHub Actions.

- Owner and only maintainer: Pablo Coviza (GitHub `pablo-coviza`).
- It is a tool for other people to use. Every change has to work for someone who is not the maintainer: other assets, other wallets, another tax time zone.

## Working rules

1. **Read-only, always.** No code path may place an order, withdraw, sign a transaction or change anything in an account. The Kraken adapter only calls query endpoints (`Balance`, `Ledgers`).
2. **No personal data in the repository.** No real wallet address, ledger, balance, transaction id or output file, from anyone. Tests and the demo use invented figures. `config.json`, `data/` and `output/` stay in `.gitignore`. If someone pastes real data, rewrite it with invented values and say so.
3. **The demo is invented and says so.** Prices and ledger in `demo/` are made up. Never present them as market data.
4. **Honest README.** It describes what works today. Update it in the same change that adds or removes a capability. Never suggest users, adoption or stars that do not exist.
5. **Verify claims about external services.** Check every statement about Kraken, CoinGecko, an RPC or a GitHub Action in its current documentation or by running it. If you cannot, say "unverified". Current documentation wins over anything written here.
6. **Never commit or push.** Pablo makes every commit with his own identity. Prepare the change and suggest a commit message.
7. **Language.** Repository content in English. Chat with Pablo in Spanish (Spain): direct, answer first. No em dash in any text (use commas, colons or parentheses).
8. **File names** in English and ASCII.

## Architecture

Ports and adapters. Keep the direction of the dependencies:

- `tracker/domain/` imports nothing from the rest. No network, no files, no clock: time and data come in as arguments.
- `tracker/app/` holds the use case (`build_report.build`) and the ports (`ports.Sources`). It imports the domain and never an adapter.
- `tracker/adapters/` implement the ports. `live.py` wires the real sources, `demo.py` the invented data. A new source is a new adapter plus a field in `Sources`, with tests that use doubles.
- `tracker/main.py` is the only place that chooses the sources.

Money and units are `Decimal` until the report is turned into JSON. Never compute with floats.

## Conventions

- Tests run offline and need no keys. A test that needs the network is a bug.
- User-facing warnings are full sentences in English and write units without trailing zeros.
- Report keys and config keys are part of the contract with users: renaming one is a breaking change and goes in the changelog.
- Workflows: every third-party action pinned by full commit SHA with a version comment (`uses: owner/action@<sha> # vX.Y.Z`); `permissions: contents: read` unless a job needs more, with the reason written next to it; no `pull_request_target`.
- After changing the demo scenario, run `python scripts/make_demo_data.py` and include `demo/` in the change. A test compares the files with what the script writes.

## Checks

```bash
python -m pytest -q tests
python -m tracker.main --demo
grep -rn "$(printf '\xe2\x80\x94')" . --exclude-dir=.git --exclude-dir=.venv
git status --short
```

The tests must pass, the demo must run with no network, the `grep` must print nothing (no em dash) and `git status` must not list `config.json`, `data/` or `output/`.

## Verified facts (2026-12-24)

- Kraken: `Balance` needs the API key permission "Query Funds" and `Ledgers` needs "Query ledger entries" (Kraken API reference).
- Kraken `Ledgers` returns 50 entries per call, most recent first.
- Action versions pinned in `.github/workflows/` were the latest tags on this date: checkout v7.0.1, setup-python v7.1.0, upload-pages-artifact v5.0.1, deploy-pages v5.0.1. Both workflows pass actionlint 1.7.12.
- The tests pass on Python 3.12 and 3.13.
- `ci.yml` runs green on GitHub, demo deploy to GitHub Pages included (checked 2026-12-25).
- Kraken ledger CSV export: profile icon > Documents > Create Export > Ledgers, format CSV (Kraken Support, checked 2026-12-25).

## Known follow-ups

- Kraken marks the `ofs` parameter of `Ledgers` as deprecated in favour of cursor paging (`with_cursor` and `cursor`). The adapter still pages by offset, which works today, and stops with an error if the offset is ever ignored. Moving to the cursor needs a run against a real account before it is merged.

## Unverified

- `daily.yml` has not run on GitHub yet: it was only linted.
