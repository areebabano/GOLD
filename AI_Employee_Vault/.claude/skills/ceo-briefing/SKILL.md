# Gold Tier CEO Briefing Skill

**Name:** ceo-briefing
**Tier:** Gold
**Output file:** `/Briefings/YYYY-MM-DD_Monday_CEO_Briefing.md`
**Trigger:** Sunday 11 PM via Windows Task Scheduler (`scripts/ceo_briefing.bat`)
**Ralph Wiggum:** Output `<TASK_COMPLETE>` only after all 6 sections are written

---

## Ralph Wiggum Loop Directive

This skill runs under the Ralph Wiggum stop hook. The launcher creates a state file and Claude loops until the briefing file exists.

**Launch command:**
```bash
python scripts/start_ralph_task.py "Generate Gold Tier CEO Briefing following .claude/skills/ceo-briefing/SKILL.md" "YYYY-MM-DD_Monday_CEO_Briefing.md"
```

**Rules:**
1. Each step MUST write a checkpoint to `/In_Progress/ceo_YYYY-MM-DD.json` before proceeding
2. If re-injected (iteration > 1), read the checkpoint file and resume from the last completed step
3. The task is NOT complete until the final briefing file exists in `/Briefings/`
4. On completion, output `<TASK_COMPLETE>` as the last line

**Resume logic:**
```
IF /In_Progress/ceo_YYYY-MM-DD.json exists:
    Read checkpoint → skip to first step where "done" != true
ELSE:
    Start from Step 1
```

---

## Data Sources

| Source | Path | What to Extract |
|--------|------|-----------------|
| Financial Data | `/Accounting/Current_Month.md` | Revenue, expenses, overdue invoices |
| Business Goals | `/Business_Goals.md` | Monthly target ($10,000), KPIs, subscriptions |
| Audit Rules | `/references/audit-rules.md` | Bottleneck threshold (1.5x), pipeline health rules |
| Completed Tasks | `/Done/*.md` | File count, created_date vs done_date |
| Plans | `/Plans/*.md` | created_date vs done_date for cycle time |
| Social Summaries | `/Business/Social_Summary_*.md` | Platform post counts |
| Twitter Summaries | `/Business/Twitter_Summary_*.md` | Tweets, mentions, urgent flags |
| Activity Logs | `/Logs/*.json` | Events filtered by action_type |
| Social Queue | `/Social_Queue/*.md` | Scheduled posts (draft/approved) |
| Pending Approvals | `/Pending_Approval/*.md` | Items awaiting human review |
| Dashboard | `/Dashboard.md` | Last CEO Briefing timestamp |
| System Status | `/System_Status.md` | Process health |

---

## Reporting Period

- **Period:** Previous 7 days (Monday through Sunday)
- **Generated:** Sunday night for Monday morning review
- **Filename:** `YYYY-MM-DD_Monday_CEO_Briefing.md` (where date = the Monday)

---

## Analysis Steps

### STEP 1: Financial Summary

**Read:**
- `/Accounting/Current_Month.md` — revenue, expenses, overdue invoices
- `/Business_Goals.md` — monthly target (extract from Revenue Targets table)

**Write to briefing:**
```markdown
## Financial Summary

| Metric | Value |
|--------|-------|
| Revenue MTD | $X,XXX / $10,000 (XX%) |
| Net Profit | $X,XXX |
| Monthly Expenses | $X,XXX |
| Top Expense | Category — $X,XXX |

### Overdue Invoices

| Invoice | Client | Outstanding | Overdue |
|---------|--------|-------------|---------|
| INV/XXXX | Client | $X,XXX | Xd |

(List top 3. If none, write "No overdue invoices.")

### Unusual Expenses
- Flag any expense category >20% over its average
- (Compare each category amount against mean of all categories)
```

**If `/Accounting/Current_Month.md` is missing:** Write "Odoo data not available — run `python Skills/Odoo_Accounting/accounting_watcher.py`"

**Checkpoint:** Write to `/In_Progress/ceo_YYYY-MM-DD.json`:
```json
{"date": "YYYY-MM-DD", "step": 1, "done": true, "sections": {"financial_summary": true}}
```

---

### STEP 2: Task Performance

**Read:**
- `/Done/` — count `.md` files with modification date within this week (Mon-Sun)
- `/Plans/` — for each plan, compare `created_date` frontmatter vs corresponding Done file date
- `/references/audit-rules.md` — bottleneck threshold: 1.5x average duration

**Write to briefing:**
```markdown
## Task Performance

| Metric | Value |
|--------|-------|
| Completed this week | X tasks |
| On time | X |
| Delayed (>1.5x average) | X |
| Completion rate | XX% |

### Biggest Bottleneck
- **[task name]** took X days (expected: Y days, ratio: Z.Zx — Severity)
- Likely cause: [infer from task type or pipeline stage]

(If no tasks completed this week, write "No tasks completed this reporting period.")
```

**Checkpoint:** Update `/In_Progress/ceo_YYYY-MM-DD.json`:
```json
{"date": "YYYY-MM-DD", "step": 2, "done": true, "sections": {"financial_summary": true, "task_performance": true}}
```

---

### STEP 3: Social Media

**Read:**
- `/Business/Social_Summary_*.md` — files dated within this week (last 7 days)
- `/Business/Twitter_Summary_*.md` — files dated within this week
- `/Social_Queue/*.md` — count files with status: draft or approved

**Write to briefing:**
```markdown
## Social Media

| Platform | Posts This Week | Scheduled Queue |
|----------|----------------|-----------------|
| Facebook | X | Y |
| Instagram | X | Y |
| Twitter/X | X tweets | Y |

### Highlights
- [Notable post or engagement data if available]
- Twitter mentions: X (urgent: Y)

### Upcoming Queue
- [List scheduled posts from /Social_Queue/ with status draft or approved]
- (If none, write "No posts scheduled.")
```

**Checkpoint:** Update with `"step": 3, "sections": {..., "social_media": true}`

---

### STEP 4: Communications Audit

**Read:**
- `/Logs/YYYY-MM-DD.json` — all log files from this week
- Filter entries by `action_type` or `event` field

**Write to briefing:**
```markdown
## Communications Audit

| Metric | Value |
|--------|-------|
| Emails processed | X |
| Files detected | X |
| Approvals granted | X |
| Approvals rejected | X |
| Average approval age | X hours |
| Errors this week | X |

### Error Summary
- [List errors by type if any, otherwise "No errors this week."]
```

**Calculation notes:**
- Emails processed = count entries where event contains "email"
- Approvals granted = count entries where event contains "approval_executed"
- Approvals rejected = count entries where event contains "approval_rejected"
- Average approval age = mean time between "approval_request_created" and "approval_executed" timestamps
- Errors = count entries where event contains "error" or "failed"

**Checkpoint:** Update with `"step": 4, "sections": {..., "communications_audit": true}`

---

### STEP 5: Proactive Suggestions

**Read:**
- `/Business_Goals.md` — revenue targets, Q1 goals
- `/Accounting/Current_Month.md` — current MTD progress
- `/Logs/` — scan for recurring vendor patterns (same vendor appearing in multiple expense entries)
- `/Done/` — task type distribution for bottleneck patterns

**Write exactly 3 specific, actionable suggestions:**
```markdown
## Proactive Suggestions

1. **[Revenue action]** — If MTD < 70% of target: "Revenue is at XX% of $10,000 target with Y days remaining. Prioritize [highest-revenue source from Business_Goals.md] to close the gap."
   If MTD >= 70%: "Revenue on track at XX%. Consider [next opportunity]."

2. **[Subscription audit]** — Cross-reference `/Business_Goals.md` Active Subscriptions against `/Done/` for last 30 days. Flag any vendor/service not referenced in completed tasks. "Consider reviewing [service] ($XX/mo) — no activity in 30+ days. Potential savings: $XX/mo."

3. **[Bottleneck fix]** — Identify the slowest task type from Step 2. "Tasks of type [X] averaged Y days. Suggest [delegation/automation/process change] to reduce cycle time."
```

**Checkpoint:** Update with `"step": 5, "sections": {..., "proactive_suggestions": true}`

---

### STEP 6: Pending Approvals

**Read:**
- `/Pending_Approval/*.md` — list all files
- For each file: extract filename, calculate age from filename timestamp or file modification time
- Extract `priority` from frontmatter if available (default: LOW)

**Write to briefing:**
```markdown
## Pending Your Approval

| Item | Age | Priority |
|------|-----|----------|
| [filename without extension] | Xh / Xd | HIGH/LOW |

**Total pending:** X items
**Oldest:** [filename] (X days)

(If none pending, write "No items awaiting approval.")
```

**Priority rules:**
- Files with `priority: HIGH` in frontmatter = HIGH
- Files older than 48 hours = HIGH (regardless of frontmatter)
- Everything else = LOW

**Checkpoint:** Update with `"step": 6, "sections": {..., "pending_approvals": true}`

---

## Completion Sequence

After all 6 steps are written to the briefing file:

1. **Write the briefing** to `/Briefings/YYYY-MM-DD_Monday_CEO_Briefing.md` with this wrapper:

```markdown
# CEO Briefing — Week of YYYY-MM-DD

**Generated:** YYYY-MM-DDTHH:MM:SSZ
**Period:** YYYY-MM-DD (Monday) to YYYY-MM-DD (Sunday)
**Tier:** Gold

---

[Step 1: Financial Summary section]

---

[Step 2: Task Performance section]

---

[Step 3: Social Media section]

---

[Step 4: Communications Audit section]

---

[Step 5: Proactive Suggestions section]

---

[Step 6: Pending Your Approval section]

---

*Generated by CEO Briefing Skill — Gold Tier*
```

2. **Update Dashboard.md** — set CEO Briefing row to:
   ```
   | CEO Briefing | Scheduled | Gold |
   ```
   And add activity log entry:
   ```
   | YYYY-MM-DDTHH:MM:SSZ | ceo_briefing_generated | YYYY-MM-DD_Monday_CEO_Briefing.md | CEO Briefing (Gold Tier) |
   ```

3. **Update System_Status.md** — no structural change, just confirm processes are healthy

4. **Move checkpoint** — move `/In_Progress/ceo_YYYY-MM-DD.json` to `/Done/ceo_YYYY-MM-DD.json`

5. **Output:** `<TASK_COMPLETE>`

---

## Integration

- **Scheduled trigger:** `scripts/ceo_briefing.bat` via Windows Task Scheduler (Sunday 11 PM)
- **Manual trigger:** `python scripts/start_ralph_task.py "Generate Gold Tier CEO Briefing following .claude/skills/ceo-briefing/SKILL.md" "YYYY-MM-DD_Monday_CEO_Briefing.md"`
- **Ralph Wiggum state:** `.claude/hooks/current_task.json`
- **Checkpoint file:** `/In_Progress/ceo_YYYY-MM-DD.json`
- **Resume:** If iteration > 1, read checkpoint and skip completed sections
- **Depends on:** Watchers (Done/Logs populated), Approval flow, Accounting Watcher, Social Monitor, Twitter Watcher
