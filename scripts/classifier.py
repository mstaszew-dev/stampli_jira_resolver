"""Ticket classifier — assigns ERP system, issue category, severity, and resolution tier."""

from __future__ import annotations

import logging
import re
from typing import Any

from .models import (
    ERPSystem,
    IssueCategory,
    JiraTicket,
    ResolutionTier,
    Severity,
    TicketClassification,
)

log = logging.getLogger(__name__)

_CATEGORY_TO_DEFAULT_SEVERITY: dict[IssueCategory, Severity] = {
    IssueCategory.EXPORT_MISMATCH: Severity.HIGH,
    IssueCategory.DECIMAL_PRECISION: Severity.MEDIUM,
    IssueCategory.PRE_REQUISITE: Severity.LOW,
    IssueCategory.FIELD_MAPPING: Severity.MEDIUM,
    IssueCategory.EXPORT_FAILURE: Severity.HIGH,
    IssueCategory.SYNC_ERROR: Severity.HIGH,
    IssueCategory.CONFIGURATION: Severity.MEDIUM,
    IssueCategory.FEATURE_REQUEST: Severity.LOW,
    IssueCategory.PERFORMANCE: Severity.MEDIUM,
    IssueCategory.UNKNOWN: Severity.MEDIUM,
}

_CATEGORY_TO_TIER: dict[IssueCategory, ResolutionTier] = {
    IssueCategory.EXPORT_MISMATCH: ResolutionTier.ANALYZE,
    IssueCategory.DECIMAL_PRECISION: ResolutionTier.ANALYZE,
    IssueCategory.PRE_REQUISITE: ResolutionTier.PLAN,
    IssueCategory.FIELD_MAPPING: ResolutionTier.ANALYZE,
    IssueCategory.EXPORT_FAILURE: ResolutionTier.ANALYZE,
    IssueCategory.SYNC_ERROR: ResolutionTier.ANALYZE,
    IssueCategory.CONFIGURATION: ResolutionTier.PLAN,
    IssueCategory.FEATURE_REQUEST: ResolutionTier.PLAN,
    IssueCategory.PERFORMANCE: ResolutionTier.OBSERVE,
    IssueCategory.UNKNOWN: ResolutionTier.OBSERVE,
}


class TicketClassifier:
    """Classify tickets by ERP system, issue category, severity, and resolution tier."""

    def __init__(self, config: dict[str, Any]):
        self._erp_prefixes: dict[str, list[str]] = config.get("erp_prefixes", {})
        self._category_patterns: dict[str, list[str]] = config.get("category_patterns", {})
        self._severity_keywords: dict[str, list[str]] = config.get("severity_keywords", {})

    def classify(self, ticket: JiraTicket) -> TicketClassification:
        text = f"{ticket.summary} {ticket.description}".lower()
        signals: list[str] = []

        erp = self._detect_erp(ticket.summary, text, signals)
        category = self._detect_category(text, signals)
        severity = self._detect_severity(ticket, text, category, signals)
        tier = _CATEGORY_TO_TIER.get(category, ResolutionTier.OBSERVE)
        confidence = self._compute_confidence(signals, erp, category)

        classification = TicketClassification(
            erp_system=erp,
            category=category,
            severity=severity,
            resolution_tier=tier,
            signals=signals,
            confidence=confidence,
        )

        log.info(
            "Classified %s: erp=%s category=%s severity=%s tier=%s confidence=%.2f",
            ticket.key,
            erp.value,
            category.value,
            severity.value,
            tier.value,
            confidence,
        )
        return classification

    def _detect_erp(self, summary: str, text: str, signals: list[str]) -> ERPSystem:
        bracket_match = re.search(r"\[([A-Z]+)\]", summary)
        if bracket_match:
            tag = bracket_match.group(1)
            try:
                erp = ERPSystem(tag)
                signals.append(f"bracket_tag:{tag}")
                return erp
            except ValueError:
                pass

        for erp_name, prefixes in self._erp_prefixes.items():
            for prefix in prefixes:
                if prefix.lower() in text:
                    signals.append(f"erp_match:{prefix}")
                    try:
                        return ERPSystem(erp_name)
                    except ValueError:
                        pass

        return ERPSystem.GENERIC

    def _detect_category(self, text: str, signals: list[str]) -> IssueCategory:
        best_category = IssueCategory.UNKNOWN
        best_match_count = 0

        for cat_name, patterns in self._category_patterns.items():
            match_count = sum(1 for p in patterns if p.lower() in text)
            if match_count > best_match_count:
                best_match_count = match_count
                try:
                    best_category = IssueCategory(cat_name)
                    signals.append(f"category_match:{cat_name}(hits={match_count})")
                except ValueError:
                    pass

        return best_category

    def _detect_severity(
        self,
        ticket: JiraTicket,
        text: str,
        category: IssueCategory,
        signals: list[str],
    ) -> Severity:
        jira_priority_map = {
            "highest": Severity.CRITICAL,
            "high": Severity.HIGH,
            "medium": Severity.MEDIUM,
            "low": Severity.LOW,
            "lowest": Severity.LOW,
        }
        if ticket.priority:
            mapped = jira_priority_map.get(ticket.priority.lower())
            if mapped:
                signals.append(f"jira_priority:{ticket.priority}")
                return mapped

        for sev_name, keywords in self._severity_keywords.items():
            if any(kw.lower() in text for kw in keywords):
                signals.append(f"severity_keyword:{sev_name}")
                sev_map = {
                    "critical": Severity.CRITICAL,
                    "high": Severity.HIGH,
                    "medium": Severity.MEDIUM,
                    "low": Severity.LOW,
                }
                if sev_name in sev_map:
                    return sev_map[sev_name]

        return _CATEGORY_TO_DEFAULT_SEVERITY.get(category, Severity.MEDIUM)

    def _compute_confidence(
        self, signals: list[str], erp: ERPSystem, category: IssueCategory
    ) -> float:
        score = 0.3
        if erp != ERPSystem.GENERIC:
            score += 0.3
        if category != IssueCategory.UNKNOWN:
            score += 0.2
        signal_bonus = min(len(signals) * 0.05, 0.2)
        score += signal_bonus
        return min(score, 1.0)
