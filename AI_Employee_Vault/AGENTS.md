# AI Employee — Workspace Governance

## Workspace Structure

This vault operates as a **Gold Tier** AI Employee system with the following agent hierarchy:

### Active Agents

| Agent | Tier | Role | Script |
|-------|------|------|--------|
| File System Watcher | Silver | Monitor Inbox for new files, create action notes | `Skills/File_System_Watcher/fs_watcher.py` |
| Gmail Watcher | Silver | Poll Gmail for UNSEEN+IMPORTANT emails | `Skills/Gmail_Watcher/gmail_watcher.py` |
| Approval Gate | Silver | Scan Plans for HIGH-priority email plans, create approvals | `Skills/Approval_Gate/approval_gate.py` |
| Approval Watcher | Silver | Poll Approved/Rejected folders, archive to Done | `Skills/Approval_Watcher/approval_watcher.py` |
| Plan Generator | Bronze | Generate structured plans from Needs_Action items | `Skills/Plan_Generator/plan_generator.py` |
| Daily Briefing | Bronze | Generate daily operational summary | `Skills/Daily_Briefing/daily_briefing.py` |
| Approval Generator | Gold | Multi-action approval generation (email/payment/post/plan) | `Skills/Approval_Generator/approval_generator.py` |
| MCP Action Executor | Gold | Execute approved actions via Gmail/WhatsApp/LinkedIn | `Skills/MCP_Action_Executor/action_executor.py` |
| WhatsApp Watcher | Gold | Browser-based WhatsApp monitoring (Playwright) | `Skills/WhatsApp_Watcher/whatsapp_watcher.py` |
| LinkedIn Watcher | Gold | Browser-based LinkedIn monitoring (Playwright) | `Skills/LinkedIn_Watcher/linkedin_watcher.py` |
| Cross-Domain Router | Gold | Route tasks between personal/business domains | `Skills/Cross_Domain_Router/router.py` |
| Watchdog Gold | Gold | PM2 process monitor with crash-loop detection | `scripts/watchdog_gold.py` |
| Social Media Agent | Gold | Facebook/Instagram post scheduling | `Skills/Social_Media_Agent/social_monitor.py` |
| Twitter Agent | Gold | Twitter/X monitoring and engagement | `Skills/Twitter_Agent/twitter_watcher.py` |
| Audit Logger | Gold | Structured audit trail for all actions | `Skills/Audit_Logger/audit_logger.py` |
| Error Recovery | Gold | Retry logic, quarantine, graceful degradation | `Skills/Error_Recovery/error_handler.py` |
| Accounting Watcher | Gold | Odoo accounting sync (revenue, expenses, invoices) | `Skills/Odoo_Accounting/accounting_watcher.py` |

### Process Management

All long-running agents are managed by **PM2** via `ecosystem.config.js`:

```bash
pm2 start ecosystem.config.js    # Start all watchers
pm2 list                          # View status
pm2 logs                          # View all logs
pm2 save                          # Persist across reboots
pm2 startup                       # Auto-start on boot
```

### Scheduled Tasks (Windows Task Scheduler)

| Schedule | Task | Script |
|----------|------|--------|
| Weekdays 8:00 AM | Daily Briefing | `scripts/daily_briefing.bat` |
| Sunday 11:00 PM | CEO Briefing | `scripts/ceo_briefing.bat` |
| Daily 11:00 PM | Accounting Sync | `scripts/accounting_nightly.bat` |

---

## Governance Rules

### Permission Boundaries

| Category | Auto-Approve | Requires Approval |
|----------|--------------|-------------------|
| Email replies | Known contacts (3+ exchanges/90 days) | New contacts, bulk sends, executives |
| File operations | Create, read, copy within vault | Delete, move outside vault |
| Calendar | Accept during work hours | Decline, reschedule, external attendees |
| Reports | Internal summaries, daily briefings | External-facing documents |

### Safety Protocols

1. **HITL Gate**: All HIGH-priority email responses must pass through `/Pending_Approval/`
2. **Approval Generator**: 4 sensitivity rules trigger automatic approval requests (email to unknown contact, payment > $50, LinkedIn post, non-trivial plan approval)
3. **DRY_RUN**: New integrations must be tested with `DRY_RUN=true` before live execution
4. **Audit Trail**: Every action logged to `/Logs/YYYY-MM-DD.json` + structured audit via Audit Logger
5. **Expiry**: Approval requests expire based on priority (HIGH=4h, MEDIUM=24h, LOW=48h, payment=24h, post=12h)
6. **Rejection Archive**: Rejected items prefixed with `REJECTED_` and moved to `/Done/`
7. **Crash-Loop Detection**: Watchdog Gold detects 3+ restarts in 10 minutes and disables auto-restart
8. **Error Recovery**: Automatic retry with exponential backoff, quarantine for persistent failures
9. **Offline Queue**: Failed emails saved to `/Accounting/Offline_Queue/` for retry on next cycle

### Skill Organization

```
Skills/
├── <SkillName>/
│   ├── <script>.py          → Main implementation
│   ├── README.md            → Skill documentation
│   ├── requirements.txt     → Python dependencies
│   ├── .env.example         → Environment variable template
│   └── logs/                → Skill-specific logs
```

### Agent Communication

- Agents communicate through the **filesystem** (not direct calls)
- Agent A writes to a folder → Agent B watches that folder
- All inter-agent data uses **YAML frontmatter** in Markdown files
- No agent may bypass the approval pipeline
