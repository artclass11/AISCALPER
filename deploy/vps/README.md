# AISCALPER Ubuntu VPS deployment

AISCALPER's 24/7 process runs on your Ubuntu VPS. GitHub Actions runs CI and provides a **manual SSH deployment workflow**; GitHub-hosted runners are not the permanent trading runtime.

The deployment workflow is `.github/workflows/deploy-paper-vps.yml`. It only runs when you click **Run workflow**. It uses a dedicated SSH key and a pinned SSH host key. Alpaca API credentials remain in the VPS's local `.env` file and are never added to GitHub Secrets.

## 1. Prepare the Ubuntu VPS

Use an always-on Ubuntu 22.04 or 24.04 VPS. Create a non-root account for deployment and make sure SSH access works.

Install Git, Docker Engine and the Docker Compose v2 plugin. Follow Docker's official Ubuntu instructions:
https://docs.docker.com/engine/install/ubuntu/

Enable Docker at boot:

```bash
sudo systemctl enable --now docker
git --version
docker --version
docker compose version
```

The SSH user used by the workflow must be allowed to run Docker commands. On a single-purpose VPS, you can add that user to the `docker` group and then sign out and back in:

```bash
sudo usermod -aG docker "$USER"
```

**Security note:** membership in the Docker group grants root-equivalent control of the VPS. Use a dedicated server and deploy account, keep SSH access restricted, and do not reuse this key for other services. Do not expose port 8080 publicly; Compose binds the health API to localhost only.

## 2. Create a dedicated SSH key for GitHub Actions

On your own computer, generate a dedicated Ed25519 key. Leave the passphrase empty so GitHub Actions can use it non-interactively.

Linux/macOS:

```bash
ssh-keygen -t ed25519 -C "aiscalper-github-deploy" -f ~/.ssh/aiscalper_vps
ssh-copy-id -i ~/.ssh/aiscalper_vps.pub YOUR_USER@YOUR_VPS_HOST
```

For a non-standard SSH port, add `-p YOUR_PORT` to `ssh-copy-id`.

Windows PowerShell:

```powershell
ssh-keygen -t ed25519 -C "aiscalper-github-deploy" -f "$env:USERPROFILE\.ssh\aiscalper_vps"
Get-Content -Raw "$env:USERPROFILE\.ssh\aiscalper_vps.pub" | ssh YOUR_USER@YOUR_VPS_HOST "umask 077; mkdir -p ~/.ssh; cat >> ~/.ssh/authorized_keys; chmod 700 ~/.ssh; chmod 600 ~/.ssh/authorized_keys"
```

For a non-standard port on Windows, add `-p YOUR_PORT` to the `ssh` command.

Keep the private key (`aiscalper_vps`, without `.pub`) private. Do not commit it, upload it to the repository, or paste it into ChatGPT.

## 3. Pin the VPS SSH host key

On your computer, collect the Ed25519 host-key line:

Linux/macOS:

```bash
ssh-keyscan -t ed25519 -p 22 YOUR_VPS_HOST > aiscalper_known_hosts
```

Windows PowerShell:

```powershell
ssh-keyscan -t ed25519 -p 22 YOUR_VPS_HOST | Out-File -Encoding ascii .\aiscalper_known_hosts
```

Before trusting it, verify the host-key fingerprint using your VPS provider's web console:

```bash
sudo ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

Compare that fingerprint with:

```bash
ssh-keygen -lf aiscalper_known_hosts
```

They must match. For a non-standard SSH port, use the same port in `ssh-keyscan`; the generated known-hosts entry will include the port.

## 4. Add GitHub deployment settings

In the repository, open **Settings → Secrets and variables → Actions**.

Add these repository **Secrets**:

| Secret name | Value |
|---|---|
| `VPS_HOST` | VPS IP address or DNS hostname |
| `VPS_USER` | Non-root SSH username with Docker access |
| `VPS_SSH_PRIVATE_KEY` | Full contents of `~/.ssh/aiscalper_vps` (private key) |
| `VPS_SSH_KNOWN_HOSTS` | Full verified line from `aiscalper_known_hosts` |

On Windows, display the private key locally with `Get-Content -Raw "$env:USERPROFILE\.ssh\aiscalper_vps"` and paste it directly into the GitHub Secret field. Do not put it in a repository file.

Optionally add a repository **Variable** named `VPS_SSH_PORT`. It defaults to `22`.

Do **not** add `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY`, or `AISCALPER_STATE_KEY` to GitHub. These belong only on the VPS.

## 5. Run the first deployment

Go to **Actions → AISCALPER Paper VPS Deploy → Run workflow → Run workflow**.

On the first run, the workflow clones `artclass11/AISCALPER` into `~/AISCALPER`, creates a mode-600 `.env` template, and stops with a setup-needed message. This first run is expected to stop before starting the bot.

SSH into your VPS:

```bash
ssh -p 22 YOUR_USER@YOUR_VPS_HOST
cd ~/AISCALPER
nano .env
```

From the Alpaca **Paper Trading** dashboard, copy the paper API key and paper secret into these entries:

```dotenv
APCA_API_KEY_ID=YOUR_ALPACA_PAPER_KEY
APCA_API_SECRET_KEY=YOUR_ALPACA_PAPER_SECRET
AISCALPER_STATE_KEY=PASTE_GENERATED_FERNET_KEY
```

Replace every placeholder with the actual value. Generate a Fernet key on the VPS using Python's standard library:

```bash
python3 -c 'import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'
```

Paste the generated key after `AISCALPER_STATE_KEY=`. Save the file, then ensure permissions are restricted:

```bash
chmod 600 ~/AISCALPER/.env
```

Leave `BUFFER_API_KEY` blank to disable optional social reporting. Never send Alpaca credentials or the Fernet key in chat, issues, pull requests, or logs. Back up the Fernet key securely and separately from the VPS; without it, the encrypted ledger cannot be recovered.

Now run **Actions → AISCALPER Paper VPS Deploy → Run workflow** again. The workflow updates the checkout, validates the configuration and Fernet key, builds the Docker image, starts the service, and checks its local health endpoint.

## 6. Verify and monitor

On the VPS:

```bash
cd ~/AISCALPER
docker compose ps
docker compose logs --since=30m aiscalper
```

For local health inspection from your computer, create an SSH tunnel:

```bash
ssh -L 8080:127.0.0.1:8080 YOUR_USER@YOUR_VPS_HOST
```

Then open these endpoints on your computer:

- `http://127.0.0.1:8080/health`
- `http://127.0.0.1:8080/ready`
- `http://127.0.0.1:8080/status`
- `http://127.0.0.1:8080/research`

A passing container health check confirms the process is responding; it does not by itself prove Alpaca authentication or order submission. Review the container logs and the **Alpaca Paper Trading** dashboard before relying on the system.

## 7. Operations and recovery

```bash
cd ~/AISCALPER
docker compose ps
docker compose logs --since=2h aiscalper
docker compose restart aiscalper
docker compose up -d --build
docker compose down
```

The container restarts after process or host restarts; cycle failures use bounded backoff. A singleton lock prevents a second daemon sharing the same volume from starting. Do not run another order-submitting copy against the same Alpaca account.

The encrypted ledger persists in the named volume `aiscalper-data`. Back up that volume and the Fernet key separately. **Do not run `docker compose down -v`** unless you deliberately want to delete the encrypted ledger.

## Operating limits

AISCALPER monitors the configured Alpaca news feed every 120 seconds by default, including outside US market hours. It can submit **paper** orders only when Alpaca confirms the US regular equity session is open and all event, price, liquidity and risk checks pass. This is a polling system, not a tick-level execution service. Alpaca trailing stops do not trigger outside regular market hours, so overnight protection cannot be assumed.

The current classifier is deterministic and rules-based, not connected to a generative-AI model. Paper performance is not a profit guarantee and may differ materially from live execution. The broker endpoint is hard-coded to Alpaca Paper Trading; this deployment has no live-trading switch.
