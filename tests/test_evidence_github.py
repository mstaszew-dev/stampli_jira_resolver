"""Evidence + GitHub PR context."""

from __future__ import annotations

from stampli_jira_resolver.models import Evidence


def test_evidence_summary_includes_related_pull_requests():
    e = Evidence("DEV-80477")
    e.related_pull_requests = [
        {
            "url": "https://github.com/Stampli/core/pull/3431",
            "title": "Fix STAMPLI_LINK detection",
            "state": "MERGED",
            "number": 3431,
        }
    ]
    s = e.summary()
    assert "Related GitHub PRs" in s
    assert "github.com/Stampli/core/pull/3431" in s
