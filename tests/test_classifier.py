"""Unit tests for the ticket classifier."""

from __future__ import annotations

import pytest

from stampli_jira_resolver.classifier import TicketClassifier
from stampli_jira_resolver.config import DEFAULT_CONFIG
from stampli_jira_resolver.models import (
    ERPSystem,
    IssueCategory,
    JiraTicket,
    ResolutionTier,
    Severity,
)


def _make_ticket(summary: str, description: str = "", priority: str = "") -> JiraTicket:
    return JiraTicket(
        key="TEST-1",
        summary=summary,
        description=description,
        status="Open",
        priority=priority,
        issue_type="Bug",
        assignee="test@stampli.com",
        reporter="reporter@stampli.com",
    )


@pytest.fixture()
def classifier() -> TicketClassifier:
    return TicketClassifier(DEFAULT_CONFIG["classifier"])


class TestERPDetection:
    def test_gp_prefix(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("[GP][PostExportValidation] Encountered a mismatch")
        cls = classifier.classify(ticket)
        assert cls.erp_system == ERPSystem.GP

    def test_intacct_prefix(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("[INTACCT] Export failed for customer")
        cls = classifier.classify(ticket)
        assert cls.erp_system == ERPSystem.INTACCT

    def test_bridge_prefix(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("[BRIDGE][CHECK PRE-REQUISITES] Add request for QBD and SAP")
        cls = classifier.classify(ticket)
        assert cls.erp_system == ERPSystem.BRIDGE

    def test_generic_fallback(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("Some unrelated ticket")
        cls = classifier.classify(ticket)
        assert cls.erp_system == ERPSystem.GENERIC


class TestCategoryDetection:
    def test_export_mismatch(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("[GP][PostExportValidation] Encountered a mismatch in amounts")
        cls = classifier.classify(ticket)
        assert cls.category == IssueCategory.EXPORT_MISMATCH

    def test_decimal_precision(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket(
            "[GP][PO line rate decimals] Customer receiving export error "
            "for PO line rate being too many characters"
        )
        cls = classifier.classify(ticket)
        assert cls.category == IssueCategory.DECIMAL_PRECISION

    def test_pre_requisite(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("[BRIDGE][CHECK PRE-REQUISITES] Functionality Add request for QBD")
        cls = classifier.classify(ticket)
        assert cls.category == IssueCategory.PRE_REQUISITE

    def test_feature_request(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("Feature request: add support for new ERP integration")
        cls = classifier.classify(ticket)
        assert cls.category == IssueCategory.FEATURE_REQUEST

    def test_unknown_fallback(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("Random ticket with no clear category")
        cls = classifier.classify(ticket)
        assert cls.category == IssueCategory.UNKNOWN


class TestSeverity:
    def test_jira_priority_high(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("[GP] Export issue", priority="High")
        cls = classifier.classify(ticket)
        assert cls.severity == Severity.HIGH

    def test_keyword_critical(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket(
            "[GP] Export issue", description="This is blocking production"
        )
        cls = classifier.classify(ticket)
        assert cls.severity == Severity.CRITICAL

    def test_default_for_feature_request(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("Feature request: add new widget")
        cls = classifier.classify(ticket)
        assert cls.severity == Severity.LOW


class TestResolutionTier:
    def test_export_mismatch_is_analyze(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("[GP][PostExportValidation] mismatch")
        cls = classifier.classify(ticket)
        assert cls.resolution_tier == ResolutionTier.ANALYZE
        assert cls.auto_resolvable is True

    def test_feature_request_is_plan(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("Feature request: add new feature")
        cls = classifier.classify(ticket)
        assert cls.resolution_tier == ResolutionTier.PLAN
        assert cls.auto_resolvable is False

    def test_pre_req_is_plan(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("[BRIDGE][CHECK PRE-REQUISITES] Add request")
        cls = classifier.classify(ticket)
        assert cls.resolution_tier == ResolutionTier.PLAN
        assert cls.auto_resolvable is False


class TestConfidence:
    def test_high_confidence_with_signals(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket(
            "[GP][PostExportValidation] Encountered a mismatch in amounts"
        )
        cls = classifier.classify(ticket)
        assert cls.confidence >= 0.7

    def test_low_confidence_generic(self, classifier: TicketClassifier) -> None:
        ticket = _make_ticket("Some random ticket")
        cls = classifier.classify(ticket)
        assert cls.confidence <= 0.5
