"""Jira Cloud REST API client for fetching and updating tickets."""

from __future__ import annotations

import logging
from typing import Any

from atlassian import Jira

from .models import JiraTicket

log = logging.getLogger(__name__)


class JiraClient:
    """Thin wrapper around Atlassian Jira API with dry-run support."""

    def __init__(self, url: str, email: str, api_token: str, *, dry_run: bool = True):
        self._url = url
        self._dry_run = dry_run
        self._jira = Jira(url=url, username=email, password=api_token, cloud=True)

    def fetch_tickets(self, jql: str, max_results: int = 50) -> list[JiraTicket]:
        """Fetch tickets matching JQL query."""
        log.info("Fetching tickets: jql=%r max_results=%d", jql, max_results)
        try:
            response = self._jira.jql(
                jql,
                limit=max_results,
                fields="summary,description,status,priority,issuetype,"
                "assignee,reporter,labels,components,created,updated,comment",
            )
        except Exception:
            log.exception("Jira API request failed")
            raise

        issues = response.get("issues", [])
        log.info("Fetched %d tickets", len(issues))
        return [JiraTicket.from_jira_response(issue) for issue in issues]

    def fetch_ticket(self, key: str) -> JiraTicket:
        """Fetch a single ticket by key."""
        log.info("Fetching ticket: %s", key)
        data = self._jira.issue(key)
        return JiraTicket.from_jira_response(data)

    def add_comment(self, key: str, body: str) -> bool:
        """Post a comment on a ticket. Respects dry-run mode."""
        if self._dry_run:
            log.info("[DRY-RUN] Would post comment to %s (%d chars)", key, len(body))
            return False

        log.info("Posting comment to %s (%d chars)", key, len(body))
        try:
            self._jira.issue_add_comment(key, body)
            log.info("Comment posted to %s", key)
            return True
        except Exception:
            log.exception("Failed to post comment to %s", key)
            return False

    def get_transitions(self, key: str) -> list[dict[str, Any]]:
        """Get available transitions for a ticket."""
        log.info("Fetching transitions for %s", key)
        try:
            transitions = self._jira.get_issue_transitions(key)
            return transitions
        except Exception:
            log.exception("Failed to get transitions for %s", key)
            return []

    def transition_ticket(self, key: str, destination_status_name: str) -> bool:
        """Move issue to a destination workflow status (e.g. "In Progress", "Done").

        Uses atlassian-python-api ``set_issue_status``, which matches transitions by
        **destination status name** (``transition['to']``), not the transition id.
        """
        if self._dry_run:
            log.info("[DRY-RUN] Would transition %s → status %r", key, destination_status_name)
            return False

        log.info("Transitioning %s → status %r", key, destination_status_name)
        try:
            self._jira.set_issue_status(key, destination_status_name)
            log.info("Transitioned %s", key)
            return True
        except Exception:
            log.exception("Failed to transition %s", key)
            return False

    def search_issues(self, jql: str, max_results: int = 10) -> list[dict[str, str]]:
        """Search for issues by JQL, returning lightweight summaries."""
        try:
            response = self._jira.jql(jql, limit=max_results, fields="summary,status")
            return [
                {
                    "key": issue["key"],
                    "summary": issue.get("fields", {}).get("summary", ""),
                    "status": (issue.get("fields", {}).get("status") or {}).get("name", ""),
                }
                for issue in response.get("issues", [])
            ]
        except Exception:
            log.exception("Jira search failed for jql=%r", jql)
            return []
