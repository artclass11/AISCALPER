# AISCALPER on free GitHub Actions

This is the no-VPS deployment mode. AISCALPER runs one finite Python research/trading cycle on a standard GitHub-hosted Ubuntu runner. After each successful cycle, it automatically dispatches the next cycle using the repository-scoped `GITHUB_TOKEN`, maintaining approximately a five-minute scan cadence. An hourly scheduled trigger restarts the chain if a run fails or is interrupted.

## Cost and operating model

The repository must remain **public** to use standard GitHub-hosted runners without runner-minute charges. Standard GitHub-hosted runners are free for public repositories. The workflow does not use larger runners or a self-hosted runner.

This is a sequence of short-lived GitHub Actions jobs, not a permanent server process. Each job starts, performs one Alpaca news/account/market cycle, writes the encrypted ledger to the GitHub Actions cache, waits until five minutes after the cycle began, dispatches the next job, and exits. New entries remain gated by Alpaca's US regular-session market clock. The hourly schedule is a recovery trigger, not the primary cadence.

The trading job has only `contents: read`. A separate rescheduler job receives `actions: write` solely to call GitHub's `workflow_dispatch` endpoint with the short-lived, repository-scoped `GITHUB_TOKEN`. GitHub documents that `workflow_dispatch` events can start runs when created with `GITHUB_TOKEN`. No personal access token or external scheduler is required.

GitHub can delay or drop scheduled events, and public-repository scheduled workflows can be automatically disabled after 60 days without repository activity. If a cycle fails, the self-dispatch chain stops rather than retrying aggressively; the hourly schedule is the fallback. This remains experimental automation, not an exchange-grade scheduler or a latency-sensitive production service.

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

Optional: add `BUFFER_API_KEY` for the connected Buffer X channel. With it present, AISCALPER queues posts after verified paper entries, verified closes, and the daily paper-account summary. Posts enter Buffer's automatic queue and publish according to that channel's schedule. The workflow summary reports whether Buffer accepted a post into its queue; that is not proof the post has already been sent by X. Set `BUFFER_ENTRY_POSTS_ENABLED=false` in the workflow environment only if you want to suppress entry posts.

**Never use Alpaca live-trading credentials.** The app's broker endpoint is hard-coded to Alpaca Paper Trading.

## 2. Start the workflow

After all three required secrets are saved:

1. Open **Actions** in the repository.
2. Select **AISCALPER GitHub Cloud Paper Trader**.
3. Click **Run workflow** and confirm.

The first run starts the automatic five-minute cycle chain. A scheduled recovery run is also configured at minute 7 of each hour. The agent scans news on weekends and holidays, but does not submit new entries while the US market is closed.

## 3. Check results

Each cycle appears under the workflow's Actions run history. Open a run and inspect the **One research and paper-trading cycle** step and the **AISCALPER cycle report** job summary. The logs show news catalysts, SIP market movers or IEX watchlist fallback candidates, individual signal rejection reasons, safety checks and broker response messages. The summary shows tracked paper positions, research events, Buffer queue status, and any returned Buffer post IDs.

The Alpaca Paper Trading dashboard is the authoritative place to verify orders, fills, positions and account equity. Buffer's post list is the authoritative place to verify whether an item is queued, sent or errored; a post ID returned from the queue-creation call confirms acceptance only.

The trade/research ledger is encrypted with `AISCALPER_STATE_KEY` before it is saved to a GitHub Actions cache. The key is not stored in the repository. Cache restore/save is serialized by a workflow concurrency group to avoid two cycles trading from the same previous state.

If the cache is missing or evicted, the engine starts with an empty ledger. It reconciles broker positions and orders and is designed to halt new entries when it detects untracked exposure. Still, treat the cache as operational state rather than a durable backup; keep the Fernet key backed up separately and inspect Alpaca's paper account after any prolonged workflow outage.

## 4. Important GitHub limitations

- Standard GitHub-hosted runners are free for public repositories; switching the repository to private can introduce included-minute limits and charges.
- The workflow self-dispatches after successful cycles, but GitHub can delay starting a queued workflow.
- The hourly schedule is a recovery trigger; GitHub may delay scheduled events, and public-repository scheduled workflows can be disabled after 60 days without repository activity.
- A GitHub-hosted runner is ephemeral. It does not expose a persistent health endpoint or stay alive between cycles.
- Concurrency prevents two workflow jobs from executing this strategy simultaneously, but it is not an exchange-grade scheduler.

## Safety and strategy limitations

This workflow runs the deterministic, rules-based market-momentum and news-catalyst paper-trading engine. It is not connected to a generative AI model and does not guarantee profits. A qualifying news event is not a probability of success. Alpaca trailing stops do not trigger outside regular market hours, so overnight protection cannot be assumed.

Keep the account paper-only. Do not change the broker host to a live endpoint or store live credentials in Actions secrets.
