# AISCALPER — continuous paper-trading research agent

AISCALPER continuously discovers US-stock opportunities through two independent paths: daily market gainers/losers and most-active stocks, plus corroborated market-moving news. It is designed to catch strong long momentum and confirmed downside momentum even when a stock has no qualifying headline. The default free mode runs one cycle on a standard GitHub-hosted runner every five minutes. It can also run continuously in Docker on an always-on Linux host, but no VPS is required for cloud mode.

> **Hard safety boundary:** the broker trading URL is fixed in source to `https://paper-api.alpaca.markets`. This repository has no live endpoint setting or live-trading switch. Do not change that boundary without a separate security, regulatory and operational review.

## How the agent analyses events

The momentum and news engines are deterministic and rules-based, not connected generative AI. The news path remains strict: a directional catalyst must be recent, score at least 8/10, be corroborated by at least two recognized independent publishers, and include a linked primary source. Separately, the market-mover path scans ranked gainers and losers (minimum 1.5% daily move, maximum 15%) and top-volume stocks. It can trade a confirmed momentum move without a news article. When Alpaca's SIP screener is unavailable to the account, it falls back to a curated liquid watchlist using free IEX daily bars; that fallback is not a full-market scanner.

Before entry, both paths must pass fresh IEX quotes, bid/ask spread, completed-day average dollar volume, recent volume expansion, intraday VWAP and short-term trend. The strategy also avoids entries more than 2.5% away from session VWAP to reduce late chasing. The asset must be active and tradable. Short entries require Alpaca to confirm the asset is shortable and easy-to-borrow. Entries are DAY limit orders and are not chased after the bounded fill wait.

A deduplicated catalyst journal is stored in the encrypted ledger. It records the symbol, direction, event category, rules-based impact score, headline, publication time, first/last observation times, observation count, publishers and primary-source URLs.

## Risk limits

- Maximum **4 submitted entries per New York trading day**. This is a hard cap, not a target or quota; zero trades is valid.
- Maximum **4 concurrent positions**, long or short where borrow is confirmed.
- Maximum **USD 2,000 position notional**.
- Planned risk sizing is capped at **0.10% of account equity per position** using the configured 3% trailing distance, then further capped by position notional. Four full position risk budgets represent 0.40% nominal planned risk before gaps, slippage, liquidity changes or stop execution effects. Losses are not guaranteed to stay within that estimate.
- Every confirmed fill must receive a verified broker-managed 3% GTC trailing stop. If protection cannot be verified, the system attempts a paper close and halts new entries.
- Untracked positions, orphan orders, unresolved cancels and unverified fills block further entries until reconciled.

An 8/10 event score is **not** a probability of success. Trailing stops do not guarantee an exit price or maximum loss. Alpaca documents that trailing stops do not trigger outside regular market hours, so overnight protection is not guaranteed by this mechanism.

## X trade updates through Buffer

When `BUFFER_API_KEY` is configured, the engine queues a factual X post after a paper entry fill and its native trailing stop are both verified. It also queues verified closed-trade P/L updates and one daily paper-account summary. Posts go to the configured Buffer X channel's automatic queue; actual publication follows that channel's Buffer schedule. Set `BUFFER_ENTRY_POSTS_ENABLED=false` to disable entry announcements. The messages are labelled paper-only and are not trade recommendations.

## Free GitHub Actions runtime

The default [cloud workflow](../.github/workflows/aiscalper-cloud.yml) runs one finite engine cycle every five minutes on standard GitHub-hosted Ubuntu runners. For public repositories these standard runners are free. The repository must remain public to retain this free runner usage.

Each run restores the latest encrypted ledger from GitHub Actions cache, executes `python -m aiscalper.engine`, then saves the updated encrypted ledger. It uses a concurrency group so this strategy does not run two simultaneous cycles against the same account.

This is not a permanent process or a guaranteed scheduler. GitHub may delay/drop scheduled jobs during high load; the supported minimum interval is five minutes. Public scheduled workflows can be disabled after 60 days without repository activity. Keep an eye on Actions run history and the Alpaca paper dashboard.

Required repository Actions secrets and setup instructions: [GITHUB_ACTIONS_RUNTIME.md](../docs/GITHUB_ACTIONS_RUNTIME.md).

## Continuous Docker runtime (optional)

For an always-on Linux host, Docker can run `python -m aiscalper.daemon` continuously with local health/readiness endpoints. This mode is optional and requires your own Linux computer or VPS. See [deploy/vps/README.md](../deploy/vps/README.md) for the alternative setup.

The daemon polls Alpaca news every 120 seconds by default. It uses a singleton file lock, child-process timeout, bounded retry backoff and Docker restart policy. Health/readiness and diagnostics are available on localhost: `/health`, `/ready`, `/status`, and `/research`.

## Research discipline and limitations

The news classifier and trade filters are explicit rules, not generative AI. Strategy changes should be evaluated with time-ordered walk-forward tests, realistic spread/fee/slippage assumptions and an untouched out-of-sample period. Paper trading is not proof of live profitability.

This software is experimental paper-trading research, not investment advice or a profit guarantee. Paper fills, stop behavior and simulated returns can differ materially from live execution.
