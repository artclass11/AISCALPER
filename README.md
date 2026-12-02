# AISCALPER

**Free GitHub-hosted news-research and paper-trading agent for US stocks and ETFs.**

AISCALPER discovers market-moving news and records deduplicated catalyst analysis. Each scheduled cycle combines independent publisher corroboration and linked primary sources with live quote, liquidity, VWAP, trend and volume checks before considering a paper entry.

## Free GitHub runtime

No VPS purchase is required. The public repository uses standard GitHub-hosted Ubuntu Actions runners, which GitHub currently provides free for public repositories. The [cloud workflow](.github/workflows/aiscalper-cloud.yml) runs one bounded research/trading cycle every five minutes and can also be started manually.

This is **not a permanently running server**: every cycle starts on a fresh runner, restores the encrypted trading ledger from Actions cache, runs one cycle, saves the new encrypted state, and exits. GitHub schedules can be delayed or dropped during high load. Keep the repo public and monitor scheduled workflow activity.

Setup instructions: [Free GitHub Actions runtime](docs/GITHUB_ACTIONS_RUNTIME.md).

## Operating limits

- **Paper trading only.** The broker endpoint is hard-coded to Alpaca Paper Trading; no live endpoint or live switch exists.
- Maximum **4 submitted entries per New York trading day** and **4 concurrent positions**. There is no minimum trade quota.
- Maximum USD 2,000 position notional and planned risk capped at 0.10% of account equity per position using the configured 3% trailing distance.
- A qualifying news event needs two independent recognized publishers, a linked primary source and a rules-based impact score of at least 8/10.
- Entries are gated by Alpaca's regular-session market clock. Every confirmed fill must have a verified broker-managed trailing stop.

## Research and diagnostics

The classifier is deterministic and rules-based, not a connected generative-AI model. Each cycle scans the configured Alpaca news feed and records new candidates in the encrypted ledger. In cloud mode, inspect each job's logs in GitHub Actions and use the Alpaca Paper Trading dashboard to verify orders, fills and positions.

The Docker daemon and localhost health endpoints remain available for anyone who later chooses a VPS, but they are not needed for the free GitHub Actions mode.

Strategy details, entry gates and risk limits: [trading/README.md](trading/README.md).

This is experimental paper trading, not investment advice or a profit guarantee. Alpaca trailing stops do not trigger outside regular market hours, so overnight protection cannot be assumed.
