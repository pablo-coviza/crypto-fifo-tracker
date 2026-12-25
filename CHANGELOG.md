# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Read-only tracker of crypto holdings: balances from Kraken (API or ledger CSV) and from wallets on EVM networks, Solana and Bitcoin, priced in EUR with CoinGecko.
- Weights against targets, with core and satellite blocks and an optional tolerance band.
- FIFO per asset: cost, unrealized gain, fees and realized result per tax year, following transfers to own wallets and reconciling with the balances read.
- Last known balance kept, and flagged, when a wallet source does not answer.
- Single-file HTML dashboard, in a browser version and a standalone version with no third-party requests.
- Demo mode (`--demo`) on invented data, with the script that generates it.
- CI with the tests and the demo, a daily workflow for private copies and an optional Cloudflare Worker trigger.
