"""Tests for GitHub PR search query construction."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from stampli_jira_resolver.github_prs import search_related_prs


def test_search_related_prs_uses_repo_flag():
    """Ensure gh is invoked with --repo, not repo: in the query string."""
    captured: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        captured.append(list(cmd))
        m = MagicMock()
        m.returncode = 0
        m.stdout = "2.0.0" if cmd[:2] == ["gh", "--version"] else "[]"
        return m

    with patch("stampli_jira_resolver.github_prs.subprocess.run", side_effect=fake_run):
        search_related_prs(
            "DEV-1",
            "[SUP][Sage Intacct][Export] - STAMPLI_LINK test",
            repos=["Stampli/core"],
            limit=5,
            use_gh_cli_token=False,
        )

    search_cmd = next(c for c in captured if len(c) > 2 and c[1] == "search")
    assert "--repo" in search_cmd
    assert search_cmd[search_cmd.index("--repo") + 1] == "Stampli/core"
    assert "repo:Stampli/core" not in " ".join(search_cmd)
