"""Reporter — posts investigation results back to Jira."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from .jira_client import JiraClient
from .models import Evidence, ResolutionPlan, ResolutionResult

log = logging.getLogger(__name__)


class Reporter:
    """Format and post resolution findings to Jira."""

    def __init__(self, jira_client: JiraClient, config: dict[str, Any]):
        self._jira = jira_client
        self._config = config
        self._evidence_dir = Path(
            config.get("logging", {}).get("evidence_dir", "~/.stampli-jira-resolver/evidence")
        ).expanduser()

    def report(
        self,
        plan: ResolutionPlan,
        result: ResolutionResult,
        *,
        dry_run: bool = True,
    ) -> ResolutionResult:
        self._save_evidence(result)

        if plan.proposed_comment:
            if dry_run:
                log.info(
                    "[DRY-RUN] Would post comment to %s:\n%s",
                    plan.ticket_key,
                    plan.proposed_comment[:200] + "...",
                )
            else:
                posted = self._jira.add_comment(plan.ticket_key, plan.proposed_comment)
                result.comment_posted = posted

        report_cfg = self._config.get("reporting", {})
        if (
            report_cfg.get("transition_on_resolve")
            and plan.proposed_transition
            and not plan.requires_human_review
        ):
            if dry_run:
                log.info(
                    "[DRY-RUN] Would transition %s to %s",
                    plan.ticket_key,
                    plan.proposed_transition,
                )
            else:
                transitioned = self._jira.transition_ticket(
                    plan.ticket_key, plan.proposed_transition
                )
                result.transitioned = transitioned

        return result

    def _save_evidence(self, result: ResolutionResult) -> None:
        """Persist evidence trail to disk for audit."""
        self._evidence_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        path = self._evidence_dir / f"{result.ticket_key}_{ts}.json"
        try:
            with open(path, "w") as f:
                json.dump(result.as_dict(), f, indent=2, default=str)
            log.info("Evidence saved to %s", path)
        except Exception:
            log.exception("Failed to save evidence to %s", path)

    def format_summary(self, results: list[ResolutionResult]) -> str:
        """Format a batch summary of all processed tickets."""
        lines = [
            f"Processed {len(results)} tickets at {datetime.utcnow().isoformat()}Z",
            "",
        ]
        for r in results:
            cls = r.plan.classification
            status = "OK" if r.success else "FAILED"
            action = "auto-commented" if r.comment_posted else "plan-only"
            if r.plan.requires_human_review:
                action = "needs-review"
            lines.append(
                f"  {r.ticket_key}: [{status}] "
                f"{cls.erp_system.value}/{cls.category.value} "
                f"({cls.severity.value}) → {action}"
            )

        if not results:
            lines.append("  (no tickets processed)")

        return "\n".join(lines)
