# AISCALPER — Market Momentum & News Paper Trading

A GitHub-hosted market-news research agent with rules-based analysis and Alpaca paper-trading execution.

<p align="center">
<a href="https://github.com/artclass11/AISCALPER/archive/refs/heads/main.zip"><img alt="Download Source ZIP" src="https://img.shields.io/badge/Download-Source%20ZIP-1F6FEB?style=for-the-badge"></a>
<a href="https://github.com/artclass11/AISCALPER/blob/main/docs/GITHUB_ACTIONS_RUNTIME.md"><img alt="Open GitHub Runtime Guide" src="https://img.shields.io/badge/Open-GitHub%20Runtime%20Guide-0F766E?style=for-the-badge"></a>
<a href="https://github.com/artclass11/AISCALPER/tree/main/trading"><img alt="Open Strategy & Risk" src="https://img.shields.io/badge/Open-Strategy%20%26%20Risk-4B5563?style=for-the-badge"></a>
<a href="https://www.instagram.com/amormagics/"><img alt="Contact Instagram" src="https://img.shields.io/badge/Contact-Instagram-C13584?style=for-the-badge"></a>
</p>

**Status:** Paper trading only. GitHub Actions starts bounded scheduled cycles; this is not a permanently running 24/7 server and no live-trading mode exists.

The source ZIP contains project files, not a prebuilt installer. Trading is simulated through the configured paper-trading broker endpoint.

**Interested in acquiring, licensing or partnering on this project?** [Contact @amormagics on Instagram](https://www.instagram.com/amormagics/).

## Project documentation

<details>
<summary>Open full setup instructions, technical documentation and project details</summary>

# AISCALPER

**Free GitHub-hosted news-research and paper-trading agent for US stocks and ETFs.**

AISCALPER discovers opportunities through two independent paths: Alpaca's ranked market gainers/losers and most-active stocks, plus deduplicated, corroborated news catalysts. Every candidate must pass live quote, liquidity, VWAP, trend, volume and account-risk checks before a paper entry.

## Free GitHub runtime

No VPS purchase is required. The public repository uses standard GitHub-hosted Ubuntu Actions runners, which GitHub currently provides free for public repositories. The [cloud workflow](.github/workflows/aiscalper-cloud.yml) runs one bounded research/trading cycle every five minutes and can also be started manually.

This is **not a permanently running server**: every cycle starts on a fresh runner, restores the encrypted trading ledger from Actions cache, runs one cycle, saves the new encrypted state, and exits. GitHub schedules can be delayed or dropped during high load. Keep the repo public and monitor scheduled workflow activity.

Setup instructions: [Free GitHub Actions runtime](docs/GITHUB_ACTIONS_RUNTIME.md).

## Operating limits

- **Paper trading only.** The broker endpoint is hard-coded to Alpaca Paper Trading; no live endpoint or live switch exists.
- Maximum **4 submitted entries per New York trading day** and **4 concurrent positions**. There is no minimum trade quota.
- Maximum USD 2,000 position notional and planned risk capped at 0.10% of account equity per position using the configured 3% trailing distance.
- News entries require two independent recognized publishers, a linked primary source and a rules-based impact score of at least 8/10. Market-mover entries do not require news but must pass independent price/volume confirmation.
- Entries are gated by Alpaca's regular-session market clock. Every confirmed fill must have a verified broker-managed trailing stop.

## Research and diagnostics

The classifiers are deterministic and rules-based, not a connected generative-AI model. Each open-market cycle scans ranked gainers/losers and most-actives through Alpaca's SIP screener when entitled; otherwise it falls back to a curated liquid-symbol watchlist using free IEX daily bars. The fallback is not whole-market coverage. Each cycle also scans the configured Alpaca news feed and records new candidates in the encrypted ledger. In cloud mode, inspect each job's logs in GitHub Actions and use the Alpaca Paper Trading dashboard to verify orders, fills and positions.

The Docker daemon and localhost health endpoints remain available for anyone who later chooses a VPS, but they are not needed for the free GitHub Actions mode.

Strategy details, entry gates and risk limits: [trading/README.md](trading/README.md).

This is experimental paper trading, not investment advice or a profit guarantee. Alpaca trailing stops do not trigger outside regular market hours, so overnight protection cannot be assumed.


</details>
