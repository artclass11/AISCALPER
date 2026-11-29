# AISCALPER

**Paper-first, news-driven Alpaca trading system.**

AISCALPER is designed to test disciplined US-equity strategies using high-impact news, technical confirmation, strict position limits, and Alpaca-native trailing stops. Its broker endpoint is hard-coded to Alpaca Paper Trading; this repository does not route orders to a live account.

## Current implementation

- Maximum 4 new entries per New York trading day and 4 concurrent positions.
- Long and short US stocks/ETFs, with shortability checks.
- High-impact news only: minimum rules-based score 8/10, two independent news publishers and a linked official source.
- Fresh IEX price, spread, liquidity, VWAP, trend and volume confirmations.
- USD 2,000 position cap and 3% native GTC trailing stop.
- Encrypted runtime ledger, duplicate prevention, exit reconciliation, and optional Buffer-queued X reports after fully closed trades.
- GitHub Actions scheduled cloud runner; laptop not required.

## Start here

Read [trading/README.md](trading/README.md) for strategy rules, GitHub Actions setup, required repository secrets, encrypted state key creation, Buffer integration, tests, and operating limitations.

Workflow: [.github/workflows/aiscalper-paper.yml](.github/workflows/aiscalper-paper.yml)

**No trades will execute until the required Alpaca paper credentials and encrypted-state key are configured in GitHub Actions Secrets.** Optional X reporting requires one Buffer API key; AISCALPER publishes through your connected Buffer X channel. Do not add credentials to repository files.

Paper trading is simulated and is not investment advice. See the trading guide for fill, trailing-stop and P/L limitations.
