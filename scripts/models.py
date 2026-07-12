"""Data models for ticket classification, evidence, and resolution."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

class ERPSystem(enum.Enum):
    GP = "GP"
    INTACCT = "INTACCT"
    QBD = "QBD"
    SAP = "SAP"
    NETSUITE = "NETSUITE"
    BRIDGE = "BRIDGE"
    XERO = "XERO"
    GENERIC = "GENERIC"


class IssueCategory(enum.Enum):
    EXPORT_MISMATCH = "EXPORT_MISMATCH"
    DECIMAL_PRECISION = "DECIMAL_PRECISION"
    PRE_REQUISITE = "PRE_REQUISITE"
    FIELD_MAPPING = "FIELD_MAPPING"
    EXPORT_FAILURE = "EXPORT_FAILURE"
    SYNC_ERROR = "SYNC_ERROR"
    CONFIGURATION = "CONFIGURATION"
    FEATURE_REQUEST = "FEATURE_REQUEST"
    PERFORMANCE = "PERFORMANCE"
    UNKNOWN = "UNKNOWN"


class Severity(enum.Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ResolutionTier(enum.Enum):
    OBSERVE = "observe"
    ANALYZE = "analyze"
    PLAN = "plan"
    MUTATE = "mutate"


@dataclass
class JiraTicket:
    key: str
    summary: str
    description: str
    status: str
    priority: str
    issue_type: str
    assignee: str
    reporter: str
    labels: list[str] = field(default_factory=list)
    components: list[str] = field(default_factory=list)
    created: str = ""
    updated: str = ""
    comments: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_jira_response(cls, data: dict[str, Any]) -> JiraTicket:
        fields = data.get("fields", {})
        assignee = fields.get("assignee") or {}
        reporter = fields.get("reporter") or {}
        priority = fields.get("priority") or {}
        status = fields.get("status") or {}
        issuetype = fields.get("issuetype") or {}
        comments_data = (fields.get("comment") or {}).get("comments", [])

        return cls(
            key=data["key"],
            summary=fields.get("summary", ""),
            description=fields.get("description") or "",
            status=status.get("name", ""),
            priority=priority.get("name", ""),
            issue_type=issuetype.get("name", ""),
            assignee=assignee.get("emailAddress", ""),
            reporter=reporter.get("emailAddress", ""),
            labels=fields.get("labels", []),
            components=[c.get("name", "") for c in fields.get("components", [])],
            created=fields.get("created", ""),
            updated=fields.get("updated", ""),
            comments=[
                {
                    "author": (c.get("author") or {}).get("emailAddress", ""),
                    "body": c.get("body", ""),
                    "created": c.get("created", ""),
                }
                for c in comments_data
            ],
            raw=data,
        )


@dataclass
class TicketClassification:
    erp_system: ERPSystem
    category: IssueCategory
    severity: Severity
    resolution_tier: ResolutionTier
    signals: list[str] = field(default_factory=list)
    confidence: float = 0.0

    @property
    def auto_resolvable(self) -> bool:
        return self.resolution_tier in (ResolutionTier.OBSERVE, ResolutionTier.ANALYZE)


@dataclass
class EvidenceItem:
    source: str
    command: str
    output: str
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class Evidence:
    ticket_key: str
    items: list[EvidenceItem] = field(default_factory=list)
    code_matches: list[dict[str, str]] = field(default_factory=list)
    related_tickets: list[str] = field(default_factory=list)
    runtime_state: dict[str, Any] = field(default_factory=dict)
    related_pull_requests: list[dict[str, Any]] = field(default_factory=list)

    def add(self, source: str, command: str, output: str) -> None:
        self.items.append(EvidenceItem(source=source, command=command, output=output))

    def summary(self) -> str:
        parts = [f"Evidence for {self.ticket_key}: {len(self.items)} items collected"]
        if self.code_matches:
            parts.append(f"  Code matches: {len(self.code_matches)}")
        if self.related_tickets:
            parts.append(f"  Related tickets: {', '.join(self.related_tickets)}")
        if self.related_pull_requests:
            parts.append("  Related GitHub PRs (use for code context):")
            for pr in self.related_pull_requests[:15]:
                u = pr.get("url") or ""
                t = pr.get("title") or ""
                st = pr.get("state") or ""
                parts.append(f"    - {u} — {t} ({st})")
        if self.runtime_state:
            parts.append(f"  Runtime state: {self.runtime_state.get('overall', 'unknown')}")
        return "\n".join(parts)


@dataclass
class ResolutionPlan:
    ticket_key: str
    classification: TicketClassification
    steps: list[str] = field(default_factory=list)
    proposed_comment: str = ""
    proposed_transition: str | None = None
    requires_human_review: bool = True
    risk_notes: list[str] = field(default_factory=list)


@dataclass
class ResolutionResult:
    ticket_key: str
    plan: ResolutionPlan
    executed: bool = False
    success: bool = False
    comment_posted: bool = False
    transitioned: bool = False
    error: str | None = None
    evidence: Evidence | None = None
    claude_agent_info: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "ticket_key": self.ticket_key,
            "executed": self.executed,
            "success": self.success,
            "comment_posted": self.comment_posted,
            "transitioned": self.transitioned,
            "error": self.error,
            "classification": {
                "erp": self.plan.classification.erp_system.value,
                "category": self.plan.classification.category.value,
                "severity": self.plan.classification.severity.value,
                "tier": self.plan.classification.resolution_tier.value,
                "auto_resolvable": self.plan.classification.auto_resolvable,
            },
            "plan_steps": self.plan.steps,
            "requires_human_review": self.plan.requires_human_review,
        }
        if self.claude_agent_info:
            d["claude"] = self.claude_agent_info
        return d
