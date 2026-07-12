# Live `sjr` run (e.g. DEV-80477 — Intacct STAMPLI_LINK)

Run on a machine where Jira + GitHub credentials are available (not in headless CI without secrets).

## 1. Credentials

**Option A — env + `gh`:**

```bash
export JIRA_EMAIL="your@stampli.com"
export JIRA_API_TOKEN="..."   # or JIRA_API_TOKEN_FILE=~/.stampli-jira-resolver/jira_api_token
gh auth login                  # for `gh search prs` + PR URLs in evidence
```

**Option B — Playwright JSON (no `export` for secrets):** default file  
`~/.stampli-jira-resolver/playwright-credentials.json` with keys `jira_email`, `jira_api_token`, optional `github_token`.  
Or set `SJR_PLAYWRIGHT_CREDENTIALS_JSON` to a custom path. Populate via:

```bash
pip install -e '.[playwright]' && playwright install chromium
# Opens real Atlassian + GitHub pages — log in (SSO ok), create tokens, click Copy, Enter in terminal:
python scripts/playwright_obtain_credentials.py
# Optional: same flow then full pipeline for DEV-80477 (dry-run):
python scripts/playwright_obtain_credentials.py --ticket DEV-80477 --run-sjr
# Or paste-only helper (no live sites):
python scripts/playwright_save_credentials.py
```

## 2. Optional: enrich Claude with known core PRs

In `~/.stampli-jira-resolver/config.yaml`, under `github:`:

```yaml
reference_urls:
  - "https://github.com/Stampli/core/pull/3431"
  - "https://github.com/Stampli/core/pull/7446"
```

These append to `Evidence.related_pull_requests` and `plan_resolution` prompts.

## 3. Run read/write in iTerm2 (when `claude -p` works best there)

`stampli_jira_resolver` invokes `claude` via **`zsh -ilc`** so your **`~/.zshrc`** function applies. If Cursor’s embedded terminal times out but **iTerm2** is reliable:

```bash
cd ~/stampli-jira-resolver
chmod +x scripts/run-sjr-iterm.sh
./scripts/run-sjr-iterm.sh DEV-80477   # or your ticket key
```

This opens **iTerm**, prints optional `~/.stampli-jira-resolver/sjr-extra-context-<TICKET>.md`, then runs **`sjr config`** and **`sjr --verbose --execute run --ticket …`**.

Ensure `github.reference_urls` / `claude_agent.timeout_seconds` are set in `~/.stampli-jira-resolver/config.yaml` as needed.

## 4. Commands (same as below, any terminal)

```bash
cd ~/stampli-jira-resolver
source .venv/bin/activate
pip install -e .   # if needed

sjr config
sjr transition DEV-80477 --to "In Progress" --execute   # if status allows
sjr classify DEV-80477
sjr investigate DEV-80477
sjr resolve DEV-80477              # dry-run
sjr resolve DEV-80477 --execute      # posts comment / actions per plan
# or
sjr report DEV-80477 --execute
```

Use `--json` for machine-readable output.

## 5. Claude CLI

Ensure `claude` works via `zsh -ilc 'claude --version'` (function from `~/.zshrc`). Enable in config:

```yaml
claude_agent:
  enabled: true
```
