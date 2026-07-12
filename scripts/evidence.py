"""Evidence collector — gathers diagnostic data from multiple sources."""

from __future__ import annotations

import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Any

from .jira_client import JiraClient
from .models import (
    ERPSystem,
    Evidence,
    IssueCategory,
    JiraTicket,
    TicketClassification,
)
from .claude_agent_client import ClaudeAgentClient
from .github_prs import search_related_prs
from .stampli_integration import StampliIntegration

log = logging.getLogger(__name__)

_RG_TIMEOUT = 10


class EvidenceCollector:
    """Collect diagnostic evidence from Jira, codebase, runtime, and context sources."""

    def __init__(
        self,
        jira_client: JiraClient,
        stampli: StampliIntegration,
        config: dict[str, Any],
        claude_agent: ClaudeAgentClient | None = None,
    ):
        self._jira = jira_client
        self._stampli = stampli
        self._config = config
        self._claude_agent = claude_agent
        self._ctx_sources = config.get("context_sources", {})

    def collect(self, ticket: JiraTicket, classification: TicketClassification) -> Evidence:
        evidence = Evidence(ticket_key=ticket.key)

        self._collect_jira_context(ticket, classification, evidence)
        self._collect_code_evidence(ticket, classification, evidence)
        self._collect_runtime_evidence(evidence)
        self._collect_cursor_archive(ticket, classification, evidence)
        self._collect_github_prs(ticket, evidence)
        self._collect_dynamodb_context(ticket, classification, evidence)

        log.info(evidence.summary())
        return evidence

    def _collect_jira_context(
        self,
        ticket: JiraTicket,
        classification: TicketClassification,
        evidence: Evidence,
    ) -> None:
        if ticket.comments:
            evidence.add(
                source="jira_comments",
                command=f"Jira API: get comments for {ticket.key}",
                output=f"{len(ticket.comments)} comments found",
            )

        erp = classification.erp_system.value
        category = classification.category.value
        jql = (
            f'project in (DEV, SS20) AND summary ~ "{erp}" '
            f'AND summary ~ "{category}" AND status = Done '
            f"ORDER BY resolved DESC"
        )
        related = self._jira.search_issues(jql, max_results=5)
        if related:
            evidence.related_tickets = [r["key"] for r in related]
            evidence.add(
                source="jira_search",
                command=f"JQL: {jql}",
                output=f"Found {len(related)} related resolved tickets: "
                + ", ".join(r["key"] for r in related),
            )

    def _collect_code_evidence(
        self,
        ticket: JiraTicket,
        classification: TicketClassification,
        evidence: Evidence,
    ) -> None:
        erp = classification.erp_system
        category = classification.category

        if category in (IssueCategory.EXPORT_MISMATCH, IssueCategory.EXPORT_FAILURE):
            matches = self._stampli.search_export_logic(erp.value)
            if matches:
                evidence.code_matches.extend(matches)
                evidence.add(
                    source="codebase",
                    command=f"rg export logic for {erp.value}",
                    output=f"{len(matches)} matches in export logic",
                )

        if category == IssueCategory.FIELD_MAPPING:
            matches = self._stampli.search_field_mapping(erp.value)
            if matches:
                evidence.code_matches.extend(matches)
                evidence.add(
                    source="codebase",
                    command=f"rg field mapping for {erp.value}",
                    output=f"{len(matches)} matches in field mappings",
                )

        if category == IssueCategory.DECIMAL_PRECISION:
            matches = self._stampli.search_codebase(
                "decimal|precision|scale|BigDecimal",
                file_glob="*.java",
            )
            erp_matches = [m for m in matches if erp.value.lower() in m.get("file", "").lower()]
            all_matches = erp_matches or matches[:10]
            if all_matches:
                evidence.code_matches.extend(all_matches)
                evidence.add(
                    source="codebase",
                    command=f"rg decimal/precision for {erp.value}",
                    output=f"{len(all_matches)} matches for decimal handling",
                )

        if category == IssueCategory.PRE_REQUISITE:
            matches = self._stampli.search_codebase(
                "checkPreRequisites|pre.?requisite|PreRequisite"
            )
            if matches:
                evidence.code_matches.extend(matches)
                evidence.add(
                    source="codebase",
                    command="rg pre-requisite implementations",
                    output=f"{len(matches)} existing pre-requisite implementations",
                )

        if erp != ERPSystem.GENERIC and not evidence.code_matches:
            fallback = self._stampli.search_codebase(erp.value, file_glob="*.java")
            if fallback:
                evidence.code_matches.extend(fallback[:5])
                evidence.add(
                    source="codebase",
                    command=f"rg {erp.value} (fallback)",
                    output=f"{len(fallback)} general references to {erp.value}",
                )

    def _collect_runtime_evidence(self, evidence: Evidence) -> None:
        if not self._stampli.check_runtime_available():
            evidence.add(
                source="runtime",
                command="stampli --json version",
                output="stampli CLI not available — skipping runtime evidence",
            )
            return

        status = self._stampli.status()
        if "error" not in status:
            evidence.runtime_state = status
            evidence.add(
                source="runtime",
                command=f"stampli --json status {self._stampli._runstate} auto",
                output=f"Runtime state: {status.get('overall', status.get('state', 'unknown'))}",
            )
        else:
            evidence.add(
                source="runtime",
                command=f"stampli --json status {self._stampli._runstate} auto",
                output=f"Status check failed: {status.get('error', 'unknown')}",
            )

    def _collect_cursor_archive(
        self,
        ticket: JiraTicket,
        classification: TicketClassification,
        evidence: Evidence,
    ) -> None:
        """Search Cursor agent transcripts for prior decisions about this ticket/ERP."""
        archive_path = self._ctx_sources.get("cursor_archive", "")
        if not archive_path:
            return
        archive = Path(archive_path)
        if not archive.exists():
            return

        search_terms = [ticket.key]
        erp = classification.erp_system.value
        if erp != "GENERIC":
            search_terms.append(erp)

        for term in search_terms:
            try:
                result = subprocess.run(
                    ["rg", "-l", "-m", "3", "--no-heading", term, str(archive)],
                    capture_output=True, text=True, timeout=_RG_TIMEOUT,
                )
                if result.returncode == 0 and result.stdout.strip():
                    files = result.stdout.strip().split("\n")
                    evidence.add(
                        source="cursor_archive",
                        command=f"rg -l {term} agent-transcripts/",
                        output=f"Found {len(files)} prior conversations referencing '{term}'",
                    )
                    for fp in files[:2]:
                        ctx_result = subprocess.run(
                            ["rg", "-m", "3", "--no-heading", "-A", "2", term, fp],
                            capture_output=True, text=True, timeout=_RG_TIMEOUT,
                        )
                        if ctx_result.returncode == 0 and ctx_result.stdout.strip():
                            snippet = ctx_result.stdout.strip()[:500]
                            evidence.add(
                                source="cursor_archive",
                                command=f"rg {term} {Path(fp).name}",
                                output=snippet,
                            )
            except (subprocess.TimeoutExpired, FileNotFoundError):
                continue

    def _collect_github_prs(
        self,
        ticket: JiraTicket,
        evidence: Evidence,
    ) -> None:
        """Attach related GitHub PRs via ``gh search prs`` when enabled."""
        gh = self._config.get("github", {})
        if not gh.get("enabled", False):
            return
        repos = gh.get("repos", ["stampli/core"])
        limit = int(gh.get("pr_limit", 5))
        prs = search_related_prs(
            ticket.key,
            ticket.summary or "",
            repos=repos,
            limit=limit,
            use_gh_cli_token=bool(gh.get("use_gh_cli_token", True)),
        )
        merged: list[dict[str, Any]] = list(prs)
        for url in gh.get("reference_urls", []) or []:
            if isinstance(url, str) and url.strip():
                merged.append(
                    {
                        "url": url.strip(),
                        "title": "(manual reference)",
                        "state": "n/a",
                        "number": None,
                    }
                )
        evidence.related_pull_requests = merged
        if not merged:
            return
        lines = [
            f"#{p.get('number')} {p.get('title')} ({p.get('state')}) {p.get('url')}"
            for p in merged[: limit + 20]
        ]
        evidence.add(
            source="github_prs",
            command=f"gh search prs {ticket.key!r} --repo {repos[0]}",
            output="\n".join(lines) if lines else "(manual URLs only)",
        )

    def _collect_dynamodb_context(
        self,
        ticket: JiraTicket,
        classification: TicketClassification,
        evidence: Evidence,
    ) -> None:
        """Optional DynamoDB metadata: file cache, or Claude CLI (MCP only when configured there)."""
        erp = classification.erp_system.value
        search_term = erp if erp != "GENERIC" else ticket.key

        # 1) Optional file written by Cursor/MCP or another tool (no Claude MCP required).
        raw_path = (self._ctx_sources.get("dynamodb_context_file") or "").strip()
        if raw_path:
            p = Path(raw_path).expanduser()
            if p.is_file():
                try:
                    text = p.read_text(encoding="utf-8")[:4000]
                    evidence.add(
                        source="dynamodb_context_file",
                        command=str(p),
                        output=text[:1200],
                    )
                except OSError as e:
                    log.debug("DynamoDB context file unreadable: %s", e)
                return

        env_path = (os.environ.get("SJR_DYNAMODB_CONTEXT_JSON") or "").strip()
        if env_path:
            p = Path(env_path).expanduser()
            if p.is_file():
                try:
                    text = p.read_text(encoding="utf-8")[:4000]
                    evidence.add(
                        source="dynamodb_context_file",
                        command=str(p),
                        output=text[:1200],
                    )
                except OSError as e:
                    log.debug("SJR_DYNAMODB_CONTEXT_JSON unreadable: %s", e)
                return

        if (os.environ.get("SJR_SKIP_DYNAMODB_MCP") or "").lower() in ("1", "true", "yes"):
            log.debug("DynamoDB MCP skipped (SJR_SKIP_DYNAMODB_MCP)")
            return

        if not self._claude_agent or not self._claude_agent.enabled:
            return
        mcp_name = self._ctx_sources.get("dynamodb_mcp", "")
        if not mcp_name:
            return

        prompt = (
            f"Use the MCP tool '{mcp_name}' to search for context about '{search_term}'. "
            f"Call dynamodb_search_terms with query '{search_term}' and return any "
            f"matching metadata entries as JSON. Keep the response concise."
        )
        result = self._claude_agent.send_message(prompt)
        if result.get("error"):
            log.debug("DynamoDB context lookup skipped: %s", result.get("error"))
            return

        blob = json.dumps(result) if isinstance(result, dict) else str(result)
        raw_out = ""
        if isinstance(result, dict):
            raw_out = str(result.get("raw_output") or "")
        # Claude CLI often has no MCP tools; don't spam Jira with that prose.
        low = raw_out.lower()
        if len(raw_out) > 120 and any(
            x in low
            for x in (
                "no mcp",
                "no matching tools",
                "not available in my current environment",
            )
        ):
            evidence.add(
                source="dynamodb_mcp",
                command=f"dynamodb_search_terms('{search_term}')",
                output="(skipped: Claude CLI has no DynamoDB MCP — use Cursor, or set SJR_DYNAMODB_CONTEXT_JSON / context_sources.dynamodb_context_file)",
            )
            return

        evidence.add(
            source="dynamodb_mcp",
            command=f"dynamodb_search_terms('{search_term}')",
            output=blob[:800],
        )
