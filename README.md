# AISCALPER

**Fully automated, paper-only, news-driven Alpaca research trader.**

AISCALPER screens high-impact US-equity news, requires independent publisher corroboration and a linked primary source, waits for price/liquidity confirmation, sizes each paper order under strict risk caps, and protects filled positions with Alpaca-native trailing stops.

## Operating limits

- Up to **4 submitted entries per New York trading day**; zero trades is valid when no event qualifies. It will take zero trades rather than force a weak signal.
- Up to **4 concurrent positions**, long or short where Alpaca confirms borrow availability.
- At most **0.10% of account equity nominal risk per position** at the configured 3% trailing distance, plus a USD 2,000 position-notional cap.
- Minimum rules-based impact score 8/10, two independent recognized news publishers, a linked primary source, and fresh IEX spread/liquidity/VWAP/trend/volume confirmation.
- Alpaca account endpoint is fixed to **Paper Trading**. No live-trading endpoint or switch exists.

## Automation and public research journal

GitHub Actions runs one news-analysis and paper-trading cycle every five minutes as a best-effort scheduled cloud runner. It is not a persistent VPS process; scheduled starts can be delayed or dropped. Alpaca's market clock blocks order entry outside US regular trading hours. Filled positions receive broker-managed 3% GTC trailing stops. The encrypted ledger reconciles orders, fills, exits and realized P/L.

Through the configured Buffer X channel, AISCALPER queues:
- one factual post when a trade is fully closed and its exit fill is verified;
- one daily post after the US regular session with current account equity, cash, buying power, closed-trade win/loss count, gross realized P/L, open positions, unrealized P/L and the strategy logic.

This is a public **paper-trading research journal**, not a profit promise. The 8/10 impact score is not a calibrated probability of winning. Strategy changes must be tested with cost-aware, out-of-sample results before promotion.

## GitHub cloud runner

Configure the required GitHub Actions secrets and set the repository variable AISCALPER_ENABLE_GITHUB_PAPER_CYCLE to true to activate the five-minute scheduled paper cycles. Full setup and limitations: [docs/GITHUB_CLOUD_RUNNER.md](docs/GITHUB_CLOUD_RUNNER.md).

GitHub-hosted jobs are short-lived and best-effort, not an always-on VPS. Schedules can be delayed or skipped. The workflow validates Alpaca paper credentials and the encrypted-state key before running; no live trading endpoint exists.

## Setup

Read [trading/README.md](trading/README.md) for the full strategy, safety controls, GitHub Actions setup, required secrets, Buffer X connection, encrypted state and tests.

Workflow: [.github/workflows/aiscalper-paper.yml](.github/workflows/aiscalper-paper.yml)

Never place API credentials or encryption keys in the repository. Keep Alpaca credentials paper-only. Paper fills, trailing-stop execution and simulated returns can differ materially from live trading.

## Optional 24/7 VPS runtime

The always-on runtime is deployed with Docker Compose. It scans and classifies news around the clock, but only considers orders when Alpaca confirms the US market is open. It uses a persistent encrypted ledger, a singleton lock, health heartbeat, restart policy and bounded retry backoff.

1. Provision an always-on Linux VPS with Docker Engine and the Docker Compose plugin.
2. Clone this repository and enter its directory.
3. Copy `.env.example` to `.env`; add Alpaca PAPER credentials and a locally generated Fernet key. Never commit `.env`.
4. Start with the new managed Docker volume. Do not copy the existing encrypted repository ledger unless you have verified its exact original Fernet key; the daemon refuses to load an unreadable ledger.
5. Start with `docker compose up -d --build`.
6. Inspect with `docker compose logs -f aiscalper` and `docker compose ps`.

The managed Docker volume preserves encrypted state across container restarts. Configure VPS-level backups for that volume and securely back up the Fernet key separately. Do not run the GitHub scheduled paper cycle and the VPS daemon at the same time. Both use the same Alpaca paper account and encrypted ledger. Stop or disable one mode before starting the other.

This release uses deterministic event rules and technical confirmation, not a connected LLM. No AI provider is configured, and no profitability or win-rate claim is made.
