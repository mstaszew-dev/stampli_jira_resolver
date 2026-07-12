"""Tests for credential_helpers."""

from __future__ import annotations

import json

from stampli_jira_resolver.credential_helpers import (
    apply_jira_credentials,
    clear_playwright_credentials_cache,
    github_env_with_cli_token,
    resolve_jira_api_token,
    resolve_jira_email,
)


def test_resolve_jira_email_from_config():
    assert resolve_jira_email("a@b.com") == "a@b.com"


def test_resolve_jira_api_token_explicit():
    assert resolve_jira_api_token("secret") == "secret"


def test_apply_jira_credentials(monkeypatch):
    monkeypatch.setenv("JIRA_EMAIL", "u@x.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "tok")
    cfg = {"jira": {"email": "${JIRA_EMAIL}", "api_token": "${JIRA_API_TOKEN}"}}
    apply_jira_credentials(cfg)
    assert cfg["jira"]["email"] == "u@x.com"
    assert cfg["jira"]["api_token"] == "tok"


def test_github_env_with_cli_token_no_gh(monkeypatch):
    clear_playwright_credentials_cache()
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("SJR_PLAYWRIGHT_CREDENTIALS_JSON", raising=False)
    monkeypatch.delenv("PLAYWRIGHT_CREDENTIALS_FILE", raising=False)
    monkeypatch.delenv("STAMPLI_PLAYWRIGHT_CREDENTIALS", raising=False)
    monkeypatch.setattr(
        "stampli_jira_resolver.credential_helpers.playwright_credentials_path",
        lambda: None,
    )
    monkeypatch.setenv("PATH", "/nonexistent")
    env = github_env_with_cli_token({})
    assert "GH_TOKEN" not in env or env.get("GH_TOKEN") is None


def test_playwright_json_resolves_jira_and_github(tmp_path, monkeypatch):
    clear_playwright_credentials_cache()
    p = tmp_path / "playwright-credentials.json"
    p.write_text(
        json.dumps(
            {
                "jira_email": "pw@example.com",
                "jira_api_token": "jira-secret",
                "github_token": "gh-secret",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SJR_PLAYWRIGHT_CREDENTIALS_JSON", str(p))
    monkeypatch.delenv("JIRA_EMAIL", raising=False)
    monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
    monkeypatch.delenv("ATLASSIAN_API_TOKEN", raising=False)
    try:
        assert resolve_jira_email("") == "pw@example.com"
        assert resolve_jira_api_token("") == "jira-secret"
        env = github_env_with_cli_token({})
        assert env.get("GH_TOKEN") == "gh-secret"
    finally:
        clear_playwright_credentials_cache()


def test_playwright_atlassian_api_token_alias(tmp_path, monkeypatch):
    clear_playwright_credentials_cache()
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"atlassian_api_token": "alt"}), encoding="utf-8")
    monkeypatch.setenv("SJR_PLAYWRIGHT_CREDENTIALS_JSON", str(p))
    monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
    try:
        assert resolve_jira_api_token("") == "alt"
    finally:
        clear_playwright_credentials_cache()
