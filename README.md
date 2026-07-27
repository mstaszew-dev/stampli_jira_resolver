# stampli-jira-resolver

Automatic Jira ticket triage, investigation, and resolution for Stampli engineering.

Pulls assigned tickets from Jira Cloud, classifies by ERP system and issue category, runs targeted diagnostic workflows, and posts structured resolution comments back to Jira.

## Quick start

```bash
# Install
cd ~/stampli-jira-resolver
pip install -e .

# Set credentials (any one token source is enough)
export JIRA_EMAIL="your.email@example.com"
export JIRA_API_TOKEN="your-api-token"
# Optional alternatives to JIRA_API_TOKEN:
# export JIRA_API_TOKEN_FILE="$HOME/.stampli-jira-resolver/jira_api_token"
# export JIRA_API_TOKEN_CMD='security find-generic-password -s "Jira API" -w'   # macOS Keychain

# Cursor: you can also use Playwright MCP (`user-playwright`) in-chat to open Atlassian/GitHub; see docs/PLAYWRIGHT_MCP.md
# Optional: Playwright/MCP-style JSON (no env vars) — default path when file exists:
#   ~/.stampli-jira-resolver/playwright-credentials.json
# Keys: jira_email, jira_api_token, github_token (see also SJR_PLAYWRIGHT_CREDENTIALS_JSON).
# Populate with either:
#   pip install -e '.[playwright]' && playwright install chromium
#   python scripts/playwright_obtain_credentials.py    # opens Atlassian + GitHub; you log in; Copy → Enter
#   # or manual paste form:
#   python scripts/playwright_save_credentials.py

# GitHub PR hints use `gh`; same login as GitHub in Chrome — ensure `gh auth login`, or set github_token in the JSON above.
# When `github.use_gh_cli_token: true` (default), `GH_TOKEN` is taken from `gh auth token`.
# Optional: `github.reference_urls` — list of PR URLs always injected into evidence and Claude `plan_resolution` prompts.

# Copy config template
mkdir -p ~/.stampli-jira-resolver
cp config/config.yaml.template ~/.stampli-jira-resolver/config.yaml

# Verify config
sjr config

# Fetch your assigned tickets
sjr fetch

# Classify a specific ticket
sjr classify DEV-12345

# Investigate with evidence collection
sjr investigate DEV-12345

# Resolve (dry-run by default)
sjr resolve DEV-12345

# Move ticket to a workflow status (e.g. In Progress) — use --execute to apply
sjr transition DEV-12345 --to "In Progress" --execute

# Full pipeline
sjr run --limit 10
```

## Commands

| Command | Description |
|---|---|
| `sjr fetch` | Pull assigned tickets from Jira |
| `sjr classify TICKET` | Classify a ticket by ERP system and issue type |
| `sjr investigate TICKET` | Run diagnostics and collect evidence |
| `sjr resolve TICKET` | Attempt resolution (dry-run by default) |
| `sjr transition TICKET --to STATUS` | Change Jira status (`--execute` to apply) |
| `sjr report TICKET` | Post findings to Jira |
| `sjr run` | Full pipeline: fetch → classify → investigate → resolve → report |
| `sjr status` | Show recent resolution history |
| `sjr config` | Validate and display config |

## Global options

| Option | Default | Description |
|---|---|---|
| `--dry-run` / `--execute` | `--dry-run` | Prevent or allow Jira mutations |
| `--config PATH` | `~/.stampli-jira-resolver/config.yaml` | Config file path |
| `--verbose` | off | Enable debug logging |
| `--json` | off | Output results as JSON |

## Claude Code CLI (replaces OpenClaw)

Tier‑2 analysis uses **`claude`** from your shell (`~/.zshrc` function → Bedrock). Configure under `claude_agent:` in `config.yaml`. Legacy `openclaw:` blocks are auto-migrated.

- **GitHub PR hints:** enable `github:` and `gh auth login`; evidence collection runs `gh search prs`.
- **Remove OpenClaw:** see `docs/UNINSTALL_OPENCLAW.md`.
- **Review loop:** `./scripts/review-quality-loop.sh` (local `claude -p` on `git diff`; optional `--hub` + `--pr-url` for reviewer-hub with **Claude only**).

## Safety model

All Jira mutations (comments, transitions) are gated by `--dry-run` (on by default). To actually post comments or transition tickets, pass `--execute`.

Resolution tiers:

| Tier | Actions | Auto-resolve? |
|---|---|---|
| **Observe** | Log collection, status checks | Yes |
| **Analyze** | Code search, root cause analysis | Yes (comment only) |
| **Plan** | Propose code/config changes | No — post as plan |
| **Mutate** | Apply changes, restart services | No — blocked |

## Classifier

Tickets are classified by:

1. **ERP system** — detected from prefix tags (`[GP]`, `[INTACCT]`, etc.) and keywords
2. **Issue category** — export mismatch, decimal precision, pre-requisite, field mapping, etc.
3. **Severity** — critical/high/medium/low from Jira priority + keyword signals
4. **Resolution tier** — determines auto-resolve eligibility

## Stampli CLI integration

When the `stampli` CLI is available, the tool uses it for runtime diagnostics:

```bash
stampli --json status ENV1 auto    # check runtime state
stampli --json doctor ENV1 auto    # run diagnostics
stampli --json triage auto         # condensed health check
```

Codebase searches use `rg` across configured search paths (`~/stampli/stampli1`, `~/stampli/stampli5`).

## Configuration

See [`config/config.yaml.template`](config/config.yaml.template) for the full config reference.

Key environment variables:
- `JIRA_EMAIL` — Jira account email
- `JIRA_API_TOKEN` — Jira API token (generate at https://id.atlassian.com/manage-profile/security/api-tokens)
- `SJR_PLAYWRIGHT_CREDENTIALS_JSON` — optional path to JSON with `jira_email`, `jira_api_token`, `github_token` (used when env vars are unset; default file path is used if that file exists)

## Development

```bash
pip install -e ".[dev]"
pytest
```

## Architecture

See [`DESIGN.md`](DESIGN.md) for the full architecture document, including component diagram, classifier taxonomy, resolution workflows, and safety model.
