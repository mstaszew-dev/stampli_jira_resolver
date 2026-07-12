#!/usr/bin/env python3
"""
Open a browser window to paste Jira + GitHub tokens and save JSON for sjr.

Writes: ~/.stampli-jira-resolver/playwright-credentials.json (mode 0600)

Install: pip install 'stampli-jira-resolver[playwright]' && playwright install chromium

Or set SJR_PLAYWRIGHT_CREDENTIALS_JSON to a custom output path.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _default_out() -> Path:
    p = os.environ.get("SJR_PLAYWRIGHT_CREDENTIALS_JSON", "").strip()
    if p:
        return Path(p).expanduser()
    return Path.home() / ".stampli-jira-resolver" / "playwright-credentials.json"


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(
            "Install Playwright: pip install 'stampli-jira-resolver[playwright]' && playwright install chromium",
            file=sys.stderr,
        )
        return 1

    out = _default_out()
    out.parent.mkdir(parents=True, exist_ok=True)

    saved: list[str] = []

    html = """
<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"/><title>sjr — save credentials</title>
<style>
body { font-family: system-ui, sans-serif; max-width: 560px; margin: 2rem auto; padding: 0 1rem; }
label { display: block; margin-top: 1rem; font-weight: 600; }
input { width: 100%; padding: 0.5rem; box-sizing: border-box; }
button { margin-top: 1.5rem; padding: 0.6rem 1.2rem; cursor: pointer; }
p.hint { color: #444; font-size: 0.9rem; }
.ok { color: green; }
</style>
</head>
<body>
<h1>stampli-jira-resolver credentials</h1>
<p class="hint">Paste your <strong>Jira API token</strong> (Atlassian account → Security → API tokens) and optional
<strong>GitHub PAT</strong> (fine-grained or classic with <code>repo</code> / <code>read:org</code> as needed for <code>gh</code>).</p>
<label for="jira_email">Jira email</label>
<input id="jira_email" type="email" autocomplete="username" placeholder="you@stampli.com"/>
<label for="jira_api_token">Jira API token</label>
<input id="jira_api_token" type="password" autocomplete="off" placeholder="Atlassian API token"/>
<label for="github_token">GitHub token (optional, for gh search prs)</label>
<input id="github_token" type="password" autocomplete="off" placeholder="ghp_... or fine-grained PAT"/>
<button id="btn">Save to disk and close</button>
<p id="status"></p>
<script>
async function save() {
  const status = document.getElementById('status');
  status.textContent = 'Saving...';
  try {
    const path = await window._saveCredentials({
      jira_email: document.getElementById('jira_email').value,
      jira_api_token: document.getElementById('jira_api_token').value,
      github_token: document.getElementById('github_token').value,
    });
    status.innerHTML = '<span class="ok">Saved to:</span><br><code>' + path + '</code><br>You can close this window.';
  } catch (e) {
    status.textContent = 'Error: ' + e;
  }
}
document.getElementById('btn').addEventListener('click', save);
</script>
</body>
</html>
"""

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)

        def save_credentials(payload: dict) -> str:
            nonlocal browser
            data = {
                "jira_email": (payload.get("jira_email") or "").strip(),
                "jira_api_token": (payload.get("jira_api_token") or "").strip(),
                "github_token": (payload.get("github_token") or "").strip(),
            }
            text = json.dumps(data, indent=2) + "\n"
            out.write_text(text, encoding="utf-8")
            try:
                os.chmod(out, 0o600)
            except OSError:
                pass
            saved.append(str(out))
            try:
                if browser:
                    browser.close()
            except Exception:
                pass
            return str(out)

        page = browser.new_page()
        page.expose_function("_saveCredentials", save_credentials)
        page.set_content(html)

        print("Browser opened — paste credentials and click Save.", file=sys.stderr)
        print(f"Output file: {out}", file=sys.stderr)
        try:
            page.wait_for_event("close")
        except Exception:
            pass
        finally:
            try:
                browser.close()
            except Exception:
                pass

    if saved:
        print(saved[0])
        return 0
    print("Window closed without save.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
