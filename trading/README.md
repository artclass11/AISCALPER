# AISCALPER — continuous paper-trading research agent

AISCALPER continuously discovers market-moving news and records catalyst analysis for US-listed stocks and ETFs. It runs in Docker on an always-on Linux host, monitors outside market hours, and only considers new entries when Alpaca confirms the US regular equity session is open.

> **Hard safety boundary:** the broker trading URL is fixed in source to `https://paper-api.alpaca.markets`. This repository has no live endpoint setting or live-trading switch. Do not change that boundary without a separate security, regulatory and operational review.

## How the agent analyses events

The current engine is deterministic and rules-based, not a connected LLM. A qualifying event must be directional, published within the last 24 hours, score at least 8/10 under the event rules, be corroborated by at least two recognized independent news publishers, and include a linked primary source. Rumours, ambiguous headlines, mixed catalysts and unsupported event types are rejected.

Before entry, the agent checks fresh IEX quotes, bid/ask spread, average daily dollar volume, volume expansion, intraday VWAP and short-term trend. The asset must be active and tradable. Short entries require Alpaca to confirm the asset is shortable and easy-to-borrow. Entries are DAY limit orders and are not chased after the bounded fill wait.

A deduplicated catalyst journal is stored in the encrypted ledger. It records the symbol, direction, event category, rules-based impact score, headline, publication time, first/last observation times, observation count, publishers and primary-source URLs. The local `/research` endpoint exposes the most recent 25 discovered candidates.

## Risk limits

- Maximum **4 submitted entries per New York trading day**. This is a hard cap, not a target or quota; zero trades is valid.
- Maximum **4 concurrent positions**, long or short where borrow is confirmed.
- Maximum **USD 2,000 position notional**.
- Planned risk sizing is capped at **0.10% of account equity per position** using the configured 3% trailing distance, then further capped by position notional. Four full position risk budgets represent 0.40% nominal planned risk before gaps, slippage, liquidity changes or stop execution effects. Losses are not guaranteed to stay within that estimate.
- Every confirmed fill must receive a verified broker-managed 3% GTC trailing stop. If protection cannot be verified, the system attempts a paper close and halts new entries.
- Untracked positions, orphan orders, unresolved cancels and unverified fills block further entries until reconciled.

An 8/10 event score is **not** a probability of success. Trailing stops do not guarantee an exit price or maximum loss. Alpaca documents that trailing stops do not trigger outside regular market hours, so overnight protection is not guaranteed by this mechanism.

## 24/7 runtime and recovery

The daemon runs continuously and polls Alpaca news every **120 seconds** by default, including weekends and US market holidays. It reconciles account state and protective orders on each cycle. Trading is gated by Alpaca's market clock; it does not submit new entries while the market is closed.

- A singleton file lock prevents a second daemon sharing the same state volume from starting.
- Each broker cycle runs in a child process with a hard timeout. A timed-out cycle terminates the daemon process so Docker's restart policy can recover it.
- Failed cycles use bounded exponential backoff; successful cycles reset the delay.
- The encrypted state file lives in a persistent Docker volume, not in Git history.
- Health/readiness and diagnostics are available on localhost: `/health`, `/ready`, `/status`, and `/research`.
- GitHub Actions runs tests, compilation, Compose validation and container builds. A separate manual workflow can deploy the container to your VPS over pinned SSH. Neither workflow submits broker orders.

This is a polling system, not a tick-level or high-frequency execution service. GitHub Actions alone cannot host a permanent process; an always-on VPS or Linux computer is required.

## Deploy on an always-on Linux host

For automated Ubuntu VPS setup, the manual GitHub Actions deploy workflow and secure SSH configuration, follow [deploy/vps/README.md](../deploy/vps/README.md).

The manual deployment option is:

Install Docker Engine and the Docker Compose v2 plugin, then:

```bash
git clone https://github.com/artclass11/AISCALPER.git
cd AISCALPER
cp .env.example .env
```

Create API credentials from the Alpaca **Paper Trading** dashboard. Generate a new encryption key:

```bash
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Edit `.env` and replace `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY`, and `AISCALPER_STATE_KEY`. Never commit or share the file. Keep a separate secure backup of the Fernet key; losing it makes the encrypted ledger unrecoverable. Leave `BUFFER_API_KEY` blank to disable X reporting.

Enable Docker at host boot and start:

```bash
sudo systemctl enable --now docker
docker compose up -d --build
docker compose ps
docker compose logs -f aiscalper
```

Verify service status:

```bash
curl -fsS http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8080/ready
curl -fsS http://127.0.0.1:8080/status
curl -fsS http://127.0.0.1:8080/research
```

- `/health` checks daemon liveness and cycle freshness.
- `/ready` returns HTTP 200 after a successful broker cycle; it returns 503 during startup or after a failed/safety-halted cycle.
- `/status` returns non-secret service counters and last-cycle metadata.
- `/research` returns the latest 25 deduplicated catalyst analyses.

The health port is bound to `127.0.0.1` only. Use SSH tunnelling for remote access:

```bash
ssh -L 8080:127.0.0.1:8080 YOUR_USER@YOUR_SERVER
```

The persistent Docker volume stores the encrypted ledger. Back up that volume and the Fernet key separately. Do not use `docker compose down -v` unless you intentionally want to delete the ledger. Start with a new volume unless you can authenticate an existing encrypted file with its original key.

## Monitoring and maintenance

```bash
docker compose ps
docker compose logs --since=2h aiscalper
docker compose restart aiscalper
docker compose up -d --build
docker compose down
```

Run only one active daemon against a paper account. Do not run a second trading process or workflow against the same Alpaca account. Check Alpaca Paper Trading for authoritative order and position state. A Buffer queue acknowledgment is not proof of final X publication.

## Research discipline and limitations

This version does not use a paid AI model or claim to be generative-AI powered. The news classifier and trade filters are explicit rules. Strategy changes should be evaluated with time-ordered walk-forward tests, realistic spread/fee/slippage assumptions and an untouched out-of-sample period. Paper trading is not proof of live profitability.

This software is experimental paper-trading research, not investment advice or a profit guarantee. Paper fills, stop behavior and simulated returns can differ materially from live execution.
