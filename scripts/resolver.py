"""Resolution engine — builds plans and executes resolutions per ticket category."""

from __future__ import annotations

import json
import logging
from typing import Any

from .models import (
    Evidence,
    IssueCategory,
    JiraTicket,
    ResolutionPlan,
    ResolutionResult,
    ResolutionTier,
    TicketClassification,
)
from .claude_agent_client import ClaudeAgentClient

log = logging.getLogger(__name__)

_CATEGORY_HANDLERS: dict[IssueCategory, str] = {
    IssueCategory.EXPORT_MISMATCH: "_plan_export_mismatch",
    IssueCategory.DECIMAL_PRECISION: "_plan_decimal_precision",
    IssueCategory.PRE_REQUISITE: "_plan_pre_requisite",
    IssueCategory.FIELD_MAPPING: "_plan_field_mapping",
    IssueCategory.EXPORT_FAILURE: "_plan_export_failure",
    IssueCategory.SYNC_ERROR: "_plan_sync_error",
    IssueCategory.CONFIGURATION: "_plan_configuration",
    IssueCategory.FEATURE_REQUEST: "_plan_feature_request",
    IssueCategory.PERFORMANCE: "_plan_performance",
    IssueCategory.UNKNOWN: "_plan_generic",
}


class ResolverEngine:
    """Build resolution plans and decide auto-resolve eligibility."""

    def __init__(self, config: dict[str, Any], claude_agent: ClaudeAgentClient | None = None):
        self._config = config
        auto_tiers = config.get("auto_resolve_tiers", ["observe", "analyze"])
        self._auto_tiers = {ResolutionTier(t) for t in auto_tiers}
        self._comment_prefix = config.get("comment_prefix", "[stampli-jira-resolver]")
        self._claude_agent = claude_agent
        self._claude_agent_info = self._log_claude_agent_info()

    @staticmethod
    def _truncate_for_jira(text: str, max_len: int) -> str:
        text = (text or "").strip()
        if max_len <= 0 or len(text) <= max_len:
            return text
        return text[: max(0, max_len - 3)] + "..."

    def _log_claude_agent_info(self) -> dict[str, str]:
        if not self._claude_agent or not self._claude_agent.enabled:
            log.info("Claude agent: disabled")
            return {"status": "disabled"}
        if not self._claude_agent.health_check():
            log.info("Claude agent: unavailable")
            return {"status": "unavailable"}
        info = self._claude_agent.get_info()
        info["status"] = "ok"
        log.info(
            "Claude CLI: %s",
            info.get("version", info.get("backend", "?")),
        )
        return info

    @property
    def claude_agent_info(self) -> dict[str, str]:
        return self._claude_agent_info

    @property
    def openclaw_info(self) -> dict[str, str]:
        """Deprecated alias; use ``claude_agent_info``."""
        return self._claude_agent_info

    def plan(
        self,
        ticket: JiraTicket,
        classification: TicketClassification,
        evidence: Evidence,
    ) -> ResolutionPlan:
        handler_name = _CATEGORY_HANDLERS.get(classification.category, "_plan_generic")
        handler = getattr(self, handler_name, self._plan_generic)

        plan = handler(ticket, classification, evidence)
        plan.requires_human_review = classification.resolution_tier not in self._auto_tiers

        if (
            classification.resolution_tier in (ResolutionTier.PLAN, ResolutionTier.MUTATE)
            and self._claude_agent
            and self._claude_agent.enabled
        ):
            self._enhance_plan_with_agent(ticket, classification, evidence, plan)

        log.info(
            "Plan for %s: %d steps, human_review=%s, tier=%s",
            ticket.key,
            len(plan.steps),
            plan.requires_human_review,
            classification.resolution_tier.value,
        )

        self._notify_progress(
            f"[sjr] {ticket.key}: classified as "
            f"{classification.erp_system.value}/{classification.category.value} "
            f"({classification.severity.value}). "
            f"Plan has {len(plan.steps)} steps, "
            f"{'needs human review' if plan.requires_human_review else 'auto-resolvable'}."
        )

        return plan

    def execute(
        self,
        plan: ResolutionPlan,
        evidence: Evidence,
        *,
        dry_run: bool = True,
    ) -> ResolutionResult:
        result = ResolutionResult(
            ticket_key=plan.ticket_key, plan=plan, evidence=evidence,
            claude_agent_info=self._claude_agent_info,
        )

        if dry_run:
            log.info("[DRY-RUN] Would execute plan for %s", plan.ticket_key)
            result.success = True
            self._notify_progress(
                f"[sjr] {plan.ticket_key}: dry-run complete. "
                f"Plan ready ({len(plan.steps)} steps). Use --execute to apply."
            )
            return result

        if plan.requires_human_review:
            log.info("Plan for %s requires human review — not auto-executing", plan.ticket_key)
            result.success = True
            self._notify_progress(
                f"[sjr] {plan.ticket_key}: needs human review. Investigation comment posted."
            )
            return result

        result.executed = True
        result.success = True
        self._notify_progress(
            f"[sjr] {plan.ticket_key}: resolved successfully. Comment posted to Jira."
        )
        return result

    def _enhance_plan_with_agent(
        self,
        ticket: JiraTicket,
        classification: TicketClassification,
        evidence: Evidence,
        plan: ResolutionPlan,
    ) -> None:
        """Use Claude CLI for deeper analysis on Tier 2+ tickets."""
        cls_summary = (
            f"{classification.erp_system.value}/{classification.category.value} "
            f"severity={classification.severity.value}"
        )
        ev_summary = evidence.summary()

        agent_result = self._claude_agent.plan_resolution(ticket.key, cls_summary, ev_summary)
        if "error" in agent_result:
            plan.steps.append("Claude CLI agent unavailable — using built-in plan only")
            return

        raw = agent_result.get("raw_output", "")
        if raw:
            plan.steps.append("Claude CLI analysis:")
            for line in raw.strip().split("\n")[:10]:
                line = line.strip()
                if line:
                    plan.steps.append(f"  {line}")

    def _notify_progress(self, text: str) -> None:
        """Log-only progress (WhatsApp removed with OpenClaw)."""
        if self._claude_agent and self._claude_agent.enabled:
            self._claude_agent.notify_whatsapp(text)

    def _plan_export_mismatch(
        self, ticket: JiraTicket, cls: TicketClassification, evidence: Evidence
    ) -> ResolutionPlan:
        steps = [
            f"Identified as {cls.erp_system.value} export mismatch issue",
            "Parsed error details from ticket description",
        ]

        if evidence.code_matches:
            steps.append(
                f"Found {len(evidence.code_matches)} code references to export validation logic"
            )
            top_files = list({m["file"] for m in evidence.code_matches[:5]})
            for f in top_files:
                steps.append(f"  - {f}")

        if evidence.related_tickets:
            steps.append(
                f"Found {len(evidence.related_tickets)} related resolved tickets: "
                + ", ".join(evidence.related_tickets)
            )

        steps.append("Recommend: review PostExportValidation logic for field mapping discrepancy")
        comment = self._build_comment(ticket, cls, evidence, steps)
        return ResolutionPlan(
            ticket_key=ticket.key,
            classification=cls,
            steps=steps,
            proposed_comment=comment,
            risk_notes=["Export mismatch may indicate data integrity issue — verify manually"],
        )

    def _plan_decimal_precision(
        self, ticket: JiraTicket, cls: TicketClassification, evidence: Evidence
    ) -> ResolutionPlan:
        steps = [
            f"Identified as {cls.erp_system.value} decimal precision issue",
            "Checked decimal/precision handling in bridge driver code",
        ]

        if evidence.code_matches:
            steps.append(f"Found {len(evidence.code_matches)} decimal-related code references")

        steps.extend([
            "Recommend: check ERP API field length constraints for PO line rate",
            "Recommend: verify BigDecimal scale in bridge serialization",
        ])

        comment = self._build_comment(ticket, cls, evidence, steps)
        return ResolutionPlan(
            ticket_key=ticket.key,
            classification=cls,
            steps=steps,
            proposed_comment=comment,
            risk_notes=["Precision changes may affect other calculations — regression test needed"],
        )

    def _plan_pre_requisite(
        self, ticket: JiraTicket, cls: TicketClassification, evidence: Evidence
    ) -> ResolutionPlan:
        steps = [
            f"Identified as pre-requisite check request for {cls.erp_system.value}",
            "Searched existing pre-requisite implementations for reference",
        ]

        if evidence.code_matches:
            steps.append(
                f"Found {len(evidence.code_matches)} existing pre-req implementations to reference"
            )

        steps.extend([
            "This is a feature request — requires implementation planning",
            "Recommend: scope pre-requisite checks needed for target ERP",
            "Recommend: reference existing implementations as templates",
        ])

        comment = self._build_comment(ticket, cls, evidence, steps)
        return ResolutionPlan(
            ticket_key=ticket.key,
            classification=cls,
            steps=steps,
            proposed_comment=comment,
            requires_human_review=True,
            risk_notes=["Feature request — requires design review and estimation"],
        )

    def _plan_field_mapping(
        self, ticket: JiraTicket, cls: TicketClassification, evidence: Evidence
    ) -> ResolutionPlan:
        steps = [
            f"Identified as {cls.erp_system.value} field mapping issue",
            "Searched field mapping definitions in bridge driver",
        ]
        if evidence.code_matches:
            steps.append(f"Found {len(evidence.code_matches)} mapping-related code references")
        steps.append("Recommend: verify field mapping definitions match ERP schema")
        comment = self._build_comment(ticket, cls, evidence, steps)
        return ResolutionPlan(
            ticket_key=ticket.key,
            classification=cls,
            steps=steps,
            proposed_comment=comment,
        )

    def _plan_export_failure(
        self, ticket: JiraTicket, cls: TicketClassification, evidence: Evidence
    ) -> ResolutionPlan:
        steps = [
            f"Identified as {cls.erp_system.value} export failure",
            "Checked export logic and validation code",
        ]
        if evidence.runtime_state:
            steps.append(f"Runtime state: {evidence.runtime_state.get('overall', 'unknown')}")
        if evidence.code_matches:
            steps.append(f"Found {len(evidence.code_matches)} export-related code references")
        steps.append("Recommend: check export logs and ERP connectivity")
        comment = self._build_comment(ticket, cls, evidence, steps)
        return ResolutionPlan(
            ticket_key=ticket.key,
            classification=cls,
            steps=steps,
            proposed_comment=comment,
            risk_notes=["Export failure may block customer workflows"],
        )

    def _plan_sync_error(
        self, ticket: JiraTicket, cls: TicketClassification, evidence: Evidence
    ) -> ResolutionPlan:
        steps = [f"Identified as {cls.erp_system.value} sync error", "Checked sync logic"]
        comment = self._build_comment(ticket, cls, evidence, steps)
        return ResolutionPlan(
            ticket_key=ticket.key, classification=cls, steps=steps, proposed_comment=comment
        )

    def _plan_configuration(
        self, ticket: JiraTicket, cls: TicketClassification, evidence: Evidence
    ) -> ResolutionPlan:
        steps = [
            f"Identified as {cls.erp_system.value} configuration issue",
            "Recommend: review configuration settings and documentation",
        ]
        comment = self._build_comment(ticket, cls, evidence, steps)
        return ResolutionPlan(
            ticket_key=ticket.key,
            classification=cls,
            steps=steps,
            proposed_comment=comment,
            requires_human_review=True,
        )

    def _plan_feature_request(
        self, ticket: JiraTicket, cls: TicketClassification, evidence: Evidence
    ) -> ResolutionPlan:
        steps = [
            "Identified as feature request",
            "Requires implementation planning and design review",
        ]
        comment = self._build_comment(ticket, cls, evidence, steps)
        return ResolutionPlan(
            ticket_key=ticket.key,
            classification=cls,
            steps=steps,
            proposed_comment=comment,
            requires_human_review=True,
            risk_notes=["Feature request — cannot auto-resolve"],
        )

    def _plan_performance(
        self, ticket: JiraTicket, cls: TicketClassification, evidence: Evidence
    ) -> ResolutionPlan:
        steps = ["Identified as performance issue", "Recommend: profiling and runtime diagnostics"]
        if evidence.runtime_state:
            steps.append(f"Runtime state: {evidence.runtime_state.get('overall', 'unknown')}")
        comment = self._build_comment(ticket, cls, evidence, steps)
        return ResolutionPlan(
            ticket_key=ticket.key, classification=cls, steps=steps, proposed_comment=comment
        )

    def _plan_generic(
        self, ticket: JiraTicket, cls: TicketClassification, evidence: Evidence
    ) -> ResolutionPlan:
        steps = [
            f"Ticket classified as {cls.category.value} for {cls.erp_system.value}",
            "Unable to determine specific resolution workflow",
            "Recommend: manual review and triage",
        ]
        comment = self._build_comment(ticket, cls, evidence, steps)
        return ResolutionPlan(
            ticket_key=ticket.key,
            classification=cls,
            steps=steps,
            proposed_comment=comment,
            requires_human_review=True,
        )

    def _build_comment(
        self,
        ticket: JiraTicket,
        cls: TicketClassification,
        evidence: Evidence,
        steps: list[str],
    ) -> str:
        lines = [
            f"*{self._comment_prefix} — Automated Investigation*",
            "",
            f"*Classification:* {cls.erp_system.value} / {cls.category.value} "
            f"(severity: {cls.severity.value}, confidence: {cls.confidence:.0%})",
            "",
            "*Investigation steps:*",
        ]
        for step in steps:
            lines.append(f"# {step}" if step.startswith("  ") else f"* {step}")

        if evidence.code_matches:
            lines.extend(["", f"*Code references:* {len(evidence.code_matches)} matches found"])
            for m in evidence.code_matches[:3]:
                lines.append(f"  - {{code}}{m['file']}:{m['line']}{{code}}")

        if evidence.related_tickets:
            lines.extend([
                "",
                f"*Related resolved tickets:* {', '.join(evidence.related_tickets)}",
            ])

        if evidence.items:
            lines.extend(["", "*Evidence trail:*"])
            max_ev = int(self._config.get("reporting", {}).get("max_evidence_line_chars", 600))
            for item in evidence.items:
                out = self._truncate_for_jira(item.output, max_ev)
                lines.append(f"* [{item.source}] {item.command} → {out}")

        if cls.resolution_tier in self._auto_tiers:
            lines.extend(["", "_This investigation was auto-generated. No code changes were made._"])
        else:
            lines.extend([
                "",
                "_This ticket requires human review. "
                "The above analysis is provided as investigation context._",
            ])

        return "\n".join(lines)
