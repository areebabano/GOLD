#!/usr/bin/env python3
"""
Error Recovery Handler — Gold Tier Agent Skill
===============================================
Centralised error classification, retry logic, and recovery strategies
for the AI Employee vault pipeline.

Error Strategies
----------------
  TRANSIENT     →  Retry with exponential backoff (network timeouts, rate limits)
  AUTH_ERROR    →  Pause skill + alert operator (credentials expired)
  LOGIC_ERROR   →  Move file to /Errors/Review for human inspection
  DATA_ERROR    →  Quarantine file in /Errors/Quarantine (malformed input)
  SYSTEM_ERROR  →  Attempt PM2 restart of the affected process

Usage:
    from error_handler import ErrorHandler
    handler = ErrorHandler()

    # Classify and handle
    handler.handle("TRANSIENT", context="SMTP timeout", file_path=Path("email.md"))

    # Retry decorator
    result = handler.with_retry(lambda: some_network_call(), max_attempts=3)
"""

import json
import logging
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    from dotenv import load_dotenv
    _VAULT_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"
    _SKILL_LOCAL_ENV = Path(__file__).resolve().parent / ".env"
    load_dotenv(_VAULT_ROOT_ENV)
    load_dotenv(_SKILL_LOCAL_ENV, override=True)
except ImportError:
    pass

# ── Audit Logger ─────────────────────────────────────────────────────────────
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Skills" / "Audit_Logger"))
from audit_logger import AuditLogger

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [%(levelname)-8s]  %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "error_handler.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("error_handler")


class ErrorHandler:
    """
    Gold Tier error classifier and recovery engine.

    Strategies
    ----------
    TRANSIENT    : retry with exponential backoff (5s, 15s, 45s)
    AUTH_ERROR   : pause the skill, write alert to /Errors/Review
    LOGIC_ERROR  : move offending file to /Errors/Review
    DATA_ERROR   : quarantine file in /Errors/Quarantine
    SYSTEM_ERROR : attempt pm2 restart of the process
    """

    STRATEGIES = {
        "TRANSIENT":    "retry",
        "AUTH_ERROR":   "pause",
        "LOGIC_ERROR":  "review",
        "DATA_ERROR":   "quarantine",
        "SYSTEM_ERROR": "restart",
    }

    # Exponential backoff delays in seconds
    BACKOFF_DELAYS = [5, 15, 45]

    def __init__(self, vault_path: str | Path | None = None):
        self.vault = Path(
            vault_path
            or os.getenv("VAULT_PATH", str(Path(__file__).resolve().parents[2]))
        ).resolve()

        self.errors_dir     = self.vault / "Errors"
        self.review_dir     = self.errors_dir / "Review"
        self.quarantine_dir = self.errors_dir / "Quarantine"
        self.logs_dir       = self.vault / "Logs"
        self.dashboard      = self.vault / "Dashboard.md"

        # Ensure directories exist
        for d in [self.errors_dir, self.review_dir, self.quarantine_dir, self.logs_dir]:
            d.mkdir(parents=True, exist_ok=True)

        self.audit = AuditLogger(vault_path=str(self.vault))

    # ── Public API ────────────────────────────────────────────────────────────

    def handle(
        self,
        error_type: str,
        context: str = "",
        file_path: Path | None = None,
        process_name: str = "",
    ) -> dict:
        """
        Classify an error and execute the appropriate recovery strategy.

        Parameters
        ----------
        error_type    : One of TRANSIENT, AUTH_ERROR, LOGIC_ERROR, DATA_ERROR, SYSTEM_ERROR
        context       : Human-readable description of what went wrong
        file_path     : Optional path to the file that triggered the error
        process_name  : PM2 process name (used for SYSTEM_ERROR restart)

        Returns
        -------
        dict with keys: strategy, action_taken, success, details
        """
        strategy = self.STRATEGIES.get(error_type.upper(), "review")
        log.warning(
            "Error [%s] strategy=%s  context='%s'  file=%s",
            error_type, strategy, context,
            file_path.name if file_path else "—",
        )

        result = {"error_type": error_type, "strategy": strategy, "context": context}

        if strategy == "retry":
            result.update(self._handle_retry(context, file_path))
        elif strategy == "pause":
            result.update(self._handle_pause(context, file_path, process_name))
        elif strategy == "review":
            result.update(self._handle_review(context, file_path))
        elif strategy == "quarantine":
            result.update(self._handle_quarantine(context, file_path))
        elif strategy == "restart":
            result.update(self._handle_restart(context, process_name))
        else:
            result.update({"action_taken": "unknown", "success": False})

        # Log to vault and audit
        self._vault_log(error_type, strategy, context, file_path, result)
        self.audit.log_action(
            action_type="error_recovery",
            actor="error_handler",
            domain="system",
            target=file_path.name if file_path else process_name or "unknown",
            parameters={
                "error_type": error_type,
                "strategy": strategy,
                "context": context,
            },
            result="success" if result.get("success") else "failed",
            error=context if not result.get("success") else None,
        )

        return result

    def with_retry(self, func, max_attempts: int = 3, error_context: str = ""):
        """
        Execute `func` with exponential backoff retry.

        Parameters
        ----------
        func          : Callable that returns a result (no arguments)
        max_attempts  : Maximum number of attempts (default 3)
        error_context : Description for logging

        Returns
        -------
        The return value of func() on success.

        Raises
        ------
        The last exception if all attempts fail.
        """
        last_exc = None
        for attempt in range(1, max_attempts + 1):
            try:
                result = func()
                if attempt > 1:
                    log.info(
                        "Retry succeeded on attempt %d/%d: %s",
                        attempt, max_attempts, error_context or "operation",
                    )
                return result
            except Exception as exc:
                last_exc = exc
                if attempt < max_attempts:
                    delay = self.BACKOFF_DELAYS[min(attempt - 1, len(self.BACKOFF_DELAYS) - 1)]
                    log.warning(
                        "Attempt %d/%d failed (%s). Retrying in %ds … [%s]",
                        attempt, max_attempts, exc, delay, error_context,
                    )
                    time.sleep(delay)
                else:
                    log.error(
                        "All %d attempts failed for '%s': %s",
                        max_attempts, error_context, exc,
                    )

        # All attempts exhausted — handle as transient error
        self.handle("TRANSIENT", context=f"All {max_attempts} retries exhausted: {last_exc}")
        raise last_exc  # type: ignore[misc]

    # ── Strategy implementations ──────────────────────────────────────────────

    def _handle_retry(self, context: str, file_path: Path | None) -> dict:
        """Log retry intent. Actual retry is done by with_retry()."""
        log.info("RETRY strategy — caller should use with_retry() for backoff")
        return {
            "action_taken": "retry_logged",
            "success": True,
            "details": "Retry advisory logged; caller should invoke with_retry()",
        }

    def _handle_pause(self, context: str, file_path: Path | None, process_name: str) -> dict:
        """Create alert file in /Errors/Review and optionally stop the PM2 process."""
        alert_name = f"ALERT_AUTH_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.md"
        alert_path = self.review_dir / alert_name

        alert_content = (
            f"---\n"
            f"type: auth_alert\n"
            f"created: {self._utc_now()}\n"
            f"process: {process_name}\n"
            f"status: needs_attention\n"
            f"---\n\n"
            f"## Authentication Error Alert\n\n"
            f"**Process:** {process_name or 'unknown'}\n"
            f"**Time:** {self._utc_now()}\n"
            f"**Context:** {context}\n\n"
            f"### Action Required\n\n"
            f"1. Check and refresh credentials in `.env`\n"
            f"2. Restart the affected process: `pm2 restart {process_name}`\n"
        )
        alert_path.write_text(alert_content, encoding="utf-8")
        log.warning("AUTH alert written: %s", alert_name)

        # Optionally stop the PM2 process to prevent cascading failures
        stopped = False
        if process_name:
            try:
                subprocess.run(
                    f"pm2 stop {process_name}",
                    shell=True, capture_output=True, text=True, timeout=15,
                )
                log.warning("PM2 process '%s' stopped due to auth error", process_name)
                stopped = True
            except Exception as exc:
                log.error("Failed to stop PM2 process '%s': %s", process_name, exc)

        self._update_dashboard_flag("HIGH", "AUTH", f"{process_name}: {context}")

        return {
            "action_taken": "pause",
            "success": True,
            "details": f"Alert created: {alert_name}" + (f"; process '{process_name}' stopped" if stopped else ""),
        }

    def _handle_review(self, context: str, file_path: Path | None) -> dict:
        """Move the offending file to /Errors/Review for human inspection."""
        if file_path and file_path.exists():
            dest = self.review_dir / file_path.name
            if dest.exists():
                stem = file_path.stem
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                dest = self.review_dir / f"{stem}_{ts}{file_path.suffix}"
            shutil.move(str(file_path), str(dest))
            log.info("File moved to Review: %s → %s", file_path.name, dest.name)
            return {
                "action_taken": "moved_to_review",
                "success": True,
                "details": f"File moved to /Errors/Review/{dest.name}",
            }

        log.warning("No file to move for LOGIC_ERROR — logging only")
        return {
            "action_taken": "logged_only",
            "success": True,
            "details": f"No file provided; error logged: {context}",
        }

    def _handle_quarantine(self, context: str, file_path: Path | None) -> dict:
        """Move malformed file to /Errors/Quarantine."""
        if file_path and file_path.exists():
            dest = self.quarantine_dir / file_path.name
            if dest.exists():
                stem = file_path.stem
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                dest = self.quarantine_dir / f"{stem}_{ts}{file_path.suffix}"
            shutil.move(str(file_path), str(dest))
            log.info("File quarantined: %s → %s", file_path.name, dest.name)
            return {
                "action_taken": "quarantined",
                "success": True,
                "details": f"File quarantined: /Errors/Quarantine/{dest.name}",
            }

        log.warning("No file to quarantine for DATA_ERROR — logging only")
        return {
            "action_taken": "logged_only",
            "success": True,
            "details": f"No file provided; error logged: {context}",
        }

    def _handle_restart(self, context: str, process_name: str) -> dict:
        """Attempt to restart the PM2 process."""
        if not process_name:
            log.error("SYSTEM_ERROR but no process_name provided")
            return {
                "action_taken": "no_process",
                "success": False,
                "details": "Cannot restart — no process name specified",
            }

        try:
            result = subprocess.run(
                f"pm2 restart {process_name}",
                shell=True, capture_output=True, text=True, timeout=30,
            )
            if result.returncode == 0:
                log.info("PM2 process '%s' restarted successfully", process_name)
                return {
                    "action_taken": "restarted",
                    "success": True,
                    "details": f"PM2 restart '{process_name}' succeeded",
                }
            else:
                log.error("PM2 restart failed: %s", result.stderr)
                return {
                    "action_taken": "restart_failed",
                    "success": False,
                    "details": f"PM2 restart failed: {result.stderr.strip()}",
                }
        except Exception as exc:
            log.error("Failed to restart '%s': %s", process_name, exc)
            return {
                "action_taken": "restart_error",
                "success": False,
                "details": str(exc),
            }

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _utc_now(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _vault_log(
        self,
        error_type: str,
        strategy: str,
        context: str,
        file_path: Path | None,
        result: dict,
    ) -> None:
        """Append error event to /Logs/YYYY-MM-DD.json."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        log_file = self.logs_dir / f"{today}.json"

        if log_file.exists():
            try:
                data = json.loads(log_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                data = {"log_date": today, "tier": "Gold", "entries": []}
        else:
            data = {"log_date": today, "tier": "Gold", "entries": []}

        if "entries" not in data or not isinstance(data.get("entries"), list):
            data["entries"] = []

        entry = {
            "timestamp": self._utc_now(),
            "level": "ERROR",
            "component": "ErrorHandler",
            "event": f"error_{strategy}",
            "error_type": error_type,
            "file": file_path.name if file_path else "—",
            "context": context,
            "action_taken": result.get("action_taken", "unknown"),
            "status": "success" if result.get("success") else "failed",
            "actor": "Error Handler (Gold Tier)",
        }

        data["entries"].append(entry)
        log_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _update_dashboard_flag(self, priority: str, flag: str, details: str) -> None:
        """Add a flag/alert row to Dashboard.md."""
        import re
        if not self.dashboard.exists():
            return

        text = self.dashboard.read_text(encoding="utf-8")
        now = self._utc_now()

        new_row = f"| {priority} | {flag} | {details} |"
        # Insert after the Flags & Alerts header row
        sentinel = "| Priority | Flag | Details |"
        if sentinel in text:
            # Find the separator line after the header
            parts = text.split(sentinel, 1)
            if len(parts) == 2:
                # Find end of separator line (|---|---|---|)
                sep_end = parts[1].find("\n", parts[1].find("|---"))
                if sep_end != -1:
                    insert_pos = len(parts[0]) + len(sentinel) + sep_end + 1
                    text = text[:insert_pos] + "\n" + new_row + text[insert_pos:]

        text = re.sub(r"\*\*Last Updated:\*\* .+", f"**Last Updated:** {now}", text)
        self.dashboard.write_text(text, encoding="utf-8")


# ── Module-level convenience ─────────────────────────────────────────────────
_handler: ErrorHandler | None = None


def get_handler() -> ErrorHandler:
    """Return a module-level singleton ErrorHandler."""
    global _handler
    if _handler is None:
        _handler = ErrorHandler()
    return _handler
