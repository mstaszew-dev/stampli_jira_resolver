"""Configuration loader with env var substitution and validation."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml

from .credential_helpers import apply_jira_credentials

DEFAULT_CONFIG_DIR = Path.home() / ".stampli-jira-resolver"
DEFAULT_CONFIG_PATH = DEFAULT_CONFIG_DIR / "config.yaml"

_ENV_VAR_PATTERN = re.compile(r"\${(\w+)(?::([^}]*))?}")

DEFAULT_CONFIG: dict[str, Any] = {
    "jira": {
        "url": "https://stampli.atlassian.net",
        "email": "${JIRA_EMAIL}",
        "api_token": "${JIRA_API_TOKEN}",
        "projects": [{"key": "DEV"}, {"key": "SS20"}],
        "jql_filter": "assignee = currentUser() AND status != Done ORDER BY updated DESC",
        "max_results": 50,
    },
    "classifier": {
        "erp_prefixes": {
            "GP": ["[GP]", "Great Plains", "Microsoft GP", "Dynamics GP"],
            "INTACCT": ["[INTACCT]", "Sage Intacct", "Intacct"],
            "QBD": ["[QBD]", "QuickBooks Desktop", "QBD"],
            "SAP": ["[SAP]", "SAP B1", "SAP Business One"],
            "NETSUITE": ["[NETSUITE]", "NetSuite", "Oracle NetSuite"],
            "BRIDGE": ["[BRIDGE]", "bridge driver"],
            "XERO": ["[XERO]", "Xero"],
        },
        "category_patterns": {
            "EXPORT_MISMATCH": ["PostExportValidation", "mismatch", "amount differs"],
            "DECIMAL_PRECISION": ["decimal", "too many characters", "precision", "rate decimals"],
            "PRE_REQUISITE": ["CHECK PRE-REQUISITES", "pre-requisite", "prerequisite"],
            "FIELD_MAPPING": ["field mapping", "mapping error", "unmapped field"],
            "EXPORT_FAILURE": ["export error", "export failed", "export timeout"],
            "SYNC_ERROR": ["sync error", "sync failed", "out of sync"],
            "CONFIGURATION": ["config", "configuration error", "setup"],
            "FEATURE_REQUEST": ["feature request", "enhancement", "add support", "functionality add"],
            "PERFORMANCE": ["slow", "timeout", "performance", "latency"],
        },
        "severity_keywords": {
            "critical": ["blocking", "production down", "data loss", "urgent p1"],
            "high": ["recurring", "multiple customers", "export blocked"],
            "medium": ["workaround", "single customer"],
            "low": ["enhancement", "nice to have", "documentation"],
        },
    },
    "resolver": {
        "auto_resolve_tiers": ["observe", "analyze"],
        "plan_only_tiers": ["plan", "mutate"],
        "max_evidence_age_hours": 24,
    },
    "stampli": {
        "core_dirs": ["~/stampli/stampli1/core", "~/stampli/stampli5/core"],
        "default_runstate": "ENV1",
        "search_paths": ["~/stampli/stampli1", "~/stampli/stampli5"],
    },
    "logging": {
        "level": "INFO",
        "file": str(DEFAULT_CONFIG_DIR / "resolver.log"),
        "evidence_dir": str(DEFAULT_CONFIG_DIR / "evidence"),
        "max_log_size_mb": 50,
    },
    "reporting": {
        "comment_prefix": "[stampli-jira-resolver]",
        "include_evidence": True,
        "include_commands_run": True,
        "transition_on_resolve": False,
        "resolved_status": "Done",
    },
    "claude_agent": {
        "enabled": False,
        "timeout_seconds": 300,
        "shell": "/bin/zsh",
        "shell_flags": "-ilc",
        # Ensures `claude` alias expands; functions from ~/.zshrc load via login interactive zsh.
        "zsh_prelude": "setopt aliases 2>/dev/null; ",
    },
    "github": {
        "enabled": False,
        "repos": ["Stampli/core"],
        "pr_limit": 5,
        "use_gh_cli_token": True,
        "reference_urls": [],
    },
    "context_sources": {
        "cursor_archive": "",
        "dynamodb_mcp": "",
    },
}


def _substitute_env_vars(value: Any) -> Any:
    """Recursively substitute ${VAR} and ${VAR:default} in string values."""
    if isinstance(value, str):

        def _replace(match: re.Match) -> str:
            var_name = match.group(1)
            default = match.group(2)
            env_val = os.environ.get(var_name)
            if env_val is not None:
                return env_val
            if default is not None:
                return default
            return match.group(0)

        return _ENV_VAR_PATTERN.sub(_replace, value)
    if isinstance(value, dict):
        return {k: _substitute_env_vars(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute_env_vars(v) for v in value]
    return value


def _deep_merge(base: dict, override: dict) -> dict:
    """Merge override into base, preferring override values."""
    result = base.copy()
    for key, val in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(val, dict):
            result[key] = _deep_merge(result[key], val)
        else:
            result[key] = val
    return result


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load config from YAML file, merge with defaults, substitute env vars."""
    if config_path is None:
        config_path = DEFAULT_CONFIG_PATH

    config_path = Path(config_path).expanduser()
    user_config: dict[str, Any] = {}

    if config_path.exists():
        with open(config_path) as f:
            user_config = yaml.safe_load(f) or {}

    # Migrate legacy openclaw block → claude_agent
    if "openclaw" in user_config and "claude_agent" not in user_config:
        _oc = user_config.pop("openclaw", {}) or {}
        user_config["claude_agent"] = {
            "enabled": _oc.get("enabled", False),
            "timeout_seconds": _oc.get("timeout_seconds", 300),
            "shell": "/bin/zsh",
            "shell_flags": "-ilc",
        }

    merged = _deep_merge(DEFAULT_CONFIG, user_config)
    merged = _substitute_env_vars(merged)
    apply_jira_credentials(merged)
    return merged


def validate_config(config: dict[str, Any]) -> list[str]:
    """Return list of validation errors (empty = valid)."""
    errors: list[str] = []

    jira = config.get("jira", {})
    if not jira.get("url"):
        errors.append("jira.url is required")
    email = jira.get("email", "")
    if not email or email.startswith("${"):
        errors.append(
            "jira.email not resolved — set JIRA_EMAIL, jira.email in config, or "
            "~/.stampli-jira-resolver/playwright-credentials.json (see scripts/playwright_save_credentials.py)"
        )
    token = jira.get("api_token", "")
    if not token or token.startswith("${"):
        errors.append(
            "jira.api_token not resolved — set JIRA_API_TOKEN, JIRA_API_TOKEN_FILE, JIRA_API_TOKEN_CMD, "
            "or Playwright credentials JSON (jira_api_token)"
        )

    return errors


def ensure_dirs(config: dict[str, Any]) -> None:
    """Create necessary directories from config."""
    log_cfg = config.get("logging", {})
    for dir_key in ("evidence_dir",):
        dir_path = log_cfg.get(dir_key)
        if dir_path:
            Path(dir_path).expanduser().mkdir(parents=True, exist_ok=True)

    log_file = log_cfg.get("file")
    if log_file:
        Path(log_file).expanduser().parent.mkdir(parents=True, exist_ok=True)
