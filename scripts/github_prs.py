"""Find related GitHub PRs via gh CLI (optional)."""

from __future__ import annotations

import json
import logging
import re
import subprocess
from typing import Any

from .credential_helpers import github_env_with_cli_token

log = logging.getLogger(__name__)


def search_related_prs(
    ticket_key: str,
    summary: str,
    *,
    repos: list[str],
    limit: int = 5,
    use_gh_cli_token: bool = True,
) -> list[dict[str, Any]]:
    """Return PR metadata from `gh search prs` for ticket key and title tokens."""
    try:
        subprocess.run(["gh", "--version"], capture_output=True, timeout=5, check=False)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        log.debug("gh CLI not available; skipping GitHub PR search")
        return []

    # Search terms: ticket key + a few title words. Use `gh search prs --repo OWNER/NAME`
    # (do not use `repo:...` inside the query string — it can parse as one invalid repo name
    # when combined with spaces, e.g. repo:"Stampli/core DEV-80477 SUP ...").
    words = re.findall(r"[A-Za-z][A-Za-z0-9+_-]{2,}", summary)
    extra_words: list[str] = []
    for w in words:
        if w.isupper() and len(w) <= 4:
            continue  # drop [SUP], GP, etc.
        extra_words.append(w)
        if len(extra_words) >= 3:
            break
    extra = " ".join(extra_words)

    results: list[dict[str, Any]] = []
    for repo in repos:
        repo = repo.strip()
        if not repo or "/" not in repo:
            continue
        q = ticket_key.strip()
        if extra:
            q = f"{q} {extra}"
        try:
            env = github_env_with_cli_token() if use_gh_cli_token else None
            proc = subprocess.run(
                [
                    "gh",
                    "search",
                    "prs",
                    q,
                    "--repo",
                    repo,
                    "--limit",
                    str(limit),
                    "--json",
                    "number,title,url,state,repository",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                env=env,
            )
            if proc.returncode != 0:
                log.debug("gh search prs failed for %s: %s", repo, proc.stderr[:200])
                continue
            batch = json.loads(proc.stdout or "[]")
            if isinstance(batch, list):
                results.extend(batch)
        except (subprocess.TimeoutExpired, json.JSONDecodeError, FileNotFoundError) as e:
            log.debug("GitHub PR search error: %s", e)

    # Dedupe by URL
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for item in results:
        u = item.get("url") or ""
        if u and u not in seen:
            seen.add(u)
            unique.append(item)
    return unique[:limit]
