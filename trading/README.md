# AISCALPER — Alpaca Paper Trading Engine

AISCALPER is a conservative, news-driven **paper-only** equity trading bot. Its continuous runtime is a Dockerized VPS daemon; GitHub Actions is used for CI and controlled diagnostics.

> **Hard safety boundary:** the broker URL is fixed in source to https://paper-api.alpaca.markets. There is no live endpoint setting or live-trading switch. Do not fork this project and replace the URL with a live endpoint without a separate security review.

## Strategy and risk limits

- US-listed stocks and ETFs; long and short.
- Maximum **4 submitted entry orders per New York trading day**. Zero trades is valid; no minimum quota is enforced. Zero trades is the correct outcome when no event qualifies.
- Maximum **4 concurrent positions**.
- Maximum notional of **USD 2,000 per trade**.
- Risk sizing is capped at **0.10% of account equity per position** using the configured 3% trailing distance, then further capped at USD 2,000. Six fully utilized position risk budgets represent 0.60% nominal planned risk before gaps, slippage, liquidity changes or stop execution effects; losses are not guaranteed to stay within that estimate.
- Only news published in the last 24 hours is considered.
- Rules-based impact score must be at least 8/10. The event must be directional, corroborated by at least two recognized news publishers, and include a linked official/primary source.
- No rumours, social-media claims, routine analyst notes, stale headlines, or mixed/ambiguous catalysts.
- Price confirmation requires fresh IEX quotes, average daily dollar volume of at least USD 25 million, spread no wider than 0.20%, recent volume expansion, and price/trend confirmation relative to intraday VWAP.
- Short entries require Alpaca to confirm the asset is both shortable and easy-to-borrow.
- Entries are DAY limit orders. The bot does not chase unfilled orders.
- Every confirmed fill receives a native Alpaca 3% GTC trailing stop. The broker-managed trailing order follows the position's high-water mark without requiring the GitHub runner to be online. Long positions use a sell stop; shorts use a buy-to-cover stop. If protection cannot be verified, the bot attempts an immediate paper close and halts new entries.
- It will skip a day rather than force a trade when no candidate passes.

The impact score is a transparent rules-based event-quality score, **not an AI-calibrated probability of profit or a win-rate estimate**. A 3% native trailing stop is a fixed-distance trailing mechanism, not a promise to maximize profit or guarantee an exit price. Alpaca documents that trailing stops do not trigger outside regular market hours.

## Strategy research and improvement

AISCALPER records the catalyst category, direction, impact score, source set, VWAP/trend/volume confirmation, verified fills, exit fills and realized P/L in its encrypted ledger. Daily X reports expose the account and strategy outcomes so performance can be evaluated against actual paper fills.

The current entry logic is deliberately rules-based. It does **not** claim to have discovered a profitable AI model, estimate calibrated trade-success probabilities, or automatically promote a new model from a small sample. Strategy variants should be compared with time-ordered, walk-forward tests, realistic spread/fees/slippage assumptions and an untouched out-of-sample period before any live-market use is considered. Paper-only operation remains the default.

## GitHub cloud execution

The workflow at .github/workflows/aiscalper-paper.yml:

- Runs unit tests and Python compilation on pushes and pull requests.
- The VPS daemon scans news every two minutes, 24/7. It submits orders only when Alpaca's market clock confirms the US market is open.
- Checks Alpaca's market clock before any entry. It does not queue entries when the market is closed, on weekends, or on US market holidays.
- GitHub Actions does not run a competing scheduled trading cycle.
- Serializes runs to prevent overlapping trading cycles.
- Reconciles existing positions and verifies protective stops before allowing new entries.
- Persists its runtime ledger as an encrypted file in this repository.

The daemon is a polling system, not a millisecond market-data execution service. Alpaca trailing stops are native broker orders, but they do not trigger outside regular market hours.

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

## Buffer X trade reports and daily strategy journal

AISCALPER publishes through Buffer to the connected X channel **amorder11**; it does not call X directly.

When Alpaca confirms a fully closed trade, one queued post includes:
- symbol and long/short direction;
- verified average entry and exit fill prices;
- gross realized P/L before fees and return percentage;
- catalyst headline, impact score, source-based logic and VWAP/trend/volume confirmation;
- the account equity, cash and buying power snapshot captured when the exit is reconciled.

After 16:05 New York time, the bot records and queues at most one daily journal entry per trading date. It includes current account equity, cash and buying power; verified same-day gross realized P/L and win/loss count; open position count and summed unrealized P/L; plus the fixed strategy rules. A daily report is stored in the encrypted ledger before publishing, preventing duplicate queue submissions across scheduled cycles.

Buffer adds posts to the channel's next available queue slot and publishes automatically. A Buffer queue acknowledgment is not proof that X has published the post. A confirmed Buffer response stores the post ID and scheduled time. An ambiguous timeout is marked for reconciliation rather than blindly retried, to avoid duplicate posts. Verify final delivery in Buffer/X.

To enable publishing:

1. In Buffer, open **Settings → API** and create an API key.
2. Add it to this GitHub repository as the Actions secret BUFFER_API_KEY.
3. Keep the connected X channel **amorder11** active and its posting queue unpaused.

The Buffer API key is account-level and can access the organizations and channels available to that Buffer account. Keep it private and store it only in GitHub Actions Secrets. Do not add X developer API credentials; this integration does not use them.

## Local validation

From the repository root:

    python -m pip install -r trading/requirements.txt
    PYTHONPATH=trading python -m unittest discover -s trading/tests -v
    python -m compileall -q trading/aiscalper trading/tests

To run a local paper cycle, set the same environment variables used by GitHub Actions, then run:

    PYTHONPATH=trading python -m aiscalper.engine

Do not commit a local .env file or API credentials.

## Runtime state and audit

trading/state/trades.enc is encrypted with Fernet and committed by the workflow after each run. It stores open trade references, verified fills, processed news event IDs, realized P/L, daily account snapshots and Buffer-post reconciliation status. The key stays in GitHub Actions Secrets, not in this public repository.

Logs and state distinguish:
- submitted entry orders from filled positions;
- active trailing stops from rejected/missing protection;
- realized P/L from unverified or manually closed positions;
- Buffer posts accepted into the queue from posts that need reconciliation;
- one daily account report per New York calendar date.

A manual close or unexpected order state is not silently treated as a successful bot exit. Reconcile it before relying on its P/L report.

## Disclaimer

This is experimental software for simulated paper trading, not investment advice. Paper fills can differ from live fills. A trailing stop does not guarantee its trigger price or profit. Verify every order, position and Buffer delivery in the relevant provider dashboard.

## 24/7 Docker VPS deployment

The daemon runs continuously and polls every 120 seconds by default. It scans news outside market hours but never submits entries unless Alpaca reports the US market open. A failed cycle uses bounded exponential backoff; the container restarts automatically after process or host restarts. A filesystem lock prevents two daemon processes sharing the same data volume from running concurrently.

On an always-on Linux VPS:

    git clone https://github.com/artclass11/AISCALPER.git
    cd AISCALPER
    cp .env.example .env
    # Edit .env locally; use Alpaca PAPER keys only.
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    # Put the generated value in AISCALPER_STATE_KEY in .env.
    docker compose up -d --build
    docker compose ps
    docker compose logs -f aiscalper

Never commit or share `.env`. The persistent Docker volume stores `trades.enc`; back it up securely and keep a separate secure backup of the Fernet key. Create the local `data/` directory before starting. Only copy the previous encrypted ledger to `data/trades.enc` if you possess the exact original valid Fernet key; otherwise start with a new ledger and do not claim the old state was recovered. Missing or invalid credentials/key cause a fail-closed startup.

Useful operations:

    docker compose restart aiscalper
    docker compose logs --tail=200 aiscalper
    docker compose down

Do not use `docker compose down -v` unless you intentionally want to delete the persistent encrypted trading ledger. Do not start a second GitHub-hosted trading cycle while this daemon is active.

The current news/event scoring is deterministic and rules-based. It is not a connected generative-AI model. A separate, validated model integration is required before describing this system as LLM-powered.
