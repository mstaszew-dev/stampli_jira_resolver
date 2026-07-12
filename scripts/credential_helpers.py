"""Resolve Jira / GitHub credentials from env, files, shell commands, or Playwright-exported JSON."""

from __future__ import annotations

import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Resolved path + parsed JSON (from scripts/playwright_save_credentials.py or MCP export).
_pw_cache_path: str | None = None
_pw_cache_data: dict[str, str] | None = None


def clear_playwright_credentials_cache() -> None:
    """Test hook: reset cached Playwright JSON."""
    global _pw_cache_path, _pw_cache_data
    _pw_cache_path = None
    _pw_cache_data = None


def playwright_credentials_path() -> Path | None:
    """Path to JSON if set via env or default file exists."""
    for key in ("SJR_PLAYWRIGHT_CREDENTIALS_JSON", "PLAYWRIGHT_CREDENTIALS_FILE", "STAMPLI_PLAYWRIGHT_CREDENTIALS"):
        v = (os.environ.get(key) or "").strip()
        if v:
            return Path(v).expanduser()
    default = Path.home() / ".stampli-jira-resolver" / "playwright-credentials.json"
    if default.is_file():
        return default
    return None


def load_playwright_credentials() -> dict[str, str]:
    """
    Load credentials written by the Playwright helper (or any JSON with the same keys).

    Expected keys (all optional): jira_email, jira_api_token, github_token (or gh_token).
    """
    global _pw_cache_path, _pw_cache_data
    p = playwright_credentials_path()
    if p is None:
        return {}
    path_str = str(p.resolve())
    if _pw_cache_data is not None and _pw_cache_path == path_str:
        return _pw_cache_data
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        log.warning("Could not read Playwright credentials file %s: %s", p, e)
        _pw_cache_path = path_str
        _pw_cache_data = {}
        return {}
    if not isinstance(raw, dict):
        _pw_cache_path = path_str
        _pw_cache_data = {}
        return {}
    out: dict[str, str] = {}
    for k, v in raw.items():
        if isinstance(v, str) and v.strip():
            out[str(k)] = v.strip()
        elif isinstance(v, (int, float)) and k in ("jira_api_token",):
            out[str(k)] = str(v)
    _pw_cache_path = path_str
    _pw_cache_data = out
    log.debug("Loaded Playwright credentials from %s (keys: %s)", p, list(out.keys()))
    return out


def resolve_jira_email(config_email: str) -> str:
    """Prefer explicit config; fall back to JIRA_EMAIL, then Playwright JSON (jira_email)."""
    if config_email and not config_email.startswith("${"):
        return config_email
    v = (os.environ.get("JIRA_EMAIL") or "").strip()
    if v:
        return v
    pw = load_playwright_credentials()
    return (pw.get("jira_email") or "").strip()


def resolve_jira_api_token(config_token: str) -> str:
    """
    Resolve API token: config value, JIRA_API_TOKEN, ATLASSIAN_API_TOKEN,
    JIRA_API_TOKEN_FILE (path), JIRA_API_TOKEN_CMD (shell), or Playwright JSON
    (jira_api_token / atlassian_api_token).
    """
    if config_token and not config_token.startswith("${"):
        return config_token

    for env in ("JIRA_API_TOKEN", "ATLASSIAN_API_TOKEN"):
        v = (os.environ.get(env) or "").strip()
        if v:
            return v

    path = (os.environ.get("JIRA_API_TOKEN_FILE") or "").strip()
    if path:
        p = Path(path).expanduser()
        if p.is_file():
            text = p.read_text(encoding="utf-8").strip()
            if text:
                log.debug("Loaded Jira API token from %s", p)
                return text

    cmd = (os.environ.get("JIRA_API_TOKEN_CMD") or "").strip()
    if cmd:
        try:
            proc = subprocess.run(
                cmd,
                shell=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                log.debug("Loaded Jira API token from JIRA_API_TOKEN_CMD")
                return proc.stdout.strip()
            log.warning("JIRA_API_TOKEN_CMD failed: %s", proc.stderr[:200] if proc.stderr else proc.returncode)
        except (OSError, subprocess.TimeoutExpired) as e:
            log.warning("JIRA_API_TOKEN_CMD error: %s", e)

    pw = load_playwright_credentials()
    for key in ("jira_api_token", "atlassian_api_token", "ATLASSIAN_API_TOKEN"):
        t = (pw.get(key) or "").strip()
        if t:
            log.debug("Loaded Jira API token from Playwright credentials file")
            return t

    return config_token if config_token else ""


def github_env_with_cli_token(base: dict[str, str] | None = None) -> dict[str, str]:
    """Merge GH_TOKEN from Playwright JSON, then `gh auth token`, when not set."""
    env = dict(base or os.environ)
    if env.get("GH_TOKEN") or env.get("GITHUB_TOKEN"):
        return env
    pw = load_playwright_credentials()
    gh = (pw.get("github_token") or pw.get("gh_token") or "").strip()
    if gh:
        env = {**env, "GH_TOKEN": gh}
        log.debug("Using GitHub token from Playwright credentials file")
        return env
    try:
        proc = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            env = {**env, "GH_TOKEN": proc.stdout.strip()}
            log.debug("Using GitHub token from gh auth token")
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        log.debug("gh auth token unavailable: %s", e)
    return env


def apply_jira_credentials(config: dict[str, Any]) -> None:
    """Mutate config['jira'] with resolved email and api_token."""
    jira = config.setdefault("jira", {})
    jira["email"] = resolve_jira_email(str(jira.get("email") or ""))
    jira["api_token"] = resolve_jira_api_token(str(jira.get("api_token") or ""))
