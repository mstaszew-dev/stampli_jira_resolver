# stampli-jira-resolver — Design Document

## 1. Purpose

Automatic Jira ticket triage, investigation, and resolution for Stampli's
engineering team. The tool pulls assigned tickets from Jira Cloud, classifies
them by ERP system and issue category, runs targeted diagnostic/repair
workflows, and posts structured resolution comments back to Jira.

---

## 2. Architecture Overview

```
┌──────────────────────────────────────────────────────────────────┐
│                        CLI (click)                               │
│  fetch │ classify │ investigate │ resolve │ report │ run │ status │
└──────┬───────────────────────────────────────────────────────────┘
       │
       ▼
┌──────────────────────────────────────────────────────────────────┐
│                     Pipeline Orchestrator                        │
│                                                                  │
│  ┌─────────┐   ┌────────────┐   ┌───────────┐   ┌───────────┐  │
│  │  Jira    │──▶│  Ticket    │──▶│ Evidence  │──▶│ Resolver  │  │
│  │  Client  │   │ Classifier │   │ Collector │   │  Engine   │  │
│  └─────────┘   └────────────┘   └───────────┘   └─────┬─────┘  │
│                                       │                │        │
│                                       │                ▼        │
│                                       │          ┌───────────┐  │
│                                       │          │ Reporter   │  │
│                                       │          │ (→ Jira)   │  │
│                                       │          └───────────┘  │
└───────────────────────────────────────┼────────────────┼────────┘
       │                    │           │                │
       ▼                    ▼           ▼                ▼
┌─────────────┐    ┌────────────┐  ┌─────────────────────────────┐
│  Stampli    │    │  Config    │  │    Claude Code CLI client     │
│ Integration │    │  (YAML)    │  │  (``claude -p`` via zsh -ilc) │
│ (CLI bridge)│    └────────────┘  │  Bedrock / ~/.zshrc function   │
└──────┬──────┘                    └────────────────┬───────────────┘
       │                                          │
       ▼                                          ▼
  stampli CLI                               Claude Code CLI (tier‑2)
  (triage/doctor/status)

  Evidence extras: Cursor archive (rg) · DynamoDB MCP (optional) · GitHub PR search (``gh``)
```

### Component Responsibilities

| Component | Responsibility | Side effects |
|---|---|---|
| **JiraClient** | Fetch tickets, post comments, transition status | Jira API writes (guarded by dry-run) |
| **TicketClassifier** | Parse ticket summary/description, assign ERP system, issue category, severity | None (pure logic) |
| **EvidenceCollector** | Gather diagnostic data from repos, logs, runtime, history | Subprocess calls (read-only) |
| **ResolverEngine** | Build resolution plan, execute remediation steps | Depends on plan tier |
| **Reporter** | Format findings, post to Jira, transition tickets | Jira API writes (guarded) |
| **StampliIntegration** | Bridge to `stampli` CLI for runtime diagnostics | Read-only subprocess calls |
| **ClaudeAgentClient** | Route complex reasoning through Claude Code CLI (`claude -p`) | Subprocess via `zsh -ilc` |
| **Config** | Load/validate YAML config, resolve env vars | None |

---

## 3. Ticket Classifier Taxonomy

### 3.1 ERP System Detection

Extracted from ticket summary prefix tags and description keywords:

| ERP System | Prefix Tags | Keywords |
|---|---|---|
| GP | `[GP]` | Great Plains, Microsoft GP, Dynamics GP |
| INTACCT | `[INTACCT]` | Sage Intacct, Intacct |
| QBD | `[QBD]` | QuickBooks Desktop, QBD |
| SAP | `[SAP]` | SAP B1, SAP Business One |
| NETSUITE | `[NETSUITE]` | NetSuite, Oracle NetSuite |
| BRIDGE | `[BRIDGE]` | Bridge, bridge driver |
| XERO | `[XERO]` | Xero |
| GENERIC | _(none)_ | _(fallback)_ |

### 3.2 Issue Category Classification

| Category | Signal Patterns | Example |
|---|---|---|
| `EXPORT_MISMATCH` | PostExportValidation, mismatch, amount differs | `[GP][PostExportValidation] Encountered a mismatch...` |
| `DECIMAL_PRECISION` | decimal, too many characters, precision, rate | `[GP][PO line rate decimals] Customer receiving export error...` |
| `PRE_REQUISITE` | CHECK PRE-REQUISITES, pre-requisite, add request | `[BRIDGE][CHECK PRE-REQUISITES] Add request for QBD and SAP` |
| `FIELD_MAPPING` | field mapping, mapping error, unmapped | Field mapping failure tickets |
| `EXPORT_FAILURE` | export error, export failed, export timeout | Generic export failures |
| `SYNC_ERROR` | sync error, sync failed, out of sync | Data synchronization issues |
| `CONFIGURATION` | config, configuration, setup, settings | Configuration/setup tickets |
| `FEATURE_REQUEST` | feature request, enhancement, add support | New feature asks |
| `PERFORMANCE` | slow, timeout, performance, latency | Performance-related tickets |
| `UNKNOWN` | _(fallback)_ | Unclassifiable tickets |

### 3.3 Severity Levels

| Severity | Criteria |
|---|---|
| `CRITICAL` | Production export blocked, data loss risk, customer-facing outage |
| `HIGH` | Recurring export errors, affects multiple customers |
| `MEDIUM` | Single-customer issue, workaround exists |
| `LOW` | Enhancement request, cosmetic, documentation |

Severity is derived from:
1. Jira priority field (if set)
2. Issue category defaults (EXPORT_MISMATCH → HIGH, FEATURE_REQUEST → LOW)
3. Keyword signals in description (e.g. "blocking", "urgent", "production")

---

## 4. Resolution Workflows

### 4.1 Workflow per Issue Category

#### EXPORT_MISMATCH
```
1. Parse error details from description (amounts, fields, document IDs)
2. Search codebase for PostExportValidation logic:
   rg "PostExportValidation" ~/stampli/stampli1/core
3. Identify the bridge driver for the ERP system
4. Check field mapping definitions for the mismatched fields
5. Search for similar resolved tickets in Jira
6. Generate resolution plan:
   - If mapping issue → propose mapping fix with code diff
   - If data issue → document root cause, suggest manual correction
   - If bug → propose code fix with evidence
```

#### DECIMAL_PRECISION
```
1. Extract the field and precision details from ticket
2. Search for decimal/precision handling in ERP bridge:
   rg "decimal|precision|scale" ~/stampli/stampli1/core/src/<erp_bridge>/
3. Check database column definitions
4. Check ERP API field constraints
5. Generate resolution plan:
   - Propose precision adjustment in bridge driver
   - Include before/after field definitions
```

#### PRE_REQUISITE
```
1. Identify target ERP systems from ticket
2. Search existing pre-requisite implementations:
   rg "checkPreRequisites|pre.?requisite" ~/stampli/stampli1/core
3. Map existing pre-req patterns for other ERPs
4. Generate implementation plan:
   - List pre-req checks needed
   - Reference existing implementations as templates
   - Estimate scope
```

#### FIELD_MAPPING / EXPORT_FAILURE / SYNC_ERROR
```
1. Extract error details and affected entities
2. Run stampli triage if runtime is available
3. Search codebase for related logic
4. Collect error logs if available
5. Generate resolution plan based on root cause
```

#### FEATURE_REQUEST
```
1. Classify scope and complexity
2. Search for existing related implementations
3. Generate scope assessment and implementation outline
4. Always → PLAN_ONLY (never auto-resolve)
```

### 4.2 Resolution Tier (determines auto-resolve eligibility)

| Tier | Actions | Auto-resolve? |
|---|---|---|
| **Observe** | Log collection, status checks, evidence gathering | Yes |
| **Analyze** | Code search, pattern matching, root cause analysis | Yes (comment only) |
| **Plan** | Propose code changes, config updates | No — post plan as comment |
| **Mutate** | Apply code changes, restart services | No — requires human approval |

---

## 5. Integration Points with Stampli Skills

### 5.1 Tier 0 — Scan (read-only, always safe)

Used during evidence collection:
```python
stampli --json status ENV1 auto     # runtime state
stampli --json doctor ENV1 auto     # diagnostics
stampli --json version              # version info
rg <pattern> ~/stampli/stampli1     # code search
```

### 5.2 Tier 1 — Operate (guarded)

Used when ticket investigation requires runtime inspection:
```python
stampli --json logs ENV1 auto tomcat  # tail logs for error context
stampli --json triage auto            # condensed health summary
```

### 5.3 Tier 2 — Repair (plan-only by default)

Used when resolution involves remediation:
```python
stampli repair auto --plan-only       # generate repair plan
stampli repair auto --strategy safe   # execute with safe strategy
```

### 5.4 Multi-source Context Discovery

For each ticket, evidence collector queries:
1. **Jira** — ticket history, linked issues, comments
2. **Codebase** — `rg` search across `~/stampli/stampli1/core` and `~/stampli/stampli1/payments`
3. **Runtime** — `stampli` status/doctor/logs (when environment is running)
4. **Cursor Archive** — prior AI agent transcripts searched via `rg` for ticket keys, ERP names, field names (at `/Users/mst/.cursor/projects/Users-mst-cursor/agent-transcripts/`)
5. **DynamoDB Metadata** — context index via MCP `user-dynamodb-cursor-metadata` (prompted through Claude CLI when enabled)
6. **GitHub PRs** — optional `gh search prs` for related work (see `github` config)

### 5.5 Claude Code CLI integration

Complex reasoning tasks (Tier 2+) are routed through **Claude Code** (`claude -p`), invoked with **`zsh -ilc`** so the user's **`claude` function** in `~/.zshrc` applies (e.g. Bedrock env). **WhatsApp** delivery was removed with OpenClaw; use logs or external channels.

---

## 6. Safety Model

### 6.1 Action Classification

| Action | Risk | Guard |
|---|---|---|
| Fetch tickets from Jira | None | — |
| Read ticket details | None | — |
| Search codebase | None | — |
| Run `stampli status/doctor` | None | — |
| Post investigation comment | Low | `--dry-run` flag |
| Transition ticket status | Medium | `--dry-run` flag + confirmation |
| Propose code changes | Medium | Always plan-only, human reviews |
| Execute code changes | High | Never auto — blocked by design |
| Restart services | High | Never auto — blocked by design |

### 6.2 Dry-Run Contract

Every mutating operation checks `dry_run` flag:
- `dry_run=True` (default): log what would happen, return plan
- `dry_run=False`: execute and verify, require evidence of success

### 6.3 Escalation Policy

```
Auto-resolve: evidence gathering + Jira comment with findings
     │
     ▼ (if resolution requires code/config change)
Plan-only: post resolution plan as Jira comment, assign back to human
     │
     ▼ (if critical/production issue)
Alert: flag ticket for immediate human attention
```

---

## 7. Data Flow

```
                    ┌─────────────┐
                    │   Jira API  │
                    │  (Cloud)    │
                    └──────┬──────┘
                           │ fetch assigned tickets
                           ▼
                    ┌─────────────┐
                    │   Ticket    │
                    │  Parsing    │  extract summary, description,
                    │             │  priority, labels, components
                    └──────┬──────┘
                           │
                           ▼
                    ┌─────────────┐
                    │ Classifier  │  ERP system, issue category,
                    │             │  severity, action signals
                    └──────┬──────┘
                           │
                    ┌──────┴──────┐
                    │             │
                    ▼             ▼
            ┌─────────────┐  ┌─────────────┐
            │ Evidence    │  │ Historical  │
            │ Collector   │  │ Search      │
            │ (code,logs) │  │ (Jira,git)  │
            └──────┬──────┘  └──────┬──────┘
                   │                │
                   └───────┬────────┘
                           │
                           ▼
                    ┌─────────────┐
                    │  Resolver   │  build plan per category,
                    │  Engine     │  check auto-resolve eligibility
                    └──────┬──────┘
                           │
                    ┌──────┴──────┐
                    │             │
                    ▼             ▼
            ┌─────────────┐  ┌─────────────┐
            │ Plan-Only   │  │ Auto-Resolve│
            │ (comment)   │  │ (comment +  │
            │             │  │  transition)│
            └──────┬──────┘  └──────┬──────┘
                   │                │
                   └───────┬────────┘
                           │
                           ▼
                    ┌─────────────┐
                    │  Reporter   │  format + post to Jira
                    │             │  with evidence trail
                    └─────────────┘
```

---

## 8. Config Schema

```yaml
jira:
  url: "https://stampli.atlassian.net"
  email: "${JIRA_EMAIL}"                # env var substitution
  api_token: "${JIRA_API_TOKEN}"
  projects:
    - key: "DEV"
    - key: "SS20"
  jql_filter: "assignee = currentUser() AND status != Done"

classifier:
  erp_prefixes:
    GP: ["[GP]", "Great Plains", "Microsoft GP", "Dynamics GP"]
    INTACCT: ["[INTACCT]", "Sage Intacct", "Intacct"]
    QBD: ["[QBD]", "QuickBooks Desktop", "QBD"]
    SAP: ["[SAP]", "SAP B1", "SAP Business One"]
    NETSUITE: ["[NETSUITE]", "NetSuite", "Oracle NetSuite"]
    BRIDGE: ["[BRIDGE]", "bridge driver"]
    XERO: ["[XERO]", "Xero"]
  severity_keywords:
    critical: ["blocking", "production down", "data loss", "urgent p1"]
    high: ["recurring", "multiple customers", "export blocked"]
    medium: ["workaround", "single customer"]
    low: ["enhancement", "nice to have", "documentation"]

resolver:
  auto_resolve_tiers: ["observe", "analyze"]
  plan_only_tiers: ["plan", "mutate"]
  max_evidence_age_hours: 24

stampli:
  core_dirs:
    - "~/stampli/stampli1/core"
  default_runstate: "ENV1"
  search_paths:
    - "~/stampli/stampli1/core"
    - "~/stampli/stampli1/payments"

claude_agent:
  enabled: true
  timeout_seconds: 300
  shell: "/bin/zsh"
  shell_flags: "-ilc"

github:
  enabled: true
  repos:
    - "Stampli/core"
  pr_limit: 5

context_sources:
  cursor_archive: "/Users/mst/.cursor/projects/Users-mst-cursor/agent-transcripts"
  dynamodb_mcp: "user-dynamodb-cursor-metadata"

logging:
  level: "INFO"
  file: "~/.stampli-jira-resolver/resolver.log"
  evidence_dir: "~/.stampli-jira-resolver/evidence"
  max_log_size_mb: 50

reporting:
  comment_prefix: "🤖 *[stampli-jira-resolver]*"
  include_evidence: true
  include_commands_run: true
  transition_on_resolve: false        # requires explicit --auto-transition
  resolved_status: "Done"
```

---

## 9. CLI Interface

```
Usage: sjr [OPTIONS] COMMAND [ARGS]...

  Stampli Jira Resolver — automatic ticket triage and resolution.

Commands:
  fetch        Pull assigned tickets from Jira
  classify     Classify tickets by ERP system and issue type
  investigate  Run diagnostics and collect evidence for a ticket
  resolve      Attempt resolution (always dry-run unless --execute)
  report       Post findings/resolution to Jira
  run          Full pipeline: fetch → classify → investigate → resolve → report
  status       Show state of tracked tickets
  config       Validate and display active configuration

Options:
  --config PATH    Path to config file [default: ~/.stampli-jira-resolver/config.yaml]
  --dry-run        Prevent all mutations (default: True)
  --execute        Allow mutations (Jira comments, transitions)
  --verbose        Enable debug logging
  --json           Output results as JSON
```

---

## 10. File Structure

```
stampli-jira-resolver/
├── DESIGN.md                          # this document
├── README.md                          # usage guide
├── requirements.txt                   # Python dependencies
├── config/
│   ├── config.yaml.template           # config template with env var placeholders
│   └── classifiers.yaml               # classifier rules (separable)
├── stampli_jira_resolver/
│   ├── __init__.py                    # package init + version
│   ├── cli.py                         # click-based CLI
│   ├── config.py                      # config loader + validation
│   ├── models.py                      # data models (dataclasses + enums)
│   ├── jira_client.py                 # Jira REST API client
│   ├── classifier.py                  # ticket classifier
│   ├── evidence.py                    # evidence collector
│   ├── resolver.py                    # resolution engine
│   ├── reporter.py                    # Jira reporter (comments + transitions)
│   ├── stampli_integration.py         # stampli CLI bridge
│   ├── claude_agent_client.py        # Claude Code CLI (`claude -p`)
│   └── github_prs.py                 # optional `gh search prs` helpers
└── tests/
    ├── __init__.py
    └── test_classifier.py             # classifier unit tests
```
