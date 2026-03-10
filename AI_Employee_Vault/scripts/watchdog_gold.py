#!/usr/bin/env python3
"""
Gold Tier Watchdog — PM2 Process Monitor
=========================================
Monitors all PM2-managed processes every 60 seconds.

Features
--------
- Detects stopped/errored processes and auto-restarts them.
- Crash-loop detection: if a process restarts 3+ times in 10 minutes, raises ALERT
  and stops auto-restarting that process to prevent infinite loops.
- Updates /System_Status.md with current process health.
- Logs all events to /Logs/YYYY-MM-DD.json and Dashboard.md.

Usage:
    python watchdog_gold.py           # single check
    python watchdog_gold.py --watch   # continuous monitoring (PM2-managed)
"""

import argparse
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    from dotenv import load_dotenv
    _VAULT_ROOT_ENV = Path(__file__).resolve().parents[1] / ".env"
    load_dotenv(_VAULT_ROOT_ENV)
except ImportError:
    pass

# ── Audit Logger ─────────────────────────────────────────────────────────────
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Skills" / "Audit_Logger"))
from audit_logger import AuditLogger
audit = AuditLogger()

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [%(levelname)-8s]  %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "watchdog_gold.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("watchdog_gold")

# ── Configuration ─────────────────────────────────────────────────────────────
VAULT_PATH     = Path(os.getenv("VAULT_PATH", str(Path(__file__).resolve().parent.parent))).resolve()
POLL_INTERVAL  = int(os.getenv("WATCHDOG_POLL_INTERVAL", "60"))
ACTOR          = "Watchdog (Gold Tier)"

EXPECTED_PROCESSES = [
    "file-watcher",
    "gmail-watcher",
    "approval-gate",
    "approval-watcher",
    "domain-router",
]

# Crash-loop detection thresholds
CRASH_WINDOW_SECONDS = 600   # 10 minutes
CRASH_THRESHOLD      = 3     # 3 restarts in window = crash loop

# Paths
SYSTEM_STATUS  = VAULT_PATH / "System_Status.md"
DASHBOARD      = VAULT_PATH / "Dashboard.md"
LOGS_DIR       = VAULT_PATH / "Logs"
ERRORS_DIR     = VAULT_PATH / "Errors" / "Review"

# Restart history: {process_name: [timestamp, ...]}
_restart_history: dict[str, list[float]] = {}

# Processes flagged as crash-looping (skip auto-restart)
_crash_looping: set[str] = set()


# ── PM2 helpers ───────────────────────────────────────────────────────────────

def pm2_jlist() -> list[dict]:
    """Get PM2 process list as parsed JSON."""
    import subprocess
    try:
        result = subprocess.run(
            "pm2 jlist",
            shell=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        if result.returncode != 0:
            log.error("pm2 jlist failed: %s", result.stderr.strip())
            return []
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        log.error("pm2 jlist returned invalid JSON: %s", exc)
        return []
    except Exception as exc:
        log.error("pm2 jlist error: %s", exc)
        return []


def pm2_restart(process_name: str) -> bool:
    """Restart a PM2 process. Returns True on success."""
    import subprocess
    try:
        result = subprocess.run(
            f"pm2 restart {process_name}",
            shell=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return result.returncode == 0
    except Exception as exc:
        log.error("Failed to restart '%s': %s", process_name, exc)
        return False


# ── Crash-loop detection ─────────────────────────────────────────────────────

def record_restart(process_name: str) -> bool:
    """
    Record a restart event and check for crash loops.
    Returns True if the process is now considered crash-looping.
    """
    now = time.time()
    if process_name not in _restart_history:
        _restart_history[process_name] = []

    _restart_history[process_name].append(now)

    # Prune old entries outside the window
    cutoff = now - CRASH_WINDOW_SECONDS
    _restart_history[process_name] = [
        t for t in _restart_history[process_name] if t >= cutoff
    ]

    if len(_restart_history[process_name]) >= CRASH_THRESHOLD:
        _crash_looping.add(process_name)
        log.critical(
            "CRASH LOOP detected: '%s' restarted %d times in %d seconds!",
            process_name,
            len(_restart_history[process_name]),
            CRASH_WINDOW_SECONDS,
        )
        return True

    return False


# ── Vault logging ────────────────────────────────────────────────────────────

def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def vault_log(event: str, process_name: str, details: str = "") -> None:
    """Append a watchdog entry to /Logs/YYYY-MM-DD.json."""
    LOGS_DIR.mkdir(exist_ok=True)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log_file = LOGS_DIR / f"{today}.json"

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
        "timestamp": utc_now(),
        "level": "WARN" if "crash" in event.lower() else "INFO",
        "component": "Watchdog",
        "event": event,
        "process": process_name,
        "status": "alert" if "crash" in event.lower() else "success",
        "actor": ACTOR,
    }
    if details:
        entry["details"] = details

    data["entries"].append(entry)
    log_file.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ── System_Status.md writer ──────────────────────────────────────────────────

def update_system_status(processes: list[dict]) -> None:
    """Rewrite System_Status.md with current process table and queue depths."""
    now = utc_now()

    # Build process rows
    proc_map = {p.get("name", ""): p for p in processes}
    rows = []
    for name in EXPECTED_PROCESSES:
        p = proc_map.get(name)
        if p:
            pm2_env = p.get("pm2_env", {})
            status = pm2_env.get("status", "unknown")
            restarts = pm2_env.get("restart_time", 0)
            uptime_ms = pm2_env.get("pm_uptime", 0)
            if uptime_ms:
                up_secs = (time.time() * 1000 - uptime_ms) / 1000
                if up_secs >= 3600:
                    uptime_str = f"{up_secs/3600:.1f}h"
                elif up_secs >= 60:
                    uptime_str = f"{up_secs/60:.0f}m"
                else:
                    uptime_str = f"{up_secs:.0f}s"
            else:
                uptime_str = "—"
            cpu = p.get("monit", {}).get("cpu", 0)
            mem_bytes = p.get("monit", {}).get("memory", 0)
            mem_mb = f"{mem_bytes / 1048576:.1f}" if mem_bytes else "0"

            crash_flag = " CRASH-LOOP" if name in _crash_looping else ""
            rows.append(
                f"| {name} | {status}{crash_flag} | {restarts} | {uptime_str} | {cpu}% | {mem_mb} MB |"
            )
        else:
            rows.append(f"| {name} | NOT FOUND | — | — | — | — |")

    process_table = "\n".join(rows)

    # Queue depths
    queue_dirs = {
        "Drop_Folder":      VAULT_PATH / "Drop_Folder",
        "Needs_Action":     VAULT_PATH / "Needs_Action",
        "Plans":            VAULT_PATH / "Plans",
        "Pending_Approval": VAULT_PATH / "Pending_Approval",
        "Approved":         VAULT_PATH / "Approved",
        "In_Progress":      VAULT_PATH / "In_Progress",
        "Done":             VAULT_PATH / "Done",
        "Errors/Review":    VAULT_PATH / "Errors" / "Review",
        "Errors/Quarantine": VAULT_PATH / "Errors" / "Quarantine",
    }

    queue_rows = []
    for label, path in queue_dirs.items():
        if path.exists():
            count = sum(
                1 for f in path.iterdir()
                if f.is_file() and not f.name.startswith(".")
            )
        else:
            count = 0
        queue_rows.append(f"| {label} | {count} |")

    queue_table = "\n".join(queue_rows)

    # Alerts
    alert_lines = []
    if _crash_looping:
        for name in sorted(_crash_looping):
            alert_lines.append(f"- **CRITICAL:** `{name}` is crash-looping — auto-restart disabled")
    if not alert_lines:
        alert_lines.append("- No active alerts")

    alerts = "\n".join(alert_lines)

    content = f"""# System Status — Gold Tier

**Last Updated:** {now}
**Monitor:** Watchdog Gold (PM2)
**Poll Interval:** {POLL_INTERVAL}s

---

## Process Health

| Process | Status | Restarts | Uptime | CPU | Memory |
|---------|--------|----------|--------|-----|--------|
{process_table}

---

## Queue Depths

| Queue | Count |
|-------|-------|
{queue_table}

---

## Active Alerts

{alerts}

---

*Auto-generated by {ACTOR} — {now}*
"""

    SYSTEM_STATUS.write_text(content, encoding="utf-8")
    log.info("System_Status.md updated")


# ── Dashboard flag ────────────────────────────────────────────────────────────

def update_dashboard_alert(process_name: str, alert_type: str) -> None:
    """Insert an alert row in Dashboard.md Flags & Alerts section."""
    if not DASHBOARD.exists():
        return

    text = DASHBOARD.read_text(encoding="utf-8")
    now = utc_now()

    new_row = f"| CRITICAL | CRASH_LOOP | {process_name}: {alert_type} — auto-restart disabled |"
    sentinel = "| Priority | Flag | Details |"
    if sentinel in text:
        parts = text.split(sentinel, 1)
        if len(parts) == 2:
            sep_idx = parts[1].find("|---")
            if sep_idx != -1:
                sep_end = parts[1].find("\n", sep_idx)
                if sep_end != -1:
                    insert_pos = len(parts[0]) + len(sentinel) + sep_end + 1
                    text = text[:insert_pos] + "\n" + new_row + text[insert_pos:]

    text = re.sub(r"\*\*Last Updated:\*\* .+", f"**Last Updated:** {now}", text)
    DASHBOARD.write_text(text, encoding="utf-8")


# ── Write crash alert file ────────────────────────────────────────────────────

def write_crash_alert(process_name: str) -> None:
    """Write a crash-loop alert file to /Errors/Review."""
    ERRORS_DIR.mkdir(parents=True, exist_ok=True)

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    alert_path = ERRORS_DIR / f"ALERT_CRASH_LOOP_{process_name}_{ts}.md"

    content = f"""---
type: crash_loop_alert
process: {process_name}
created: {utc_now()}
status: needs_attention
---

## Crash Loop Alert

**Process:** `{process_name}`
**Detected:** {utc_now()}
**Threshold:** {CRASH_THRESHOLD} restarts in {CRASH_WINDOW_SECONDS // 60} minutes

### Action Required

1. Check process logs: `pm2 logs {process_name} --lines 50`
2. Fix the underlying issue
3. Restart manually: `pm2 restart {process_name}`
"""

    alert_path.write_text(content, encoding="utf-8")
    log.warning("Crash alert written: %s", alert_path.name)


# ── Core check ───────────────────────────────────────────────────────────────

def check_processes() -> dict:
    """
    Run one health check cycle.
    Returns summary: {total, online, stopped, restarted, crash_loops}
    """
    processes = pm2_jlist()

    if not processes:
        log.warning("No PM2 processes found or pm2 unavailable")
        return {"total": 0, "online": 0, "stopped": 0, "restarted": 0, "crash_loops": 0}

    proc_map = {p.get("name", ""): p for p in processes}
    summary = {"total": len(EXPECTED_PROCESSES), "online": 0, "stopped": 0, "restarted": 0, "crash_loops": 0}

    for name in EXPECTED_PROCESSES:
        p = proc_map.get(name)
        if not p:
            log.warning("Expected process '%s' not found in PM2", name)
            summary["stopped"] += 1
            continue

        status = p.get("pm2_env", {}).get("status", "unknown")

        if status == "online":
            summary["online"] += 1
        elif status in ("stopped", "errored"):
            log.warning("Process '%s' is %s", name, status)
            summary["stopped"] += 1

            if name in _crash_looping:
                log.warning("Skipping auto-restart for crash-looping process '%s'", name)
                summary["crash_loops"] += 1
                continue

            # Attempt auto-restart
            log.info("Attempting auto-restart of '%s'...", name)
            if pm2_restart(name):
                summary["restarted"] += 1
                vault_log("process_auto_restart", name, f"Restarted from status: {status}")
                audit.log_action(
                    action_type="process_restart",
                    actor="watchdog_gold",
                    domain="system",
                    target=name,
                    parameters={"previous_status": status},
                    result="success",
                )

                # Check for crash loop
                if record_restart(name):
                    summary["crash_loops"] += 1
                    write_crash_alert(name)
                    update_dashboard_alert(name, "crash loop detected")
                    vault_log("crash_loop_detected", name, f"{CRASH_THRESHOLD} restarts in {CRASH_WINDOW_SECONDS}s")
                    audit.log_action(
                        action_type="crash_loop_detected",
                        actor="watchdog_gold",
                        domain="system",
                        target=name,
                        result="alert",
                    )
            else:
                log.error("Failed to restart '%s'", name)
                vault_log("process_restart_failed", name)
        else:
            log.info("Process '%s' status: %s", name, status)
            summary["online"] += 1  # launching, etc. treated as online

    # Update System_Status.md
    update_system_status(processes)

    return summary


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Gold Tier Watchdog — PM2 Process Monitor")
    parser.add_argument("--watch", action="store_true", help="Run continuously")
    args = parser.parse_args()

    log.info("=" * 62)
    log.info("  Gold Tier Watchdog — PM2 Process Monitor")
    log.info("  Vault          : %s", VAULT_PATH)
    log.info("  Processes      : %s", ", ".join(EXPECTED_PROCESSES))
    log.info("  Poll interval  : %ds", POLL_INTERVAL)
    log.info("  Crash threshold: %d restarts in %ds", CRASH_THRESHOLD, CRASH_WINDOW_SECONDS)
    log.info("=" * 62)

    if args.watch:
        log.info("Watch mode — press Ctrl+C to stop.")
        try:
            while True:
                summary = check_processes()
                log.info(
                    "Check: %d/%d online, %d restarted, %d crash-loops",
                    summary["online"], summary["total"],
                    summary["restarted"], summary["crash_loops"],
                )
                time.sleep(POLL_INTERVAL)
        except KeyboardInterrupt:
            log.info("\nStopped by user.")
    else:
        summary = check_processes()
        log.info(
            "Single check: %d/%d online, %d restarted, %d crash-loops",
            summary["online"], summary["total"],
            summary["restarted"], summary["crash_loops"],
        )


if __name__ == "__main__":
    main()
