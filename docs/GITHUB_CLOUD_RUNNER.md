# AISCALPER GitHub Cloud Runner

This setup uses GitHub Actions as a best-effort scheduled compute runner. It is not a VPS and it does not keep a process alive between runs.

## What runs

The workflow at .github/workflows/aiscalper-github-runner.yml starts one AISCALPER engine cycle every five minutes, 24 hours a day, after the enable variable is set. Each run downloads the code, installs Python dependencies, validates the paper-account secrets, scans and scores news, checks the Alpaca market clock, reconciles existing positions, and may submit qualifying paper orders during US regular market hours.

The job exits after one cycle. The workflow timeout is eight minutes. Alpaca-native GTC trailing stops remain broker-side between GitHub jobs; the bot itself is not continuously resident. A scheduled cycle can be late or skipped, so there is no exact five-minute or 100% uptime guarantee.

## One-time GitHub configuration

In the repository, open Settings → Secrets and variables → Actions.

Add these repository secrets:

| Name | Value |
| --- | --- |
| APCA_API_KEY_ID | Alpaca paper-trading API key |
| APCA_API_SECRET_KEY | Alpaca paper-trading API secret |
| AISCALPER_STATE_KEY | A Fernet key generated locally |
| BUFFER_API_KEY | Optional Buffer API key for X reports |

Generate the encryption key on your own computer using Python and the cryptography package:

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Add the printed value as the AISCALPER_STATE_KEY secret. Save a secure backup separately. Never paste secrets into chat, commit them, or place them in workflow files. Use Alpaca paper credentials only. The trading endpoint is hard-coded to Alpaca Paper Trading.

Then open Settings → Secrets and variables → Actions → Variables and add:

| Variable | Value |
| --- | --- |
| AISCALPER_ENABLE_GITHUB_PAPER_CYCLE | true |

This variable is the explicit activation switch. Leave it unset or false until all three required secrets are present and the Fernet key is valid. The optional Buffer key only enables reporting; it is not required for paper execution.

## How to verify

Open the repository Actions tab and select AISCALPER GitHub Cloud Runner. A scheduled run should appear about every five minutes. Open a run and inspect the secret-validation step, news-scan logs, market-clock decision, reconciliation output and final state-persistence step.

A successful workflow run means the code cycle completed successfully. It does not mean a trade was placed. The strategy is designed to take zero trades when no event passes all filters. Verify actual submitted orders, fills, positions and trailing stops in the Alpaca paper dashboard. Verify queued and published reports separately in Buffer and X.

## GitHub-hosted runner limitations

- GitHub documents a minimum schedule interval of five minutes. Scheduled workflows can be delayed during high load and queued schedules can be dropped.
- GitHub-hosted jobs are finite. This workflow intentionally ends each cycle after at most eight minutes; it does not run indefinitely.
- The workflow runs from the default branch. For public repositories, scheduled workflows are automatically disabled after 60 days without repository activity.
- State is Fernet-encrypted and committed only when its decrypted contents change. The encryption key remains in GitHub Actions Secrets.
- GitHub Actions is not a live market-data streaming service, a persistent VPS, or a guaranteed 24/7 execution venue.

The repository is public, so standard GitHub-hosted runner usage is currently free for public repositories under GitHub's published billing rules. Review current policies before increasing frequency or moving the repository to private.

## Optional true VPS mode

For a resident process with restart supervision and a two-minute poll loop, use the included Docker Compose daemon on an always-on Linux VPS. Do not run that VPS daemon at the same time as the scheduled GitHub trading workflow. Both modes use the same paper account and ledger and must never compete.
