# AISCALPER — Alpaca Paper Trading Engine

AISCALPER is a conservative, news-driven **paper-only** equity trading bot. It runs from GitHub Actions on GitHub-hosted runners, so a personal laptop does not need to be on.

> **Hard safety boundary:** the broker URL is fixed in source to https://paper-api.alpaca.markets. There is no live endpoint setting or live-trading switch. Do not fork this project and replace the URL with a live endpoint without a separate security review.

## Strategy

- US listed stocks and ETFs; long and short.
- Maximum **4 new entry orders per New York trading day**, counting submitted entries even when later cancelled or unfilled.
- Maximum **4 concurrent positions**.
- Maximum notional of **USD 2,000 per trade**.
- Risk sizing is capped at 0.10% of account equity using the configured 3% trailing distance, then further capped at USD 2,000.
- Only news published in the last 24 hours is considered.
- Rule-based impact score must be at least 8/10. The event must be directional, corroborated by at least two recognized news publishers, and include a linked official/primary source.
- No rumours, social-media claims, routine analyst notes, stale headlines, or mixed/ambiguous catalysts.
- Price confirmation requires fresh IEX quotes, average daily dollar volume of at least USD 25 million, spread no wider than 0.20%, recent volume expansion, and price/trend confirmation relative to intraday VWAP.
- Short entries require Alpaca to confirm the asset is both shortable and easy-to-borrow.
- Entries are DAY limit orders. The bot does not chase unfilled orders.
- Every confirmed fill receives a native Alpaca 3% GTC trailing stop. Long positions use a sell stop; shorts use a buy-to-cover stop. If protection cannot be verified, the bot attempts an immediate paper close and halts new entries.
- It will skip a day rather than force a trade when no candidate passes.

The impact score is a transparent rules-based filter, not an AI prediction or a probability of success. All P/L posted is gross realized P/L from confirmed fills, before commissions, fees, borrow costs, taxes or slippage beyond the actual fill prices.

## GitHub cloud execution

The workflow at .github/workflows/aiscalper-paper.yml:

- Runs unit tests and Python compilation on pushes and pull requests.
- Runs the paper trading cycle on a GitHub-hosted runner every 15 minutes during a broad UTC weekday window that covers US regular market hours in both standard time and daylight time.
- Checks Alpaca's market clock before any entry. It does not queue entries when the market is closed, on weekends, or on US market holidays.
- Supports a manual workflow_dispatch.
- Serializes runs to prevent overlapping trading cycles.
- Persists its runtime ledger as an encrypted file in this repository.

GitHub scheduled jobs are best-effort and can start late. This is a periodic 15-minute strategy runner, not a millisecond market-data execution service. Alpaca trailing stops are native broker orders, but Alpaca documents that trailing stops do not trigger outside regular market hours.

## Required GitHub Actions secrets

Open **Repository → Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret | Purpose |
| --- | --- |
| APCA_API_KEY_ID | Alpaca **paper** API key |
| APCA_API_SECRET_KEY | Alpaca **paper** API secret |
| AISCALPER_STATE_KEY | Fernet encryption key for persistent state |
| BUFFER_API_KEY | Buffer account API key for posting to your connected X channel (optional) |

Generate an encryption key locally with:

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Store the output as AISCALPER_STATE_KEY. Keep a secure backup of this key; without it the encrypted state cannot be recovered and the bot deliberately refuses to trade. Never place keys in source files, commits, issues, or chat messages.

Use credentials created for Alpaca's **paper** account. This workflow does not use or require live-trading credentials.

## Buffer X trade reports

When a trade is fully closed and Alpaca confirms the exit fill, AISCALPER creates one text post through Buffer for the connected X channel **amorder11**. Buffer adds it to the channel's next available queue slot and publishes automatically. It is not sent directly to the X API.

The post includes ticker, direction, verified entry and exit, gross realized P/L, catalyst headline, impact score, and VWAP/trend/volume confirmation. It is explicitly labelled as paper trading. Open positions are not announced with a fabricated realized P/L; reporting waits until the close.

To enable publishing:

1. In Buffer, open **Settings → API** and create an API key.
2. Add it to this GitHub repository as the Actions secret `BUFFER_API_KEY`.
3. Keep the connected X channel `amorder11` active and its posting queue unpaused.

The Buffer API key is account-level and can access the organizations and channels available to that Buffer account. Keep it private and store it only in GitHub Actions Secrets. Do not add X developer API credentials; this integration does not use them.

If the Buffer key is absent, reports remain waiting in the encrypted ledger. A confirmed Buffer response stores the Buffer post ID and scheduled time. An ambiguous timeout is marked for reconciliation rather than blindly retried, to avoid duplicate posts. A queued post is not considered published until Buffer marks it sent.

## Local validation

From the repository root:

    python -m pip install -r trading/requirements.txt
    PYTHONPATH=trading python -m unittest discover -s trading/tests -v
    python -m compileall -q trading/aiscalper trading/tests

To run a local paper cycle, set the same environment variables used by GitHub Actions, then run:

    PYTHONPATH=trading python -m aiscalper.engine

Do not commit a local .env file or API credentials.

## Runtime state and audit

trading/state/trades.enc is encrypted with Fernet and committed by the workflow after each run. It stores open trade references, verified fills, processed news event IDs, P/L and Buffer-post reconciliation status. The key stays in GitHub Actions Secrets, not in this public repository.

Logs and state distinguish:
- submitted entry orders from filled positions;
- active trailing stops from rejected/missing protection;
- realized P/L from unverified or manually closed positions;
- Buffer posts accepted into the queue from posts that need reconciliation.

A manual close or unexpected order state is not silently treated as a successful bot exit. Reconcile it before relying on its P/L report.

## Disclaimer

This is experimental software for simulated paper trading, not investment advice. Paper fills can differ from live fills. A trailing stop does not guarantee its trigger price. Verify every order and position in the Alpaca paper dashboard.
