# AISCALPER

**Fully automated, paper-only, news-driven Alpaca research trader.**

AISCALPER screens high-impact US-equity news, requires independent publisher corroboration and a linked primary source, waits for price/liquidity confirmation, sizes each paper order under strict risk caps, and protects filled positions with Alpaca-native trailing stops.

## Operating limits

- Up to **10 submitted entries per New York trading day**; **4 is a target, never a quota**. It will take zero trades rather than force a weak signal.
- Up to **6 concurrent positions**, long or short where Alpaca confirms borrow availability.
- At most **0.10% of account equity nominal risk per position** at the configured 3% trailing distance, plus a USD 2,000 position-notional cap.
- Minimum rules-based impact score 8/10, two independent recognized news publishers, a linked primary source, and fresh IEX spread/liquidity/VWAP/trend/volume confirmation.
- Alpaca account endpoint is fixed to **Paper Trading**. No live-trading endpoint or switch exists.

## Automation and public research journal

GitHub Actions runs tests and checks every change, then scans the market on a 15-minute schedule during the US trading-day window. Filled positions receive broker-managed 3% GTC trailing stops. The encrypted ledger reconciles orders, fills, exits and realized P/L.

Through the configured Buffer X channel, AISCALPER queues:
- one factual post when a trade is fully closed and its exit fill is verified;
- one daily post after the US regular session with current account equity, cash, buying power, closed-trade win/loss count, gross realized P/L, open positions, unrealized P/L and the strategy logic.

This is a public **paper-trading research journal**, not a profit promise. The 8/10 impact score is not a calibrated probability of winning. Strategy changes must be tested with cost-aware, out-of-sample results before promotion.

## Setup

Read [trading/README.md](trading/README.md) for the full strategy, safety controls, GitHub Actions setup, required secrets, Buffer X connection, encrypted state and tests.

Workflow: [.github/workflows/aiscalper-paper.yml](.github/workflows/aiscalper-paper.yml)

Never place API credentials or encryption keys in the repository. Keep Alpaca credentials paper-only. Paper fills, trailing-stop execution and simulated returns can differ materially from live trading.
