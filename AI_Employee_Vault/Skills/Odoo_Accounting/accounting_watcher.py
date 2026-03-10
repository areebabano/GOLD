#!/usr/bin/env python3
"""
Accounting Watcher — Gold Tier Agent Skill
============================================
Runs nightly at 11 PM (Windows Task Scheduler) to:

1. Call Odoo MCP tools for monthly revenue and overdue invoices
2. Save to /Accounting/Current_Month.md
3. Create /Needs_Action/Business/OVERDUE_<client>.md for invoices >30 days
4. Sync /Accounting/Offline_Queue/ on successful connection
5. Update Dashboard.md with accounting data

DRY_RUN mode (default: True)
-----------------------------
Uses sample data matching Odoo MCP DRY_RUN output.
Set ODOO_DRY_RUN=false in .env for live Odoo queries.

Usage:
    python accounting_watcher.py          # single pass
    python accounting_watcher.py --watch  # continuous (not typical)
"""

import argparse
import json
import logging
import os
import re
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
audit = AuditLogger()

# ── Error Handler ────────────────────────────────────────────────────────────
_sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Skills" / "Error_Recovery"))
from error_handler import ErrorHandler
error_handler = ErrorHandler()

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [%(levelname)-8s]  %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "accounting_watcher.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("accounting_watcher")

# ── Configuration ─────────────────────────────────────────────────────────────
VAULT_PATH = Path(os.getenv(
    "VAULT_PATH",
    str(Path(__file__).resolve().parents[2]),
)).resolve()

ACCOUNTING_DIR    = VAULT_PATH / "Accounting"
OFFLINE_QUEUE     = ACCOUNTING_DIR / "Offline_Queue"
NEEDS_ACTION_BIZ  = VAULT_PATH / "Needs_Action" / "Business"
BUSINESS_DIR      = VAULT_PATH / "Business"
LOGS_DIR          = VAULT_PATH / "Logs"
DASHBOARD         = VAULT_PATH / "Dashboard.md"
GOALS_PATH        = VAULT_PATH / "Business_Goals.md"

DRY_RUN = os.getenv("ODOO_DRY_RUN", "true").lower() == "true"
ODOO_URL = os.getenv("ODOO_URL", "http://localhost:8069")

ACTOR = "Accounting Watcher (Gold Tier)"

# Ensure directories
for d in [ACCOUNTING_DIR, OFFLINE_QUEUE, NEEDS_ACTION_BIZ, BUSINESS_DIR, LOGS_DIR]:
    d.mkdir(parents=True, exist_ok=True)


# ── Odoo MCP client (calls via subprocess or direct sample data) ──────────

def call_odoo_mcp(tool_name: str, args: dict) -> dict:
    """
    Call an Odoo MCP tool.

    In DRY_RUN mode: returns sample data matching the MCP server's DRY_RUN output.
    In live mode: invokes the MCP server via Node.js subprocess.
    """
    if DRY_RUN:
        return _dry_run_handler(tool_name, args)

    # Live mode: call the MCP server via a JSON-RPC style subprocess
    # This approach works without needing the MCP SDK in Python
    mcp_script = VAULT_PATH / "MCP_Servers" / "odoo_mcp" / "index.js"

    if not mcp_script.exists():
        log.error("Odoo MCP server not found at %s", mcp_script)
        return {"success": False, "error": "MCP server not installed"}

    # For nightly batch operations, we use direct JSON-RPC to Odoo
    # rather than spawning the MCP server (which uses stdio transport)
    return _direct_odoo_call(tool_name, args)


def _dry_run_handler(tool_name: str, args: dict) -> dict:
    """Return sample data for DRY_RUN mode."""
    now = datetime.now(timezone.utc)

    if tool_name == "get_monthly_revenue":
        month = args.get("month", now.month)
        year = args.get("year", now.year)
        return {
            "month": month,
            "year": year,
            "income": 8450.00,
            "expenses": 3200.00,
            "net": 5250.00,
            "invoice_count": 12,
            "expense_count": 8,
            "currency": "USD",
            "source": "DRY_RUN sample data",
        }

    elif tool_name == "get_overdue_invoices":
        return {
            "invoices": [
                {
                    "id": 1001,
                    "name": "INV/2026/0042",
                    "partner": "Acme Corp",
                    "amount_total": 2500.00,
                    "amount_residual": 2500.00,
                    "date_invoice": "2026-01-15",
                    "date_due": "2026-02-14",
                    "days_overdue": 20,
                    "state": "posted",
                },
                {
                    "id": 1002,
                    "name": "INV/2026/0038",
                    "partner": "GlobalTech Ltd",
                    "amount_total": 4800.00,
                    "amount_residual": 4800.00,
                    "date_invoice": "2026-01-05",
                    "date_due": "2026-02-04",
                    "days_overdue": 30,
                    "state": "posted",
                },
            ],
            "count": 2,
            "dry_run": True,
        }

    elif tool_name == "get_expense_summary":
        month = args.get("month", now.month)
        year = args.get("year", now.year)
        return {
            "month": month,
            "year": year,
            "total": 3200.00,
            "by_category": [
                {"category": "Software & SaaS", "amount": 850.00, "count": 4},
                {"category": "Cloud Infrastructure", "amount": 1200.00, "count": 2},
                {"category": "Office Supplies", "amount": 350.00, "count": 5},
                {"category": "Marketing", "amount": 500.00, "count": 3},
                {"category": "Travel", "amount": 300.00, "count": 1},
            ],
            "currency": "USD",
            "source": "DRY_RUN sample data",
        }

    elif tool_name == "get_partner_list":
        return {
            "partners": [
                {"id": 1, "name": "Acme Corp", "email": "billing@acme.com"},
                {"id": 2, "name": "GlobalTech Ltd", "email": "accounts@globaltech.com"},
                {"id": 3, "name": "StartupXYZ", "email": "finance@startupxyz.io"},
            ],
            "count": 3,
            "dry_run": True,
        }

    return {"success": False, "error": f"Unknown tool: {tool_name}"}


def _direct_odoo_call(tool_name: str, args: dict) -> dict:
    """Direct JSON-RPC call to Odoo (for live mode batch operations)."""
    import urllib.request
    import urllib.error

    odoo_db   = os.getenv("ODOO_DB", "")
    odoo_user = os.getenv("ODOO_USERNAME", "admin")
    odoo_pass = os.getenv("ODOO_PASSWORD", "admin")

    if not odoo_db:
        return {"success": False, "error": "ODOO_DB not set in .env"}

    def _rpc(service, method, rpc_args):
        payload = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "call",
            "params": {"service": service, "method": method, "args": rpc_args},
        }).encode()

        req = urllib.request.Request(
            f"{ODOO_URL}/jsonrpc",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())

        if data.get("error"):
            err = data["error"]
            raise Exception(err.get("data", {}).get("message", str(err)))

        return data.get("result")

    try:
        # Authenticate
        uid = _rpc("common", "authenticate", [odoo_db, odoo_user, odoo_pass, {}])
        if not uid:
            return {"success": False, "error": "Odoo auth failed"}

        def odoo_call(model, method, call_args=None, kwargs=None):
            return _rpc("object", "execute_kw", [
                odoo_db, uid, odoo_pass, model, method,
                call_args or [], kwargs or {},
            ])

        now = datetime.now(timezone.utc)

        if tool_name == "get_monthly_revenue":
            month = args.get("month", now.month)
            year = args.get("year", now.year)
            start = f"{year}-{month:02d}-01"
            end_m = month + 1 if month < 12 else 1
            end_y = year if month < 12 else year + 1
            end = f"{end_y}-{end_m:02d}-01"

            invoices = odoo_call("account.move", "search_read", [
                [["move_type", "=", "out_invoice"], ["state", "=", "posted"],
                 ["invoice_date", ">=", start], ["invoice_date", "<", end]]
            ], {"fields": ["amount_total"]})
            income = sum(i.get("amount_total", 0) for i in invoices)

            bills = odoo_call("account.move", "search_read", [
                [["move_type", "=", "in_invoice"], ["state", "=", "posted"],
                 ["invoice_date", ">=", start], ["invoice_date", "<", end]]
            ], {"fields": ["amount_total"]})
            expenses = sum(b.get("amount_total", 0) for b in bills)

            return {
                "month": month, "year": year,
                "income": round(income, 2), "expenses": round(expenses, 2),
                "net": round(income - expenses, 2),
                "invoice_count": len(invoices), "expense_count": len(bills),
                "currency": "USD",
            }

        elif tool_name == "get_overdue_invoices":
            from datetime import timedelta
            cutoff = (now - timedelta(days=30)).strftime("%Y-%m-%d")

            invoices = odoo_call("account.move", "search_read", [
                [["move_type", "=", "out_invoice"], ["state", "=", "posted"],
                 ["payment_state", "in", ["not_paid", "partial"]],
                 ["invoice_date_due", "<", cutoff]]
            ], {"fields": ["name", "partner_id", "amount_total",
                           "amount_residual", "invoice_date", "invoice_date_due"]})

            results = []
            for inv in invoices:
                due = datetime.strptime(inv["invoice_date_due"], "%Y-%m-%d")
                days = (now.replace(tzinfo=None) - due).days
                results.append({
                    "id": inv["id"],
                    "name": inv["name"],
                    "partner": inv["partner_id"][1] if isinstance(inv["partner_id"], list) else "Unknown",
                    "amount_total": inv["amount_total"],
                    "amount_residual": inv["amount_residual"],
                    "date_invoice": inv["invoice_date"],
                    "date_due": inv["invoice_date_due"],
                    "days_overdue": days,
                })
            return {"invoices": results, "count": len(results)}

        elif tool_name == "get_expense_summary":
            month = args.get("month", now.month)
            year = args.get("year", now.year)
            start = f"{year}-{month:02d}-01"
            end_m = month + 1 if month < 12 else 1
            end_y = year if month < 12 else year + 1
            end = f"{end_y}-{end_m:02d}-01"

            bills = odoo_call("account.move", "search_read", [
                [["move_type", "=", "in_invoice"], ["state", "=", "posted"],
                 ["invoice_date", ">=", start], ["invoice_date", "<", end]]
            ], {"fields": ["amount_total"]})
            total = sum(b.get("amount_total", 0) for b in bills)

            return {
                "month": month, "year": year,
                "total": round(total, 2),
                "by_category": [{"category": "General", "amount": round(total, 2), "count": len(bills)}],
                "currency": "USD",
            }

        return {"success": False, "error": f"Unknown tool: {tool_name}"}

    except Exception as exc:
        log.error("Odoo direct call failed: %s", exc)
        # Save to offline queue for retry
        _save_offline(tool_name, args, str(exc))
        return {"success": False, "error": str(exc), "offline_queued": True}


def _save_offline(action: str, params: dict, error: str) -> str:
    """Save failed operation to /Accounting/Offline_Queue/."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"OFFLINE_ODOO_{action}_{ts}.json"
    filepath = OFFLINE_QUEUE / filename

    filepath.write_text(json.dumps({
        "action": action,
        "params": params,
        "error": error,
        "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "pending_retry",
    }, indent=2), encoding="utf-8")

    log.warning("Saved to offline queue: %s", filename)
    return filename


# ── Revenue target from Business_Goals.md ─────────────────────────────────

def get_revenue_target() -> float:
    """Extract monthly revenue target from Business_Goals.md."""
    if not GOALS_PATH.exists():
        return 10000.00  # default

    text = GOALS_PATH.read_text(encoding="utf-8")
    # Look for patterns like "$10,000" or "10000" near "monthly" and "target/revenue"
    m = re.search(
        r"monthly.*?(?:target|revenue|goal).*?\$?([\d,]+)",
        text, re.IGNORECASE,
    )
    if m:
        try:
            return float(m.group(1).replace(",", ""))
        except ValueError:
            pass

    # Fallback: look for any dollar amount near "target"
    m = re.search(r"\$(\d[\d,]*)", text)
    if m:
        try:
            return float(m.group(1).replace(",", ""))
        except ValueError:
            pass

    return 10000.00


# ── Current_Month.md writer ───────────────────────────────────────────────

def write_current_month(revenue: dict, expenses: dict, overdue: dict) -> Path:
    """Generate /Accounting/Current_Month.md with Odoo data."""
    now = datetime.now(timezone.utc)
    now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    month_name = now.strftime("%B %Y")
    target = get_revenue_target()
    dry_tag = " [DRY_RUN]" if DRY_RUN else ""

    income = revenue.get("income", 0)
    exp_total = revenue.get("expenses", 0)
    net = revenue.get("net", 0)
    pct = (income / target * 100) if target > 0 else 0

    # Expense categories
    categories = expenses.get("by_category", [])
    cat_rows = []
    for c in categories:
        cat_rows.append(f"| {c['category']} | ${c['amount']:,.2f} | {c['count']} |")
    cat_table = "\n".join(cat_rows) or "| — | $0.00 | 0 |"

    # Top expense category
    top_cat = max(categories, key=lambda c: c["amount"])["category"] if categories else "None"

    # Overdue invoices
    overdue_list = overdue.get("invoices", [])
    overdue_rows = []
    for inv in overdue_list:
        overdue_rows.append(
            f"| {inv['name']} | {inv['partner']} | "
            f"${inv['amount_residual']:,.2f} | {inv['date_due']} | "
            f"{inv['days_overdue']}d |"
        )
    overdue_table = "\n".join(overdue_rows) or "| — | — | — | — | — |"

    content = f"""# Accounting — {month_name}{dry_tag}

**Last Updated:** {now_iso}
**Source:** {'DRY_RUN sample data' if DRY_RUN else 'Odoo Community ERP'}

---

## Revenue Summary

| Metric | Value |
|--------|-------|
| Monthly Income | ${income:,.2f} |
| Monthly Expenses | ${exp_total:,.2f} |
| Net Profit | ${net:,.2f} |
| Revenue Target | ${target:,.2f} |
| Target Progress | {pct:.1f}% |
| Invoices Sent | {revenue.get('invoice_count', 0)} |
| Bills Paid | {revenue.get('expense_count', 0)} |

---

## Expenses by Category

| Category | Amount | Count |
|----------|--------|-------|
{cat_table}

**Top Expense:** {top_cat}
**Total Expenses:** ${expenses.get('total', exp_total):,.2f}

---

## Overdue Invoices (>30 Days)

| Invoice | Client | Outstanding | Due Date | Overdue |
|---------|--------|-------------|----------|---------|
{overdue_table}

**Total Overdue:** {len(overdue_list)} invoice(s) — ${sum(i.get('amount_residual', 0) for i in overdue_list):,.2f}

---

*Auto-generated by {ACTOR} — {now_iso}*
"""

    out_path = ACCOUNTING_DIR / "Current_Month.md"
    out_path.write_text(content, encoding="utf-8")
    log.info("Current_Month.md updated")
    return out_path


# ── Overdue invoice flagger ──────────────────────────────────────────────

def flag_overdue_invoices(overdue: dict) -> int:
    """Create /Needs_Action/Business/OVERDUE_<client>.md for overdue invoices."""
    flagged = 0
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for inv in overdue.get("invoices", []):
        partner = inv.get("partner", "Unknown")
        # Sanitize partner name for filename
        safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", partner)
        filename = f"OVERDUE_{safe_name}.md"
        filepath = NEEDS_ACTION_BIZ / filename

        # Skip if already flagged
        if filepath.exists():
            log.debug("Overdue flag already exists: %s", filename)
            continue

        content = (
            f"---\n"
            f"type: overdue_invoice\n"
            f"source_type: accounting\n"
            f"platform: odoo\n"
            f"invoice_id: {inv.get('id', 'unknown')}\n"
            f"invoice_name: {inv.get('name', 'unknown')}\n"
            f"partner: {partner}\n"
            f"amount_residual: {inv.get('amount_residual', 0)}\n"
            f"days_overdue: {inv.get('days_overdue', 0)}\n"
            f"priority: HIGH\n"
            f"created: {now_iso}\n"
            f"status: pending\n"
            f"---\n\n"
            f"## Overdue Invoice Alert\n\n"
            f"**Invoice:** {inv.get('name', '?')}\n"
            f"**Client:** {partner}\n"
            f"**Outstanding:** ${inv.get('amount_residual', 0):,.2f}\n"
            f"**Due Date:** {inv.get('date_due', '?')}\n"
            f"**Days Overdue:** {inv.get('days_overdue', 0)}\n\n"
            f"### Suggested Actions\n\n"
            f"1. Send payment reminder to {partner}\n"
            f"2. Follow up by phone if >45 days overdue\n"
            f"3. Escalate to collections if >60 days overdue\n"
        )

        filepath.write_text(content, encoding="utf-8")
        log.warning("Overdue flagged: %s (%s — $%s)", filename, inv.get("name"), inv.get("amount_residual"))
        flagged += 1

        audit.log_action(
            action_type="overdue_flag",
            actor="accounting_watcher",
            domain="business",
            target=filename,
            parameters={
                "invoice": inv.get("name"),
                "partner": partner,
                "amount": inv.get("amount_residual"),
                "days_overdue": inv.get("days_overdue"),
            },
            result="success",
        )

    return flagged


# ── Offline queue sync ────────────────────────────────────────────────────

def sync_offline_queue() -> int:
    """Retry operations saved in /Accounting/Offline_Queue/."""
    if not OFFLINE_QUEUE.exists():
        return 0

    retried = 0
    for filepath in sorted(OFFLINE_QUEUE.glob("OFFLINE_ODOO_*.json")):
        try:
            data = json.loads(filepath.read_text(encoding="utf-8"))
            action = data.get("action", "")
            params = data.get("params", {})

            log.info("Retrying offline operation: %s (%s)", filepath.name, action)
            result = _direct_odoo_call(action, params)

            if result.get("success") is not False:
                log.info("Offline retry SUCCESS: %s", filepath.name)
                filepath.unlink()
                retried += 1
            else:
                log.warning("Offline retry still failing: %s", filepath.name)

        except Exception as exc:
            log.error("Error retrying %s: %s", filepath.name, exc)

    return retried


# ── Dashboard updater ─────────────────────────────────────────────────────

def update_dashboard(revenue: dict) -> None:
    """Update Dashboard.md with accounting data."""
    if not DASHBOARD.exists():
        return

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = DASHBOARD.read_text(encoding="utf-8")

    income = revenue.get("income", 0)
    target = get_revenue_target()

    # Update Revenue MTD
    text = re.sub(
        r"(\| Revenue MTD \| ).+?( \|)",
        rf"\g<1>${income:,.0f} / ${target:,.0f} ({income/target*100:.0f}%)\g<2>",
        text,
    )

    # Update accounting alerts count
    overdue_count = sum(
        1 for f in NEEDS_ACTION_BIZ.glob("OVERDUE_*.md")
    ) if NEEDS_ACTION_BIZ.exists() else 0
    text = re.sub(
        r"(\| Accounting alerts \| )\d+( \|)",
        rf"\g<1>{overdue_count}\g<2>",
        text,
    )

    # Activity row
    row = f"\n| {now} | accounting_update | Current_Month.md | {ACTOR} |\n"
    sentinel = "---\n\n## Flags & Alerts"
    if sentinel in text:
        text = text.replace(sentinel, row + sentinel)
    else:
        text += row

    text = re.sub(r"\*\*Last Updated:\*\* .+", f"**Last Updated:** {now}", text)
    DASHBOARD.write_text(text, encoding="utf-8")
    log.info("Dashboard updated with accounting data")


# ── Vault log ─────────────────────────────────────────────────────────────

def vault_log(event: str, details: str = "") -> None:
    """Append to /Logs/YYYY-MM-DD.json."""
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
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "level": "INFO",
        "component": "AccountingWatcher",
        "event": event,
        "status": "success",
        "actor": ACTOR,
    }
    if details:
        entry["details"] = details

    data["entries"].append(entry)
    log_file.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ── Core run ──────────────────────────────────────────────────────────────

def run_once() -> None:
    """Single nightly accounting check."""
    now = datetime.now(timezone.utc)
    month = now.month
    year = now.year

    log.info("Starting accounting check for %s/%s", month, year)

    # 1. Sync offline queue first (if Odoo was previously unreachable)
    if not DRY_RUN:
        synced = sync_offline_queue()
        if synced:
            log.info("Synced %d offline queue item(s)", synced)

    # 2. Get monthly revenue
    revenue = call_odoo_mcp("get_monthly_revenue", {"month": month, "year": year})
    log.info(
        "Revenue: income=$%.2f, expenses=$%.2f, net=$%.2f",
        revenue.get("income", 0), revenue.get("expenses", 0), revenue.get("net", 0),
    )

    # 3. Get expense summary
    expenses = call_odoo_mcp("get_expense_summary", {"month": month, "year": year})
    log.info("Expenses total: $%.2f", expenses.get("total", 0))

    # 4. Get overdue invoices
    overdue = call_odoo_mcp("get_overdue_invoices", {})
    log.info("Overdue invoices: %d", overdue.get("count", len(overdue.get("invoices", []))))

    # 5. Write Current_Month.md
    write_current_month(revenue, expenses, overdue)

    # 6. Flag overdue invoices
    flagged = flag_overdue_invoices(overdue)
    if flagged:
        log.warning("Flagged %d new overdue invoice(s)", flagged)

    # 7. Update Dashboard
    update_dashboard(revenue)

    # 8. Vault + audit log
    vault_log("accounting_nightly_run", f"income=${revenue.get('income', 0)}, overdue={overdue.get('count', 0)}")
    audit.log_action(
        action_type="accounting_check",
        actor="accounting_watcher",
        domain="business",
        target="Current_Month.md",
        parameters={
            "income": revenue.get("income", 0),
            "expenses": revenue.get("expenses", 0),
            "net": revenue.get("net", 0),
            "overdue": overdue.get("count", 0),
            "dry_run": DRY_RUN,
        },
        result="success",
    )

    log.info("Accounting check complete")


# ── Entry point ───────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Accounting Watcher — Gold Tier")
    parser.add_argument("--watch", action="store_true", help="Run continuously (not typical)")
    args = parser.parse_args()

    log.info("=" * 62)
    log.info("  Accounting Watcher — Gold Tier")
    log.info("  Vault     : %s", VAULT_PATH)
    log.info("  Odoo URL  : %s", ODOO_URL)
    log.info("  DRY_RUN   : %s", DRY_RUN)
    log.info("=" * 62)

    if args.watch:
        log.info("Watch mode — runs every 24h. Press Ctrl+C to stop.")
        try:
            while True:
                run_once()
                log.info("Next run in 24 hours ...")
                time.sleep(86400)
        except KeyboardInterrupt:
            log.info("\nStopped by user.")
    else:
        run_once()
        log.info("Single pass complete.")


if __name__ == "__main__":
    main()
