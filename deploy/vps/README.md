# AISCALPER VPS deployment

AISCALPER requires an always-on Linux VPS or always-on Linux host. GitHub Actions runs CI checks only; it is not the 24/7 runtime.

## Install Docker

Install Docker Engine and the Docker Compose v2 plugin for your Linux distribution. Enable Docker at boot:

```bash
sudo systemctl enable --now docker
docker --version
docker compose version
```

## Configure paper credentials

```bash
git clone https://github.com/artclass11/AISCALPER.git
cd AISCALPER
cp .env.example .env
```

Create API credentials from the Alpaca **Paper Trading** dashboard. Generate the Fernet encryption key locally:

```bash
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Edit `.env` and set `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY`, and `AISCALPER_STATE_KEY`. Never commit this file or send credentials in issues, pull requests, or chat. Back up the Fernet key securely; losing it makes the encrypted ledger unrecoverable. Leave `BUFFER_API_KEY` blank to disable X reporting.

## Start and verify

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f aiscalper
```

```bash
curl -fsS http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8080/ready
curl -fsS http://127.0.0.1:8080/status
curl -fsS http://127.0.0.1:8080/research
```

The endpoints are exposed on localhost only. Use an SSH tunnel if remote inspection is needed:

```bash
ssh -L 8080:127.0.0.1:8080 YOUR_USER@YOUR_SERVER
```

The agent scans news every two minutes by default, including outside US market hours. It can submit new paper orders only while Alpaca confirms the US regular equity session is open and all event, price, liquidity and risk checks pass. The encrypted ledger persists in the named volume `aiscalper-data`.

## Recover and maintain

```bash
docker compose ps
docker compose logs --since=2h aiscalper
docker compose restart aiscalper
docker compose up -d --build
docker compose down
```

The container restarts on process exit or host restart; cycle failures use bounded backoff. A singleton file lock prevents a second daemon sharing the same volume from starting. Do not start another order-submitting process or manual GitHub workflow against the same Alpaca account.

Do not run `docker compose down -v` unless you deliberately want to delete the encrypted ledger. Back up the Docker volume and Fernet key separately.

## Limits

This is a polling system, not a tick-level execution service. A 24/7 monitor does not mean US stocks trade 24/7. Alpaca trailing stops do not trigger outside regular market hours, so overnight protection cannot be assumed. The strategy is rules-based and not connected to a generative AI provider. Paper results are not a profit guarantee and may differ materially from live execution.
