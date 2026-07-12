"""CLI entry point — click-based interface with subcommands."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any

import click

from . import __version__
from .classifier import TicketClassifier
from .config import ensure_dirs, load_config, validate_config
from .evidence import EvidenceCollector
from .jira_client import JiraClient
from .models import JiraTicket, ResolutionResult
from .claude_agent_client import ClaudeAgentClient
from .reporter import Reporter
from .resolver import ResolverEngine
from .stampli_integration import StampliIntegration


def _setup_logging(config: dict[str, Any], verbose: bool) -> None:
    level = logging.DEBUG if verbose else getattr(logging, config["logging"]["level"], logging.INFO)
    log_file = Path(config["logging"]["file"]).expanduser()
    log_file.parent.mkdir(parents=True, exist_ok=True)

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    try:
        handlers.append(logging.FileHandler(str(log_file)))
    except OSError:
        pass

    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        handlers=handlers,
    )


def _build_components(
    config: dict[str, Any], dry_run: bool
) -> tuple[JiraClient, TicketClassifier, EvidenceCollector, ResolverEngine, Reporter]:
    jira = JiraClient(
        url=config["jira"]["url"],
        email=config["jira"]["email"],
        api_token=config["jira"]["api_token"],
        dry_run=dry_run,
    )
    claude_agent = ClaudeAgentClient(config.get("claude_agent", {}))
    classifier = TicketClassifier(config["classifier"])
    stampli = StampliIntegration(config["stampli"], claude_agent=claude_agent)
    evidence_collector = EvidenceCollector(jira, stampli, config, claude_agent=claude_agent)
    resolver = ResolverEngine(
        {**config["resolver"], **config.get("reporting", {})},
        claude_agent=claude_agent,
    )
    reporter = Reporter(jira, config)
    return jira, classifier, evidence_collector, resolver, reporter


class Context:
    def __init__(self, config: dict[str, Any], dry_run: bool, as_json: bool):
        self.config = config
        self.dry_run = dry_run
        self.as_json = as_json


pass_ctx = click.make_pass_decorator(Context)


@click.group()
@click.option("--config", "config_path", default=None, help="Path to config file")
@click.option("--dry-run/--execute", default=True, help="Prevent/allow mutations (default: dry-run)")
@click.option("--verbose", is_flag=True, help="Enable debug logging")
@click.option("--json", "as_json", is_flag=True, help="Output results as JSON")
@click.version_option(__version__, prog_name="stampli-jira-resolver")
@click.pass_context
def cli(ctx: click.Context, config_path: str | None, dry_run: bool, verbose: bool, as_json: bool) -> None:
    """stampli-jira-resolver — automatic Jira ticket triage and resolution."""
    config = load_config(config_path)
    _setup_logging(config, verbose)
    ensure_dirs(config)
    ctx.obj = Context(config=config, dry_run=dry_run, as_json=as_json)


@cli.command()
@pass_ctx
def config(ctx: Context) -> None:
    """Validate and display active configuration."""
    errors = validate_config(ctx.config)
    if errors:
        for e in errors:
            click.echo(f"  ERROR: {e}", err=True)
        raise SystemExit(1)

    if ctx.as_json:
        safe = {k: v for k, v in ctx.config.items() if k != "jira"}
        safe["jira"] = {
            k: ("***" if k == "api_token" else v) for k, v in ctx.config["jira"].items()
        }
        click.echo(json.dumps(safe, indent=2))
    else:
        click.echo("Configuration valid.")
        click.echo(f"  Jira URL:    {ctx.config['jira']['url']}")
        click.echo(f"  Jira email:  {ctx.config['jira']['email']}")
        click.echo(f"  Projects:    {[p['key'] for p in ctx.config['jira']['projects']]}")
        click.echo(f"  Dry-run:     {ctx.dry_run}")


@cli.command()
@click.option("--jql", default=None, help="Custom JQL filter (overrides config)")
@click.option("--limit", default=None, type=int, help="Max tickets to fetch")
@pass_ctx
def fetch(ctx: Context, jql: str | None, limit: int | None) -> None:
    """Pull assigned tickets from Jira."""
    jira, *_ = _build_components(ctx.config, ctx.dry_run)

    query = jql or ctx.config["jira"]["jql_filter"]
    max_results = limit or ctx.config["jira"]["max_results"]

    tickets = jira.fetch_tickets(query, max_results=max_results)

    if ctx.as_json:
        click.echo(json.dumps([_ticket_summary(t) for t in tickets], indent=2))
    else:
        click.echo(f"Fetched {len(tickets)} tickets:")
        for t in tickets:
            click.echo(f"  {t.key}: [{t.status}] {t.summary[:80]}")


@cli.command()
@click.argument("ticket_key")
@pass_ctx
def classify(ctx: Context, ticket_key: str) -> None:
    """Classify a ticket by ERP system and issue type."""
    jira, classifier, *_ = _build_components(ctx.config, ctx.dry_run)
    ticket = jira.fetch_ticket(ticket_key)
    classification = classifier.classify(ticket)

    if ctx.as_json:
        click.echo(json.dumps({
            "ticket": _ticket_summary(ticket),
            "classification": {
                "erp_system": classification.erp_system.value,
                "category": classification.category.value,
                "severity": classification.severity.value,
                "resolution_tier": classification.resolution_tier.value,
                "auto_resolvable": classification.auto_resolvable,
                "confidence": classification.confidence,
                "signals": classification.signals,
            },
        }, indent=2))
    else:
        click.echo(f"Ticket:      {ticket.key} — {ticket.summary[:60]}")
        click.echo(f"ERP System:  {classification.erp_system.value}")
        click.echo(f"Category:    {classification.category.value}")
        click.echo(f"Severity:    {classification.severity.value}")
        click.echo(f"Tier:        {classification.resolution_tier.value}")
        click.echo(f"Auto-resolve: {classification.auto_resolvable}")
        click.echo(f"Confidence:  {classification.confidence:.0%}")
        click.echo(f"Signals:     {', '.join(classification.signals)}")


@cli.command()
@click.argument("ticket_key")
@pass_ctx
def investigate(ctx: Context, ticket_key: str) -> None:
    """Run diagnostics and collect evidence for a ticket."""
    jira, classifier, evidence_collector, resolver, _ = _build_components(ctx.config, ctx.dry_run)
    if not ctx.as_json:
        ca = resolver.claude_agent_info
        if ca.get("status") == "ok":
            click.echo(f"Claude CLI: {ca.get('version', ca.get('backend', '?'))}")
        else:
            click.echo(f"Claude agent: {ca.get('status', 'unknown')}")
    ticket = jira.fetch_ticket(ticket_key)
    classification = classifier.classify(ticket)
    evidence = evidence_collector.collect(ticket, classification)

    if ctx.as_json:
        click.echo(json.dumps({
            "ticket": _ticket_summary(ticket),
            "classification": classification.erp_system.value + "/" + classification.category.value,
            "evidence_items": len(evidence.items),
            "code_matches": len(evidence.code_matches),
            "related_tickets": evidence.related_tickets,
            "evidence_trail": [
                {"source": e.source, "command": e.command, "output": e.output}
                for e in evidence.items
            ],
        }, indent=2))
    else:
        click.echo(evidence.summary())
        click.echo()
        for item in evidence.items:
            click.echo(f"  [{item.source}] {item.command}")
            click.echo(f"    → {item.output}")


@cli.command()
@click.argument("ticket_key")
@pass_ctx
def resolve(ctx: Context, ticket_key: str) -> None:
    """Attempt resolution for a ticket (dry-run by default)."""
    jira, classifier, evidence_collector, resolver, reporter = _build_components(
        ctx.config, ctx.dry_run
    )
    if not ctx.as_json:
        ca = resolver.claude_agent_info
        if ca.get("status") == "ok":
            click.echo(f"Claude CLI: {ca.get('version', ca.get('backend', '?'))}")
        else:
            click.echo(f"Claude agent: {ca.get('status', 'unknown')}")

    ticket = jira.fetch_ticket(ticket_key)
    classification = classifier.classify(ticket)
    evidence = evidence_collector.collect(ticket, classification)
    plan = resolver.plan(ticket, classification, evidence)
    result = resolver.execute(plan, evidence, dry_run=ctx.dry_run)
    result = reporter.report(plan, result, dry_run=ctx.dry_run)

    if ctx.as_json:
        click.echo(json.dumps(result.as_dict(), indent=2))
    else:
        click.echo(f"Resolution for {ticket_key}:")
        click.echo(f"  Status:     {'SUCCESS' if result.success else 'FAILED'}")
        click.echo(f"  Executed:   {result.executed}")
        click.echo(f"  Comment:    {'posted' if result.comment_posted else 'not posted'}")
        click.echo(f"  Transition: {'done' if result.transitioned else 'not done'}")
        click.echo(f"  Human review: {plan.requires_human_review}")
        if plan.risk_notes:
            click.echo(f"  Risk notes: {'; '.join(plan.risk_notes)}")
        click.echo()
        click.echo("Plan steps:")
        for step in plan.steps:
            click.echo(f"  • {step}")
        if ctx.dry_run:
            click.echo()
            click.echo("  (dry-run mode — use --execute to post to Jira)")


@cli.command()
@click.argument("ticket_key")
@pass_ctx
def report(ctx: Context, ticket_key: str) -> None:
    """Post investigation findings to Jira for a ticket."""
    jira, classifier, evidence_collector, resolver, reporter = _build_components(
        ctx.config, ctx.dry_run
    )
    ticket = jira.fetch_ticket(ticket_key)
    classification = classifier.classify(ticket)
    evidence = evidence_collector.collect(ticket, classification)
    plan = resolver.plan(ticket, classification, evidence)
    result = ResolutionResult(ticket_key=ticket_key, plan=plan, evidence=evidence, success=True)
    result = reporter.report(plan, result, dry_run=ctx.dry_run)

    if ctx.as_json:
        click.echo(json.dumps(result.as_dict(), indent=2))
    else:
        click.echo(f"Report for {ticket_key}:")
        click.echo(f"  Comment posted: {result.comment_posted}")
        if ctx.dry_run:
            click.echo("  (dry-run mode — use --execute to post)")
            click.echo()
            click.echo("Proposed comment preview:")
            click.echo("---")
            click.echo(plan.proposed_comment)
            click.echo("---")


@cli.command(name="run")
@click.option("--jql", default=None, help="Custom JQL filter")
@click.option("--limit", default=None, type=int, help="Max tickets to process")
@click.option("--ticket", "single_ticket", default=None, help="Process a single ticket key")
@pass_ctx
def run_pipeline(ctx: Context, jql: str | None, limit: int | None, single_ticket: str | None) -> None:
    """Full pipeline: fetch -> classify -> investigate -> resolve -> report."""
    jira, classifier, evidence_collector, resolver, reporter = _build_components(
        ctx.config, ctx.dry_run
    )

    if not ctx.as_json:
        ca = resolver.claude_agent_info
        if ca.get("status") == "ok":
            click.echo(f"Claude CLI: {ca.get('version', ca.get('backend', '?'))}")
        else:
            click.echo(f"Claude agent: {ca.get('status', 'unknown')}")

    if single_ticket:
        tickets = [jira.fetch_ticket(single_ticket)]
    else:
        query = jql or ctx.config["jira"]["jql_filter"]
        max_results = limit or ctx.config["jira"]["max_results"]
        tickets = jira.fetch_tickets(query, max_results=max_results)

    if not ctx.as_json:
        click.echo(f"Processing {len(tickets)} tickets (dry_run={ctx.dry_run})...")
        click.echo()

    results: list[ResolutionResult] = []
    for ticket in tickets:
        try:
            classification = classifier.classify(ticket)
            evidence = evidence_collector.collect(ticket, classification)
            plan = resolver.plan(ticket, classification, evidence)
            result = resolver.execute(plan, evidence, dry_run=ctx.dry_run)
            result = reporter.report(plan, result, dry_run=ctx.dry_run)
            results.append(result)

            if not ctx.as_json:
                status_icon = "+" if result.success else "x"
                click.echo(
                    f"  [{status_icon}] {ticket.key}: "
                    f"{classification.erp_system.value}/{classification.category.value} "
                    f"({classification.severity.value})"
                )
        except Exception as exc:
            logging.getLogger(__name__).exception("Failed to process %s", ticket.key)
            failed = ResolutionResult(
                ticket_key=ticket.key,
                plan=resolver._plan_generic(ticket, classifier.classify(ticket), Evidence(ticket.key)),
                error=str(exc),
            )
            results.append(failed)
            if not ctx.as_json:
                click.echo(f"  [x] {ticket.key}: ERROR — {exc}")

    if ctx.as_json:
        click.echo(json.dumps([r.as_dict() for r in results], indent=2))
    else:
        click.echo()
        click.echo(reporter.format_summary(results))


@cli.command()
@click.argument("ticket_key")
@click.option(
    "--to",
    "destination_status",
    required=True,
    help='Destination workflow status name (e.g. "In Progress", "Done")',
)
@pass_ctx
def transition(ctx: Context, ticket_key: str, destination_status: str) -> None:
    """Transition a ticket to a destination status (requires --execute to apply)."""
    jira, *_ = _build_components(ctx.config, ctx.dry_run)
    transitions = jira.get_transitions(ticket_key)
    if ctx.as_json:
        click.echo(
            json.dumps(
                {
                    "ticket": ticket_key,
                    "destination": destination_status,
                    "dry_run": ctx.dry_run,
                    "available": transitions,
                },
                indent=2,
            )
        )
    else:
        click.echo(f"Available transitions for {ticket_key}:")
        for t in transitions:
            click.echo(f"  {t.get('id')}: {t.get('name')} → {t.get('to')}")
        ok = jira.transition_ticket(ticket_key, destination_status)
        if ctx.dry_run:
            click.echo(f"[dry-run] Would move {ticket_key} → {destination_status!r}")
        elif ok:
            click.echo(f"OK: {ticket_key} → {destination_status!r}")
        else:
            click.echo(f"FAILED: could not transition {ticket_key} → {destination_status!r}", err=True)
            raise SystemExit(1)


@cli.command()
@pass_ctx
def status(ctx: Context) -> None:
    """Show resolver state and recent evidence files."""
    evidence_dir = Path(
        ctx.config.get("logging", {}).get("evidence_dir", "~/.stampli-jira-resolver/evidence")
    ).expanduser()

    if not evidence_dir.exists():
        click.echo("No evidence directory found — no tickets have been processed yet.")
        return

    files = sorted(evidence_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)

    if ctx.as_json:
        entries = []
        for f in files[:20]:
            try:
                data = json.loads(f.read_text())
                entries.append({"file": f.name, **data})
            except Exception:
                entries.append({"file": f.name, "error": "parse failed"})
        click.echo(json.dumps(entries, indent=2))
    else:
        click.echo(f"Evidence directory: {evidence_dir}")
        click.echo(f"Total evidence files: {len(files)}")
        click.echo()
        for f in files[:10]:
            try:
                data = json.loads(f.read_text())
                click.echo(
                    f"  {f.name}: {data.get('ticket_key', '?')} "
                    f"{'OK' if data.get('success') else 'FAILED'}"
                )
            except Exception:
                click.echo(f"  {f.name}: (parse error)")


def _ticket_summary(ticket: JiraTicket) -> dict[str, Any]:
    return {
        "key": ticket.key,
        "summary": ticket.summary,
        "status": ticket.status,
        "priority": ticket.priority,
        "type": ticket.issue_type,
        "assignee": ticket.assignee,
    }


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
