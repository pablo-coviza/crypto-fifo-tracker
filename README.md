# crypto-fifo-tracker

A read-only tracker for your crypto holdings. It reads your balances from Kraken and from your own wallets (EVM networks, Solana, Bitcoin), prices them in EUR, compares the weights with the targets you set, works out cost, unrealized gain, realized result per tax year and fees by FIFO, and writes a dashboard in a single HTML file.

It is a small tool for one person: a command you run (or a scheduled job) and a folder of JSON, CSV and HTML files. No server, no database, no account. Nothing in it can buy, sell or move funds.

![The dashboard, on the invented data of the demo](docs/img/dashboard.png)

**Live demo:** https://pablo-coviza.github.io/crypto-fifo-tracker/ (invented data).

> Not financial or tax advice. The FIFO here is the mechanical calculation. What you declare is between you and your tax adviser.

## Try it in a minute

No keys and no network needed. Python 3.12 or newer.

```bash
git clone https://github.com/pablo-coviza/crypto-fifo-tracker.git
cd crypto-fifo-tracker
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m tracker.main --demo
open demo-output/dashboard.html        # macOS; xdg-open on Linux
```

The demo runs the real code on the invented data in `demo/`: a Kraken ledger with monthly buys, sales in two tax years, staking rewards, transfers to own wallets and a crypto-to-crypto swap. Prices are made up too.

## What it does

- **Reads, never writes.** Kraken through its private API with a key that can only query, wallets through public RPCs and APIs.
- **One total across places.** Kraken plus any number of wallets on Ethereum, Arbitrum, Base, Polygon, Solana and Bitcoin.
- **Weights against targets.** Each asset belongs to a block (core or satellite) with a target weight, and an optional tolerance band flags what has drifted.
- **FIFO that follows your transfers.** Moving coins to your own wallet is not a sale: the lots and their cost stay. Only the network fee is lost, at what it cost to buy.
- **Realized result per tax year**, in the time zone you pay tax in, with the years that need a manual review flagged.
- **Holds up when a source is down.** If an RPC does not answer, the last known balance of that wallet is kept and marked, so the total and the history do not show a drop that never happened.
- **A dashboard with no backend.** One HTML file with the data embedded. The standalone version makes no third-party request at all.

## Use it with your own data

```bash
cp config.example.json config.json     # then edit it: targets, assets, wallet addresses
export KRAKEN_API_KEY=...              # read-only key, see below
export KRAKEN_API_SECRET=...
python -m tracker.main                 # reads config.json, writes output/
open output/dashboard.html
```

`config.json`, `data/` and `output/` are in `.gitignore`: they hold your addresses and your balances.

### What it writes

| File | What it is |
|---|---|
| `report.json` | The full report: positions, weights against targets, FIFO per asset with its lots, realized result per tax year, change against 1, 7 and 30 days, sources that did not answer, warnings |
| `positions.json` | A short summary with one entry per asset |
| `history.csv` | One row per day with the total value and the value of each group |
| `dashboard.html` | The dashboard, with web fonts and the free TradingView widgets |
| `dashboard-standalone.html` | The same page with no third-party requests (system fonts, links instead of widgets) |

### Configuration

| Key | What it means |
|---|---|
| `targets` | For each asset you track: its `block` (`core` or `satellite`) and its target `weight` in percent. FIFO is computed for the assets listed here. |
| `band_pp` | Tolerance in percentage points. A weight further than this from its target is flagged "out of band". `null` turns it off. |
| `assets` | For each symbol: its CoinGecko id (for the price) and the codes Kraken uses for it. Cash has `"fiat": true`. |
| `groups` | Which exposure a symbol counts as: `WBTC` as `BTC`, `JITOSOL` as `SOL`, `USDC` as `STABLE`. A group without a target is shown as "outside targets". |
| `wallets` | Name and address of each wallet, per chain: `evm`, `solana`, `bitcoin`. An empty address is skipped. |
| `evm_networks` | RPC URL, native coin id and native symbol of each EVM network. The keys are CoinGecko platform ids. |
| `evm_tokens`, `solana_tokens` | CoinGecko ids of the tokens to look for in the wallets. |
| `solana_rpc`, `bitcoin_api` | The endpoints used for Solana and Bitcoin. |
| `kraken_csv_dir` | Folder with Kraken ledger CSV files, used when there is no API key. |
| `dust_eur` | Positions worth less than this are listed apart and left out of the weights. |
| `tax_timezone` | IANA time zone that decides which tax year a sale belongs to. Default `Europe/Madrid`. |
| `tradingview_symbols` | Optional. The charts linked at the bottom of the dashboard. |

To add a token, put its CoinGecko id in `evm_tokens` or `solana_tokens` and, if it counts as exposure to an asset with a target, map its symbol in `groups`.

### Kraken API key (read-only)

1. On Kraken (web): Settings > API > Create API key.
2. Permissions: tick only "Query Funds" (under Funds) and "Query ledger entries" (under Data). Nothing about orders, deposits or withdrawals.
3. Put the key and the secret in the environment variables `KRAKEN_API_KEY` and `KRAKEN_API_SECRET`. Never in the config, never in the code.

Without a key, export your ledger from Kraken as CSV (profile icon > Documents > Create Export > Ledgers, not Trades) and put the files in `data/kraken/`. The API is the better source: it returns the whole history and today's balances, while a CSV only covers the range you exported and its balances are those of its last row. The report says so when it runs on a CSV.

## Data sources

- **Kraken**: private API, `Balance` and `Ledgers`, with signed requests. Or ledger CSV files.
- **EVM** (Ethereum, Arbitrum, Base, Polygon): public JSON-RPC, [PublicNode](https://publicnode.com) by default. Token contract addresses come from CoinGecko and are cached in `data/coingecko_contracts.json`.
- **Solana**: public RPC. SOL and SPL tokens, Token-2022 included.
- **Bitcoin**: public Blockstream API.
- **Prices**: CoinGecko, in EUR, no key.

## When a source fails

- **Wallets (EVM, Solana, Bitcoin)**: each read is retried. If it still does not answer, the report keeps the last known balance of that place (the one in the previous `report.json`), at today's price, and marks it: `failed_sources` in the report, a note on the position and a banner at the top of the dashboard. What is not known is whether that balance changed since the last read.
- **Kraken or CoinGecko**: retried and, with no answer, the run fails and nothing is saved. The dashboard keeps the previous data.
- The dashboard shows how old the data is ("5 h ago") and turns it red past 26 hours.

## How FIFO treats transfers

FIFO follows every unit that is yours, on Kraken or in a wallet of your own.

- **Withdrawal from Kraken to your wallet**: the lots and their cost stay. Only the network fee is taken out, from the oldest lots, and added to the fees at what it cost to buy.
- **Deposit into Kraken**: if units of yours are outside Kraken, it is taken as their return and creates no lot. Anything beyond that comes in as a lot of unknown cost.
- **Reconciling with the balances read** (Kraken plus the wallets in `config.json`):
  - More balance than lots: the difference comes in as a lot of unknown cost.
  - Less balance than lots: those units left without a sale on Kraken (network fees, swaps or on-chain payments) or sit in a wallet that is not being read. They leave from the oldest lots and the report warns, unless the difference is worth less than `dust_eur`.
- **Crypto-to-crypto swap on Kraken**: what you hand over leaves the lots and what you receive comes in with unknown cost, because the ledger carries no EUR value for it.

If you move funds to a new wallet, add its address to `wallets`. Until then the tracker cannot see that balance, the total drops and FIFO takes those units for gone. Everything is recomputed on every run, so adding the address puts it all back.

## Run it every day

**On your own machine**, with cron:

```cron
45 7 * * *  cd /path/to/crypto-fifo-tracker && KRAKEN_API_KEY=... KRAKEN_API_SECRET=... .venv/bin/python -m tracker.main
```

**On GitHub Actions**, in a private copy. Your addresses and balances will then live in that private repository; if you would rather keep them off GitHub, use cron.

1. Create an empty **private** repository and push a clone of this one to it. Do not use a fork: a fork of a public repository is public.
2. Copy `config.example.json` to `config.json`, fill it in and commit it with `git add -f config.json` (it is ignored by default, on purpose).
3. Add the repository secrets `KRAKEN_API_KEY` and `KRAKEN_API_SECRET` (Settings > Secrets and variables > Actions).
4. In `.github/workflows/daily.yml`, uncomment the `schedule` lines, or start the workflow by hand from the Actions tab.

The workflow runs the tests, runs the tracker and commits `output/` back to the repository, which is how the next run finds the previous report and the history. It refuses to run in a public repository.

GitHub's schedule can arrive hours late. If you want the report on time, `trigger/` has a small Cloudflare Worker that starts the workflow from outside with a Cron Trigger, and the schedule stays as a backup that does nothing when today's report is already there.

## How it is built

Ports and adapters, in small:

- `tracker/domain/`: the model, FIFO, weights (`allocation`), change against earlier days and what to do when a source is down (`continuity`). No network, no files.
- `tracker/app/`: the use case (`build_report`), the ports it needs from outside (`ports.py`) and the dashboard.
- `tracker/adapters/`: Kraken, CoinGecko, EVM, Solana and Bitcoin, one per source. `live.py` wires the real ones and `demo.py` the invented data.
- `tracker/main.py`: the command line, where the sources are chosen.
- `tests/`: the domain, the adapters with test doubles and the whole use case. They all run offline.

## Limitations

- EUR only: Kraken EUR pairs and CoinGecko prices in EUR.
- One exchange, Kraken.
- FIFO only. The defaults (FIFO, tax year in the `Europe/Madrid` time zone) follow how crypto gains are worked out in Spain. If you pay tax somewhere else, check which method applies to you.
- A crypto-to-crypto swap has no EUR value in Kraken's ledger, so it is not part of the realized result. The report counts the swaps of each year so you can value them by hand.
- Positions inside DeFi protocols (lending, liquidity pools) are not read. Liquid staking tokens are, if you list them.
- "Change" is change in value, not return: a day when you add money, the total goes up by what you added.

## Development

```bash
python -m pytest -q tests
python scripts/make_demo_data.py       # after changing the demo scenario; commit demo/ with it
```

## License

[MIT](LICENSE). Security reports: see [SECURITY.md](SECURITY.md).
