#!/usr/bin/env python3
"""
Use Playwright to open Jira/Atlassian and GitHub in a real browser. You log in (SSO/MFA ok).

After you create each token and click **Copy**, press Enter here — we read the **system clipboard**
(macOS `pbpaste`, Linux `xclip`/`wl-paste`, Windows PowerShell).

Writes: ~/.stampli-jira-resolver/playwright-credentials.json (mode 0600)

Install:
  pip install -e '.[playwright]' && playwright install chromium

Examples:
  python scripts/playwright_obtain_credentials.py
  python scripts/playwright_obtain_credentials.py --ticket DEV-80477 --run-sjr
  python scripts/playwright_obtain_credentials.py --ticket DEV-80477 --run-sjr --sjr-execute
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# Atlassian account / API tokens (log in in the browser when prompted).
ATLASSIAN_PROFILE = "https://id.atlassian.com/manage-profile/profile"
ATLASSIAN_API_TOKENS = "https://id.atlassian.com/manage-profile/security/api-tokens"
# Classic PAT (adjust scopes in UI); use fine-grained elsewhere if your org requires it.
GITHUB_NEW_CLASSIC_PAT = "https://github.com/settings/tokens/new"


def _default_out() -> Path:
    p = (os.environ.get("SJR_PLAYWRIGHT_CREDENTIALS_JSON") or "").strip()
    if p:
        return Path(p).expanduser()
    return Path.home() / ".stampli-jira-resolver" / "playwright-credentials.json"


def read_system_clipboard() -> str:
    """Best-effort cross-platform clipboard read (after user clicks Copy in the browser)."""
    if sys.platform == "darwin":
        try:
            r = subprocess.run(["pbpaste"], capture_output=True, text=True, check=False, timeout=5)
            return (r.stdout or "").strip()
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass
    if sys.platform.startswith("linux"):
        for cmd in (
            ["xclip", "-selection", "clipboard", "-o"],
            ["wl-paste"],
            ["xsel", "-b", "-o"],
        ):
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=5)
                if r.stdout and r.returncode == 0:
                    return r.stdout.strip()
            except (FileNotFoundError, subprocess.TimeoutExpired):
                continue
    if sys.platform == "win32":
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            return (r.stdout or "").strip()
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass
    return ""


def extract_github_token(text: str) -> str | None:
    """Classic `ghp_` or fine-grained `github_pat_` from clipboard or page text."""
    text = text.strip()
    if not text:
        return None
    m = re.search(r"\b(ghp_[A-Za-z0-9]{36,})\b", text)
    if m:
        return m.group(1)
    m = re.search(r"\b(github_pat_[A-Za-z0-9_]{20,})\b", text)
    if m:
        return m.group(1)
    return None


def extract_atlassian_api_token(text: str) -> str | None:
    """
    Atlassian API tokens are typically a single opaque string (often ~24+ chars).
    Prefer line that looks like a token over random long words on the page.
    """
    text = text.strip()
    if not text:
        return None
    # Single-token clipboard (most common after Copy)
    one = text.splitlines()
    if len(one) == 1:
        s = one[0].strip()
        if 20 <= len(s) <= 256 and re.match(r"^[A-Za-z0-9+/=_-]+$", s):
            return s
    # Embedded in page dump
    for pat in (
        r"\b([A-Za-z0-9]{24})\b",  # common Atlassian display length
        r"\b([A-Za-z0-9+/=_-]{20,256})\b",
    ):
        m = re.search(pat, text)
        if m:
            cand = m.group(1)
            if len(cand) >= 20:
                return cand
    return None


def extract_email_from_text(text: str) -> str | None:
    m = re.search(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", text)
    return m.group(0) if m else None


def prompt(msg: str) -> None:
    print(msg, file=sys.stderr)


def wait_enter(what: str) -> None:
    try:
        input(what)
    except EOFError:
        pass


def try_scrape_profile_email(page) -> str | None:
    try:
        body = page.evaluate("() => document.body && document.body.innerText || ''")
    except Exception:
        return None
    return extract_email_from_text(str(body))


def save_credentials(path: Path, data: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def run_sjr_pipeline(ticket: str, execute: bool, verbose: bool) -> int:
    """Run `sjr config`, then `sjr [--execute] run --ticket KEY`."""
    exe = sys.executable
    base = [exe, "-m", "stampli_jira_resolver.cli"]
    if verbose:
        base.append("--verbose")

    cfg_cmd = base + ["config"]
    prompt(f"Running: {' '.join(cfg_cmd)}")
    rc = subprocess.call(cfg_cmd)
    if rc != 0:
        return rc

    cmd = list(base)
    if execute:
        cmd.append("--execute")
    cmd.extend(["run", "--ticket", ticket])
    prompt(f"Running: {' '.join(cmd)}")
    return subprocess.call(cmd)


def main() -> int:
    ap = argparse.ArgumentParser(description="Obtain Jira + GitHub tokens via browser + clipboard.")
    ap.add_argument(
        "--ticket",
        default=os.environ.get("SJR_TICKET", "DEV-80477"),
        help="Jira key for optional --run-sjr (default: env SJR_TICKET or DEV-80477)",
    )
    ap.add_argument(
        "--run-sjr",
        action="store_true",
        help="After saving credentials, run: sjr run --ticket TICKET (pipeline)",
    )
    ap.add_argument(
        "--sjr-execute",
        action="store_true",
        help="With --run-sjr, pass --execute to sjr (mutations allowed)",
    )
    ap.add_argument("--skip-github", action="store_true", help="Only Jira/Atlassian steps")
    ap.add_argument("--verbose-sjr", action="store_true", help="Pass --verbose to sjr when using --run-sjr")
    ap.add_argument("--out", type=Path, default=None, help="Output JSON path (default: ~/.stampli-jira-resolver/...)")
    args = ap.parse_args()
    out = args.out or _default_out()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        prompt(
            "Install: pip install -e '.[playwright]' && playwright install chromium",
        )
        return 1

    jira_email = (os.environ.get("JIRA_EMAIL") or "").strip()
    jira_token = ""
    github_token = ""

    prompt("Launching Chromium — complete SSO/MFA in the browser when prompted.")
    prompt("")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()

        # 1) Profile: try to capture email from visible page text after login
        prompt(f"→ Opening profile (to detect email): {ATLASSIAN_PROFILE}")
        page.goto(ATLASSIAN_PROFILE, wait_until="domcontentloaded", timeout=120_000)
        prompt("Log in to Atlassian if asked. When your profile/email is visible, press Enter here.")
        wait_enter("")
        if not jira_email:
            jira_email = (try_scrape_profile_email(page) or "").strip()
        if not jira_email:
            try:
                jira_email = input("Enter your Jira/Atlassian account email: ").strip()
            except EOFError:
                pass
        if not jira_email:
            prompt("ERROR: Jira email is required (export JIRA_EMAIL or enter when prompted).")
            browser.close()
            return 1

        # 2) API token page
        prompt(f"→ Opening API tokens: {ATLASSIAN_API_TOKENS}")
        page.goto(ATLASSIAN_API_TOKENS, wait_until="domcontentloaded", timeout=120_000)
        prompt(
            "Create a new API token (label e.g. 'sjr'). When it is shown, click **Copy** "
            "next to the token, then press Enter here.",
        )
        wait_enter("")
        raw = read_system_clipboard()
        jira_token = extract_atlassian_api_token(raw) or ""
        if not jira_token:
            prompt("Could not parse Atlassian token from clipboard. Paste token now (single line):")
            try:
                jira_token = input().strip()
            except EOFError:
                jira_token = ""
        if not jira_token:
            prompt("ERROR: Jira API token missing.")
            browser.close()
            return 1

        if not args.skip_github:
            prompt(f"→ Opening GitHub new classic PAT: {GITHUB_NEW_CLASSIC_PAT}")
            page.goto(GITHUB_NEW_CLASSIC_PAT, wait_until="domcontentloaded", timeout=120_000)
            prompt(
                "Log in to GitHub if asked. Create a token with scopes you need for `gh` "
                "(e.g. repo, read:org). Click **Generate**, then **Copy**, then press Enter here.",
            )
            wait_enter("")
            raw = read_system_clipboard()
            github_token = extract_github_token(raw) or ""
            if not github_token:
                prompt("Could not parse GitHub token from clipboard. Paste PAT now (single line):")
                try:
                    line = input().strip()
                    github_token = extract_github_token(line) or line
                except EOFError:
                    github_token = ""

        browser.close()

    data = {
        "jira_email": jira_email,
        "jira_api_token": jira_token,
        "github_token": github_token,
    }
    save_credentials(out, data)
    prompt(f"Saved credentials to {out} (permissions 0600).")

    if args.run_sjr:
        rc = run_sjr_pipeline(args.ticket, execute=args.sjr_execute, verbose=args.verbose_sjr)
        return rc

    prompt(f"Next: sjr config && sjr run --ticket {args.ticket}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
