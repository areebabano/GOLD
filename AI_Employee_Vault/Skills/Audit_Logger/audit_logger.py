#!/usr/bin/env python3
"""
Audit Logger — Gold Tier Agent Skill
=====================================
Centralized structured logging for all vault actions.

Every skill calls AuditLogger.log_action() to record what happened,
who did it, which domain it belongs to, and whether it succeeded.

Logs are appended to /Logs/YYYY-MM-DD.json in a consistent schema
so the Daily Briefing and CEO Briefing can aggregate stats.
"""

import json
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path

from dotenv import load_dotenv

# ── Environment ─────────────────────────────────────────────────────────────
_VAULT_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"
_SKILL_LOCAL_ENV = Path(__file__).resolve().parent / ".env"
load_dotenv(_VAULT_ROOT_ENV)
load_dotenv(_SKILL_LOCAL_ENV, override=True)


class AuditLogger:
    """
    Centralized audit logger for the AI Employee vault.

    Usage:
        from audit_logger import AuditLogger
        logger = AuditLogger()
        logger.log_action(
            action_type="email_send",
            actor="gmail_watcher",
            domain="business",
            target="client@example.com",
            parameters={"subject": "Invoice follow-up"},
            approval_status="auto",
            result="success",
        )
    """

    # Valid values for enum-like fields
    ACTION_TYPES = {
        "email_send", "email_detect", "payment", "social_post",
        "file_move", "file_detect", "odoo_create", "routing",
        "approval_create", "approval_approve", "approval_reject",
        "plan_generate", "briefing_generate", "error_recovery",
    }
    ACTORS = {
        "claude_code", "watcher", "orchestrator", "router",
        "gmail_watcher", "fs_watcher", "whatsapp_watcher",
        "linkedin_watcher", "approval_gate", "approval_watcher",
        "action_executor", "plan_generator", "daily_briefing",
        "ceo_briefing", "domain_router", "error_recovery",
    }
    DOMAINS = {"personal", "business", "system"}
    APPROVAL_STATUSES = {"auto", "human_approved", "pending", "rejected"}
    RESULTS = {"success", "failed", "pending"}

    def __init__(self, vault_path: str | Path | None = None):
        if vault_path:
            self.vault = Path(vault_path)
        else:
            self.vault = Path(
                os.getenv(
                    "VAULT_PATH",
                    str(Path(__file__).resolve().parents[2])
                )
            )
        self.log_dir = self.vault / "Logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)

    # ── Core logging ────────────────────────────────────────────────────────

    def _today_file(self) -> Path:
        """Return path to today's log file."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return self.log_dir / f"{today}.json"

    def _load_log(self, path: Path) -> dict:
        """Load a day's log file, returning the standard structure."""
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                # Support both old format (has "entries" key) and new format
                if isinstance(data, dict) and "entries" in data:
                    return data
                if isinstance(data, list):
                    return {"entries": data}
                return data
            except (json.JSONDecodeError, OSError):
                return {"entries": []}
        return {"entries": []}

    def _save_log(self, path: Path, data: dict) -> None:
        """Write log data to disk."""
        path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def log_action(
        self,
        action_type: str,
        actor: str,
        domain: str,
        target: str,
        parameters: dict | None = None,
        approval_status: str = "auto",
        result: str = "success",
        error: str | None = None,
    ) -> dict:
        """
        Record a structured audit entry.

        Parameters
        ----------
        action_type : str
            What happened (email_send, file_move, approval_create, etc.)
        actor : str
            Who did it (gmail_watcher, approval_gate, router, etc.)
        domain : str
            Which domain (personal, business, system)
        target : str
            The file, recipient, or resource affected
        parameters : dict, optional
            Extra context (subject, keywords, etc.)
        approval_status : str
            auto | human_approved | pending | rejected
        result : str
            success | failed | pending
        error : str, optional
            Error message if result == "failed"

        Returns
        -------
        dict : The entry that was logged
        """
        entry = {
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "action_type": action_type,
            "actor": actor,
            "domain": domain,
            "target": target,
            "parameters": parameters or {},
            "approval_status": approval_status,
            "result": result,
            "error": error,
        }

        log_path = self._today_file()
        data = self._load_log(log_path)
        data["entries"].append(entry)
        self._save_log(log_path, data)

        return entry

    # ── Query methods ───────────────────────────────────────────────────────

    def get_today_summary(self) -> dict:
        """
        Return counts by action_type for today.

        Returns
        -------
        dict : {
            "date": "YYYY-MM-DD",
            "total": int,
            "by_action_type": {"email_send": 3, ...},
            "by_domain": {"business": 5, "personal": 2, "system": 1},
            "by_result": {"success": 7, "failed": 1},
            "success_rate": 87.5,
        }
        """
        log_path = self._today_file()
        data = self._load_log(log_path)
        entries = data.get("entries", [])

        by_action = {}
        by_domain = {}
        by_result = {}

        for e in entries:
            at = e.get("action_type", "unknown")
            by_action[at] = by_action.get(at, 0) + 1

            dm = e.get("domain", "system")
            by_domain[dm] = by_domain.get(dm, 0) + 1

            rs = e.get("result", "unknown")
            by_result[rs] = by_result.get(rs, 0) + 1

        total = len(entries)
        successes = by_result.get("success", 0)
        rate = round((successes / total * 100), 1) if total > 0 else 0.0

        return {
            "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "total": total,
            "by_action_type": by_action,
            "by_domain": by_domain,
            "by_result": by_result,
            "success_rate": rate,
        }

    def get_pending_approvals(self) -> list[dict]:
        """
        Scan /Pending_Approval/ and return each file with its age in hours.

        Returns
        -------
        list[dict] : [{"filename": str, "age_hours": float, "created": str}]
        """
        pending_dir = self.vault / "Pending_Approval"
        if not pending_dir.is_dir():
            return []

        now = datetime.now(timezone.utc)
        results = []

        for filepath in sorted(pending_dir.glob("*.md")):
            if filepath.name == ".gitkeep":
                continue

            stat = filepath.stat()
            created = datetime.fromtimestamp(stat.st_ctime, tz=timezone.utc)
            age = (now - created).total_seconds() / 3600

            results.append({
                "filename": filepath.name,
                "age_hours": round(age, 1),
                "created": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
            })

        return results

    def get_weekly_stats(self) -> dict:
        """
        Aggregate stats for the last 7 days.

        Returns
        -------
        dict : {
            "period": "YYYY-MM-DD to YYYY-MM-DD",
            "total_actions": int,
            "success_rate": float,
            "by_action_type": {...},
            "by_domain": {...},
            "top_action_type": str,
            "daily_breakdown": [{"date": str, "count": int}, ...],
        }
        """
        today = datetime.now(timezone.utc).date()
        by_action = {}
        by_domain = {}
        total = 0
        successes = 0
        daily = []

        for i in range(7):
            day = today - timedelta(days=i)
            day_str = day.strftime("%Y-%m-%d")
            log_path = self.log_dir / f"{day_str}.json"
            data = self._load_log(log_path)
            entries = data.get("entries", [])

            day_count = len(entries)
            total += day_count
            daily.append({"date": day_str, "count": day_count})

            for e in entries:
                at = e.get("action_type", "unknown")
                by_action[at] = by_action.get(at, 0) + 1

                dm = e.get("domain", "system")
                by_domain[dm] = by_domain.get(dm, 0) + 1

                if e.get("result") == "success":
                    successes += 1

        rate = round((successes / total * 100), 1) if total > 0 else 0.0
        top = max(by_action, key=by_action.get) if by_action else "none"

        start = (today - timedelta(days=6)).strftime("%Y-%m-%d")
        end = today.strftime("%Y-%m-%d")

        return {
            "period": f"{start} to {end}",
            "total_actions": total,
            "success_rate": rate,
            "by_action_type": by_action,
            "by_domain": by_domain,
            "top_action_type": top,
            "daily_breakdown": list(reversed(daily)),
        }

    def get_recent_entries(self, count: int = 10) -> list[dict]:
        """
        Return the last N audit entries from today's log.

        Parameters
        ----------
        count : int
            Number of entries to return (default 10)

        Returns
        -------
        list[dict] : Most recent entries, newest first
        """
        log_path = self._today_file()
        data = self._load_log(log_path)
        entries = data.get("entries", [])
        return list(reversed(entries[-count:]))


# ── Standalone test ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    logger = AuditLogger()
    print(f"Vault: {logger.vault}")
    print(f"Log dir: {logger.log_dir}")

    # Log a test action
    entry = logger.log_action(
        action_type="file_detect",
        actor="audit_logger",
        domain="system",
        target="test_entry",
        parameters={"test": True},
        approval_status="auto",
        result="success",
    )
    print(f"\nTest entry logged: {json.dumps(entry, indent=2)}")

    # Summary
    summary = logger.get_today_summary()
    print(f"\nToday's summary: {json.dumps(summary, indent=2)}")

    # Pending approvals
    pending = logger.get_pending_approvals()
    print(f"\nPending approvals: {len(pending)}")
    for p in pending:
        print(f"  {p['filename']} — {p['age_hours']}h old")

    # Weekly stats
    weekly = logger.get_weekly_stats()
    print(f"\nWeekly stats: {json.dumps(weekly, indent=2)}")
