# AISCALPER

**24/7 news-research and paper-trading agent for US stocks and ETFs.**

AISCALPER continuously discovers market-moving news and records deduplicated catalyst analysis. When the US regular session is open, it combines independent publisher corroboration and a linked primary source with live quote, liquidity, VWAP, trend and volume checks before considering a paper entry.

## Operating limits

- **Paper trading only.** The broker endpoint is hard-coded to Alpaca Paper Trading; no live endpoint or live switch exists.
- Maximum **4 submitted entries per New York trading day** and **4 concurrent positions**. There is no minimum trade quota.
- Maximum USD 2,000 position notional and planned risk capped at 0.10% of account equity per position using the configured 3% trailing distance.
- A qualifying news event needs two independent recognized publishers, a linked primary source and a rules-based impact score of at least 8/10.
- Entries are gated by Alpaca's regular-session market clock. Every confirmed fill must have a verified broker-managed trailing stop.

## Always-on operation

A Dockerized daemon scans news every 120 seconds by default, including nights, weekends and market holidays. It keeps an encrypted catalyst/trade ledger in a persistent Docker volume, uses a singleton lock, child-process timeout, bounded retry backoff and Docker restart policy.

The local status endpoints are `/health`, `/ready`, `/status`, and `/research`. GitHub Actions runs CI checks and provides a separate **manual SSH deployment workflow** for an Ubuntu VPS. Neither workflow submits broker orders; the daemon on the VPS sends paper orders directly to Alpaca's paper endpoint.

## Deploy

An always-on Linux VPS or Linux computer is required; GitHub Actions alone is not a permanent service.

For automated VPS setup, SSH hardening, GitHub Secrets and first-run instructions, follow the [Ubuntu VPS deployment guide](deploy/vps/README.md). The manual alternative is:

1. Install Docker Engine and Docker Compose v2.
2. Clone this repo and run `cp .env.example .env`.
3. Add Alpaca **Paper Trading** credentials and a locally generated Fernet encryption key to `.env`.
4. Run `sudo systemctl enable --now docker` and `docker compose up -d --build`.
5. Check `docker compose ps`, logs and `http://127.0.0.1:8080/health`.

Strategy, entry gates and risk details: [trading/README.md](trading/README.md).

The current catalyst classifier is deterministic and rules-based, not a connected generative-AI model. This is experimental paper trading, not investment advice or a profit guarantee. Alpaca trailing stops do not trigger outside regular market hours.
