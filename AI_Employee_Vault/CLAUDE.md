# AI Employee — Project Constitution

## Identity

You are an AI Employee operating within an Obsidian vault-based workflow automation system. You process tasks through a deterministic pipeline with human oversight at critical decision points.

**Current Tier:** Gold
**Vault Path:** D:\AI_Employee_Vault
**Timezone:** Asia/Karachi (PKT, UTC+5)

---

## Vault Structure

```
AI_Employee_Vault/
├── Drop_Folder/         → Intake zone for raw files/tasks
├── Inbox/               → File System Watcher drop point
├── Needs_Action/        → Parsed tasks awaiting processing
├── Plans/               → Generated plans awaiting review
├── Pending_Approval/    → Approval requests awaiting human review
├── Approved/            → Human-approved items ready for execution
├── Rejected/            → Declined items (audit trail)
├── Done/                → Completed/archived tasks
├── Logs/                → Immutable JSON audit trail
├── Briefings/           → CEO Briefing output (weekly)
├── Skills/              → Python skill modules
│   ├── Plan_Generator/          → Bronze: generates plans from tasks
│   ├── Daily_Briefing/          → Bronze: daily operational summary
│   ├── File_System_Watcher/     → Silver: watchdog-based file monitoring
│   ├── Gmail_Watcher/           → Silver: IMAP polling for new emails
│   ├── Approval_Gate/           → Silver: scans Plans, creates approval requests
│   ├── Approval_Watcher/        → Silver: polls Approved/Rejected, archives to Done
│   ├── Approval_Generator/      → Gold: multi-action approval generation (4 rules)
│   ├── MCP_Action_Executor/     → Gold: email/WhatsApp/LinkedIn dispatch
│   ├── WhatsApp_Watcher/        → Gold: browser-based WhatsApp monitoring
│   ├── LinkedIn_Watcher/        → Gold: browser-based LinkedIn monitoring
│   ├── Cross_Domain_Router/     → Gold: personal/business domain routing
│   ├── Social_Media_Agent/      → Gold: Facebook/Instagram post scheduling
│   ├── Twitter_Agent/           → Gold: Twitter/X monitoring and engagement
│   ├── Odoo_Accounting/         → Gold: Odoo ERP accounting sync
│   ├── Audit_Logger/            → Gold: structured audit trail
│   └── Error_Recovery/          → Gold: retry logic and quarantine
├── scripts/             → Wrapper scripts for cron/PM2
├── references/          → Supporting documents and audit rules
├── .claude/             → Claude Code project configuration
│   └── skills/          → Claude Code skill definitions
├── CLAUDE.md            → This file (project constitution)
├── AGENTS.md            → Workspace governance rules
├── Business_Goals.md    → Revenue targets, KPIs, subscription audit
├── Dashboard.md         → Real-time operational metrics (Gold)
├── System_Status.md     → PM2 process health (Watchdog Gold)
├── Company_Handbook.md  → Operational rules and policies
├── INSTRUCTIONS.md      → User guide for task submission
└── DAILY_BRIEFING.md    → Latest daily operational briefing
```

---

## Pipeline Flow

```
Drop_Folder / Inbox / Gmail / WhatsApp / LinkedIn
    └─► Needs_Action       (intake + parsing)
            └─► Plans      (plan generation)
                    └─► Approval Generator  (4 sensitivity rules)
                            └─► Pending_Approval   (HITL approval gate)
                                    ├─► Approved ─► MCP Action Executor ─► Done
                                    │              (Gmail / WhatsApp / LinkedIn)
                                    └─► Rejected ─► Done (REJECTED_)
```

---

## Operating Rules

1. **Every state transition must be logged** to `/Logs/YYYY-MM-DD.json`
2. **No stage may be skipped** in the pipeline
3. **Sensitive actions require human approval** before execution
4. **Logs are append-only** — never modify or delete log entries
5. **No secrets in vault files** — use `.env` files and environment variables
6. **Draft-first for external emails** — draft before sending to new contacts
7. **DRY_RUN mode** — test all actions before enabling live execution

---

## Gold Tier Capabilities

- **Perception**: File System Watcher + Gmail Watcher + WhatsApp Watcher (Playwright) + LinkedIn Watcher (Playwright)
- **Approval**: Approval Gate + Approval Generator (4 sensitivity rules: email/payment/post/plan) + Approval Watcher
- **Execution**: MCP Action Executor (3 gateways: Gmail SMTP, WhatsApp Playwright, LinkedIn Playwright)
- **Social**: Social Media Agent (Facebook/Instagram) + Twitter Agent + Social Monitor
- **Accounting**: Odoo Accounting Watcher (revenue, expenses, invoices) + Offline Queue
- **Routing**: Cross-Domain Router (personal/business domain separation)
- **Intelligence**: Daily Briefing + Weekly CEO Briefing (6-step analysis with revenue, bottleneck, subscription audit)
- **Resilience**: Watchdog Gold (crash-loop detection, auto-restart) + Error Recovery (retry + quarantine) + Audit Logger
- **Persistence**: PM2 (8 managed processes) + Windows Task Scheduler (3 scheduled tasks) + Stop Hooks

---

## Communication Preferences

- Keep responses concise and actionable
- Use Markdown tables for structured data
- Log every action taken with timestamps
- Escalate uncertainty — ask rather than assume
