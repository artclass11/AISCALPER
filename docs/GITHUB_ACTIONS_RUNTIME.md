# AISCALPER on free GitHub Actions

This is the no-VPS deployment mode. AISCALPER runs one finite Python research/trading cycle on a standard GitHub-hosted Ubuntu runner. The workflow is scheduled every five minutes and can also be started manually.

## Cost and operating model

The repository must remain **public** to use standard GitHub-hosted runners without runner-minute charges. GitHub currently states standard hosted runner use is free for public repositories. The workflow does not use larger runners or a self-hosted runner.

This is not a permanent server process. Each scheduled job starts, performs one Alpaca news/account/market cycle, writes the encrypted ledger to the GitHub Actions cache, and exits. New entries remain gated by Alpaca's US regular-session market clock. The practical cadence is approximately five minutes, not uninterrupted 24/7 execution.

GitHub's minimum supported schedule interval is five minutes. Scheduled jobs can be delayed or dropped during platform load, and scheduled workflows in public repositories can be automatically disabled after 60 days without repository activity. Check the Actions tab regularly. This setup is suitable for free paper-trading experiments, not latency-sensitive or production-critical execution.

## 1. Add repository Actions secrets

Open **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret name | Value |
|---|---|
| `ALPACA_PAPER_API_KEY` | API key from the Alpaca **Paper Trading** account |
| `ALPACA_PAPER_API_SECRET` | Secret from the same Alpaca **Paper Trading** account |
| `AISCALPER_STATE_KEY` | A new Fernet key generated locally |

Generate the Fernet key on your computer with Python and the installed project dependency:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Or generate a compatible key using only Python's standard library:

```bash
python -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

Save the generated key securely in a password manager or another safe backup. Do not commit it, put it in a workflow file, or send it in chat. Changing or losing the key makes the existing encrypted trading ledger unreadable.

Optional: add `BUFFER_API_KEY` for the connected Buffer X channel. With it present, AISCALPER queues posts after verified paper entries, verified closes, and the daily paper-account summary. Posts enter Buffer's automatic queue and publish according to that channel's schedule. Set `BUFFER_ENTRY_POSTS_ENABLED=false` in the workflow environment only if you want to suppress entry posts.

**Never use Alpaca live-trading credentials.** The app's broker endpoint is hard-coded to Alpaca Paper Trading.

## 2. Start the workflow

After all three required secrets are saved:

1. Open **Actions** in the repository.
2. Select **AISCALPER GitHub Cloud Paper Trader**.
3. Click **Run workflow** and confirm.

The scheduled trigger then starts a new cycle every five minutes. It also runs on weekends and holidays for news research, but it does not submit new entries while the US market is closed.

## 3. Check results

Each cycle appears under the workflow's Actions run history. Open a run and inspect the **One research and paper-trading cycle** step. The logs show the number of news articles screened, qualifying catalysts, safety checks and broker response messages. The Alpaca Paper Trading dashboard is the authoritative place to verify orders, fills, positions and account equity.

The trade/research ledger is encrypted with `AISCALPER_STATE_KEY` before it is saved to a GitHub Actions cache. The key is not stored in the repository. Cache restore/save is serialized by a workflow concurrency group to avoid two cycles trading from the same previous state.

If the cache is missing or evicted, the engine starts with an empty ledger. It reconciles broker positions and orders and is designed to halt new entries when it detects untracked exposure. Still, treat the cache as operational state rather than a durable backup; keep the Fernet key backed up separately and inspect Alpaca's paper account after any prolonged workflow outage.

## 4. Important GitHub limitations

- Standard GitHub-hosted runners are free for public repositories; switching the repository to private can introduce included-minute limits and charges.
- GitHub supports schedules no more frequent than once every five minutes.
- Scheduled events can be delayed or dropped during periods of high Actions load.
- Public-repository scheduled workflows can be disabled automatically after 60 days without repository activity.
- A GitHub-hosted runner is ephemeral. It does not expose a persistent health endpoint or stay alive between cycles.
- Concurrency prevents two workflow jobs from executing this strategy simultaneously, but it is not an exchange-grade scheduler.

## Safety and strategy limitations

This workflow runs the existing deterministic, rules-based research and paper-trading engine. It is not connected to a generative AI model and does not guarantee profits. A qualifying news event is not a probability of success. Alpaca trailing stops do not trigger outside regular market hours, so overnight protection cannot be assumed.

Keep the account paper-only. Do not change the broker host to a live endpoint or store live credentials in Actions secrets.
