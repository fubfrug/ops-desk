# Install ops-desk

These guides install `ops-desk` from its published images. You need no source tree and no
build tools. They are written for an operator who has never seen `ops-desk`, and for an AI
agent told to install it.

## Install in this order

| Step | Guide | Result |
|---|---|---|
| 1 | [Requirements](requirements.md) | A host with Docker, open network paths, image access |
| 2 | [Install the core](core.md) | A healthy core behind your reverse proxy |
| 3 | [First-run setup](first-run-setup.md) | An organization, an environment, a user, and tokens |
| 4 | [Install the runner](runner.md) | An enrolled runner that shows `online` |
| 5 | [Connect Alertmanager](alertmanager.md) | Events from Alertmanager open alerts |
| 6 | [Anthropic API keys](api-keys.md) | Triage runs for each environment |
| 7 | [Telegram](telegram.md) | Alert topics on your phone |
| 8 | [Email fallback and metrics](email-and-metrics.md) | Pages reach you when Telegram is down, and Prometheus watches `ops-desk` |

Steps 1 to 5 give a working install. Steps 6 to 8 are optional, and you can do them in any
order.

## Reference

| Guide | Use it when |
|---|---|
| [Configuration reference](configuration.md) | You need the meaning or default of a setting |
| [Upgrade](upgrading.md) | A new release is out |
| [Back up and restore](backup-and-restore.md) | You set up backups, or you must recover |
| [Troubleshooting](troubleshooting.md) | Something does not work |

## Names used in these guides

The examples use made-up names. Replace each one with your own.

| Example | What it stands for |
|---|---|
| `0.1.0` | The release you install |
| `ops.example.com` | The core's public host name |
| `acme` | Your organization's slug |
| `production` | An environment's slug |
| `olive` | A user name |
| `site-a` | A runner's name |
| `*.example.internal` | Hosts inside your monitored network |
