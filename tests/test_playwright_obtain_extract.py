"""Unit tests for token extraction helpers (scripts/playwright_obtain_credentials.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_obtain():
    path = Path(__file__).resolve().parents[1] / "scripts" / "playwright_obtain_credentials.py"
    spec = importlib.util.spec_from_file_location("playwright_obtain_credentials", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_extract_github_classic():
    m = _load_obtain()
    tok = "ghp_" + "a" * 36
    assert m.extract_github_token(f"prefix {tok} blah") == tok


def test_extract_github_fine_grained():
    m = _load_obtain()
    tok = "github_pat_" + "a" * 22
    assert m.extract_github_token(f"x {tok} y") == tok


def test_extract_atlassian_single_line():
    m = _load_obtain()
    tok = "A" * 24
    assert m.extract_atlassian_api_token(tok) == tok


def test_extract_email_from_text():
    m = _load_obtain()
    assert m.extract_email_from_text("Name user@company.com end") == "user@company.com"
