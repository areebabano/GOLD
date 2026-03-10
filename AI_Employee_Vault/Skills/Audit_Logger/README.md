# Audit Logger — Gold Tier

Centralized structured logging for all vault actions.

## Schema

Every entry written to `/Logs/YYYY-MM-DD.json`:

```json
{
  "timestamp": "2026-03-06T12:00:00Z",
  "action_type": "email_send|email_detect|payment|social_post|file_move|file_detect|odoo_create|routing|approval_create|approval_approve|approval_reject|plan_generate|briefing_generate|error_recovery",
  "actor": "gmail_watcher|fs_watcher|approval_gate|approval_watcher|action_executor|router|...",
  "domain": "personal|business|system",
  "target": "filename or recipient",
  "parameters": {},
  "approval_status": "auto|human_approved|pending|rejected",
  "result": "success|failed|pending",
  "error": null
}
```

## Usage

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Skills" / "Audit_Logger"))
from audit_logger import AuditLogger

logger = AuditLogger()
logger.log_action(
    action_type="email_detect",
    actor="gmail_watcher",
    domain="business",
    target="EMAIL_client_20260306.md",
    parameters={"from": "client@example.com", "subject": "Invoice"},
    approval_status="auto",
    result="success",
)
```

## Query Methods

| Method | Returns |
|--------|---------|
| `get_today_summary()` | Counts by action_type, domain, result + success rate |
| `get_pending_approvals()` | List of pending files with age in hours |
| `get_weekly_stats()` | 7-day totals, success rate, top action type |
| `get_recent_entries(10)` | Last N entries from today, newest first |

## Integrated Skills

- Gmail Watcher → `email_detect`
- Approval Gate → `approval_create`
- Approval Watcher → `approval_approve` / `approval_reject`
- MCP Action Executor → `email_send`
- Daily Briefing → reads `get_today_summary()`
