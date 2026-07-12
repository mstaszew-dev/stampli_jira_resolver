# Playwright MCP (Cursor) vs local `python scripts/…`

## What “can’t” referred to

- **Headless / sandbox terminal runs** only have the **Python + Playwright** script (`playwright_obtain_credentials.py`). That process has **no access** to Cursor’s **Playwright MCP** browser unless you run it yourself locally.
- **SSO / MFA / email OTP** always need **you** in the loop. No tool (MCP or script) can invent Atlassian or GitHub session secrets without your approval on device/email.

## What Playwright MCP *can* do here

In Cursor, the agent can call **`user-playwright`** tools, for example:

1. `browser_navigate` → `https://id.atlassian.com/manage-profile/security/api-tokens`
2. You **log in** and complete **Verify your identity** (email code, SSO, etc.) in the **same** MCP-controlled browser.
3. After a new API token is shown, the agent can try **`browser_evaluate`** / snapshot to read the page, or you **Copy** the token and we fall back to the **clipboard + JSON file** flow.

Same pattern for GitHub: `browser_navigate` → `https://github.com/settings/tokens/new` → you create a PAT → copy or scrape once visible.

## Suggested handoff to `sjr`

After credentials are saved to  
`~/.stampli-jira-resolver/playwright-credentials.json` (via MCP-assisted copy/paste or the local script):

```bash
sjr config
sjr run --ticket DEV-80477
# or with mutations:
sjr --execute run --ticket DEV-80477
```

## Security

Treat tokens like passwords. Prefer **`0600`** on the JSON file and avoid committing it to git.
