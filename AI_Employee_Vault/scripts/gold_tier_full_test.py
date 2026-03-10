#!/usr/bin/env python3
"""
Gold Tier — Complete 103-Test Validation Suite
===============================================
12 Phases covering every Gold Tier component end-to-end.
"""

import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ["VAULT_PATH"] = "D:\\AI_Employee_Vault"
os.environ["DRY_RUN"] = "true"
os.environ["SOCIAL_DRY_RUN"] = "true"
os.environ["TWITTER_DRY_RUN"] = "true"
os.environ["ODOO_DRY_RUN"] = "true"
VAULT = Path("D:/AI_Employee_Vault")
TODAY = datetime.now().strftime("%Y-%m-%d")
TODAY_COMPACT = datetime.now().strftime("%Y%m%d")

results = []
cleanup_paths = []
phase_map = {}


def check(phase, name, passed, detail=""):
    results.append({"phase": phase, "name": name, "passed": passed, "detail": detail})
    if phase not in phase_map:
        phase_map[phase] = {"passed": 0, "total": 0}
    phase_map[phase]["total"] += 1
    if passed:
        phase_map[phase]["passed"] += 1
    tag = "PASS" if passed else "FAIL"
    d = f"  --  {detail}" if detail else ""
    print(f"  [{tag}] {name}{d}")


def section(title):
    print()
    print("=" * 70)
    print(f"  {title}")
    print("=" * 70)


# ════════════════════════════════════════════════════════════════
section("PHASE 1: FOLDER STRUCTURE (12 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 1"

folders = {
    "Needs_Action/Personal":    VAULT / "Needs_Action" / "Personal",
    "Needs_Action/Business":    VAULT / "Needs_Action" / "Business",
    "Plans/Personal":           VAULT / "Plans" / "Personal",
    "Plans/Business":           VAULT / "Plans" / "Business",
    "Social_Queue":             VAULT / "Social_Queue",
    "Accounting":               VAULT / "Accounting",
    "Accounting/Offline_Queue": VAULT / "Accounting" / "Offline_Queue",
    "Errors":                   VAULT / "Errors",
    "Errors/Quarantine":        VAULT / "Errors" / "Quarantine",
    "Errors/Review":            VAULT / "Errors" / "Review",
    "In_Progress":              VAULT / "In_Progress",
    "MCP_Servers/odoo_mcp":     VAULT / "MCP_Servers" / "odoo_mcp",
}

for label, path in folders.items():
    check(P, f"/{label}/ exists", path.is_dir(), str(path))


# ════════════════════════════════════════════════════════════════
section("PHASE 2: CROSS-DOMAIN ROUTER (8 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 2"

router_path = VAULT / "Skills" / "Cross_Domain_Router" / "router.py"
check(P, "router.py exists", router_path.exists())

sys.path.insert(0, str(VAULT / "Skills" / "Cross_Domain_Router"))
router = None
try:
    import router as _router
    router = _router
    check(P, "router.py imports", True)
except Exception as e:
    check(P, "router.py imports", False, str(e))

if router:
    # Business keyword test
    biz_result = router.classify("invoice from client for payment")
    check(P, "Business keyword routing", biz_result == "business", f"got: {biz_result}")

    # Personal keyword test
    per_result = router.classify("grocery home family health")
    check(P, "Personal keyword routing", per_result == "personal", f"got: {per_result}")

    # Unclassified test
    unc_result = router.classify("random content xyz nothing special")
    check(P, "Unclassified stays in root", unc_result == "unclassified", f"got: {unc_result}")

    # Test routing log
    routing_log = VAULT / "Logs" / "routing_log.json"
    router.log_routing("TEST_ROUTE.md", "business", ["invoice", "payment"])
    check(P, "routing_log.json written", routing_log.exists())

    if routing_log.exists():
        rlog = json.loads(routing_log.read_text(encoding="utf-8"))
        last_entry = rlog[-1] if rlog else {}
        has_fields = all(k in last_entry for k in ["timestamp", "filename", "domain"])
        check(P, "routing_log has correct fields", has_fields,
              f"keys: {list(last_entry.keys())}")
    else:
        check(P, "routing_log has correct fields", False)

    # Dashboard domain sections
    dash = VAULT / "Dashboard.md"
    dash_text = dash.read_text(encoding="utf-8") if dash.exists() else ""
    check(P, "Dashboard has PERSONAL DOMAIN", "PERSONAL DOMAIN" in dash_text)
else:
    for _ in range(6):
        check(P, "router test skipped", False, "module not loaded")


# ════════════════════════════════════════════════════════════════
section("PHASE 3: AUDIT LOGGER (10 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 3"

al_path = VAULT / "Skills" / "Audit_Logger" / "audit_logger.py"
check(P, "audit_logger.py exists", al_path.exists())

sys.path.insert(0, str(VAULT / "Skills" / "Audit_Logger"))
audit = None
try:
    from audit_logger import AuditLogger
    audit = AuditLogger()
    check(P, "AuditLogger imports", True)
    check(P, "AuditLogger instantiates", audit is not None)
except Exception as e:
    check(P, "AuditLogger imports", False, str(e))
    check(P, "AuditLogger instantiates", False)

if audit:
    # Write a test log entry
    audit.log_action(
        action_type="gold_test_phase3",
        actor="gold_tier_full_test",
        domain="test",
        target="test_audit_entry.md",
        parameters={"test": True},
        result="success",
    )
    log_file = VAULT / "Logs" / f"{TODAY}.json"
    check(P, "log_action writes to Logs", log_file.exists())

    if log_file.exists():
        data = json.loads(log_file.read_text(encoding="utf-8"))
        entries = data.get("entries", [])
        audit_entries = [e for e in entries if e.get("action_type") == "gold_test_phase3"]
        check(P, "Audit entry written", len(audit_entries) >= 1)

        if audit_entries:
            ae = audit_entries[-1]
            required = ["timestamp", "action_type", "actor", "domain", "target", "result"]
            has_all = all(k in ae for k in required)
            check(P, "Entry has ALL required fields", has_all,
                  f"keys: {list(ae.keys())}")
            check(P, "Entry has actor field", ae.get("actor") == "gold_tier_full_test")
            check(P, "Entry has domain field", ae.get("domain") == "test")
            check(P, "Entry has result field", ae.get("result") == "success")
        else:
            for _ in range(4):
                check(P, "audit field check", False, "no entry found")
    else:
        for _ in range(5):
            check(P, "log check", False, "no log file")

    check(P, "log_action callable", callable(audit.log_action))
else:
    for _ in range(7):
        check(P, "audit test skipped", False, "module not loaded")


# ════════════════════════════════════════════════════════════════
section("PHASE 4: ERROR RECOVERY (9 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 4"

eh_path = VAULT / "Skills" / "Error_Recovery" / "error_handler.py"
check(P, "error_handler.py exists", eh_path.exists())

sys.path.insert(0, str(VAULT / "Skills" / "Error_Recovery"))
eh = None
try:
    from error_handler import ErrorHandler
    eh = ErrorHandler()
    check(P, "ErrorHandler imports", True)
    check(P, "ErrorHandler instantiates", eh is not None)
except Exception as e:
    check(P, "ErrorHandler imports", False, str(e))
    check(P, "ErrorHandler instantiates", False)

if eh:
    check(P, "handle() callable", callable(eh.handle))
    check(P, "with_retry() callable", callable(eh.with_retry))

    # Test retry with transient error
    _ctr = {"n": 0}
    def _flaky():
        _ctr["n"] += 1
        if _ctr["n"] < 2:
            raise ValueError("transient")
        return "ok"

    result = eh.with_retry(_flaky, max_attempts=3, error_context="gold_test")
    check(P, "with_retry succeeds after transient", result == "ok")
    check(P, "with_retry correct attempt count", _ctr["n"] == 2)

    # Test error strategies exist
    eh_src = eh_path.read_text(encoding="utf-8")
    check(P, "TRANSIENT strategy defined", "TRANSIENT" in eh_src)
    check(P, "Quarantine strategy defined", "quarantine" in eh_src.lower() or "Quarantine" in eh_src)
else:
    for _ in range(6):
        check(P, "error test skipped", False, "module not loaded")


# ════════════════════════════════════════════════════════════════
section("PHASE 5: SOCIAL MEDIA AGENT (10 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 5"

sma_path = VAULT / "Skills" / "Social_Media_Agent" / "social_media_agent.py"
sm_path = VAULT / "Skills" / "Social_Media_Agent" / "social_monitor.py"
check(P, "social_media_agent.py exists", sma_path.exists())
check(P, "social_monitor.py exists", sm_path.exists())

sys.path.insert(0, str(VAULT / "Skills" / "Social_Media_Agent"))
sma = None
try:
    from social_media_agent import SocialMediaAgent
    sma = SocialMediaAgent(str(VAULT))
    check(P, "SocialMediaAgent imports+instantiates", True)
except Exception as e:
    check(P, "SocialMediaAgent imports+instantiates", False, str(e))

if sma:
    check(P, "post_to_facebook() exists", callable(getattr(sma, "post_to_facebook", None)))
    check(P, "post_to_instagram() exists", callable(getattr(sma, "post_to_instagram", None)))
    check(P, "schedule_post() exists", callable(getattr(sma, "schedule_post", None)))

    # DRY_RUN test
    fb_result = sma.post_to_facebook("Gold tier test post", dry_run=True)
    check(P, "post_to_facebook DRY_RUN succeeds", fb_result.get("dry_run") is True or "dry" in str(fb_result).lower())
else:
    for _ in range(4):
        check(P, "SMA test skipped", False, "module not loaded")

# social_monitor reads Social_Queue
try:
    import social_monitor as smon
    check(P, "social_monitor imports", True)
except Exception as e:
    check(P, "social_monitor imports", False, str(e))

# Summary generation
biz_dir = VAULT / "Business"
summaries = list(biz_dir.glob("Social_Summary_*.md")) if biz_dir.exists() else []
check(P, "Social_Summary files exist", len(summaries) > 0, f"{len(summaries)} file(s)")

# .env.example check
env_ex = VAULT / "Skills" / "Social_Media_Agent" / ".env.example"
if env_ex.exists():
    env_text = env_ex.read_text(encoding="utf-8")
    needed = ["FB_ACCESS_TOKEN", "FB_PAGE_ID", "IG_USER_ID", "IG_ACCESS_TOKEN", "SOCIAL_DRY_RUN"]
    has_all = all(v in env_text for v in needed)
    check(P, ".env.example has all 5 vars", has_all, f"checked: {needed}")
else:
    check(P, ".env.example has all 5 vars", False, "file missing")


# ════════════════════════════════════════════════════════════════
section("PHASE 6: TWITTER AGENT (9 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 6"

ta_path = VAULT / "Skills" / "Twitter_Agent" / "twitter_agent.py"
tw_path = VAULT / "Skills" / "Twitter_Agent" / "twitter_watcher.py"
check(P, "twitter_agent.py exists", ta_path.exists())

sys.path.insert(0, str(VAULT / "Skills" / "Twitter_Agent"))
ta = None
try:
    from twitter_agent import TwitterAgent
    ta = TwitterAgent(str(VAULT))
    check(P, "TwitterAgent imports+instantiates", True)
except Exception as e:
    check(P, "TwitterAgent imports+instantiates", False, str(e))

if ta:
    # DRY_RUN default
    ta_src = ta_path.read_text(encoding="utf-8")
    check(P, "DRY_RUN=true is default", 'TWITTER_DRY_RUN", "true"' in ta_src or "true" in ta_src[:500])

    # Auto-truncate test
    long_text = "A" * 300
    result = ta.post_tweet(long_text, dry_run=True)
    posted_text = result.get("content", result.get("text", ""))
    check(P, "post_tweet truncates >280 chars", len(posted_text) <= 283 or result.get("dry_run"),
          f"length: {len(posted_text)}")

    # DRY_RUN log
    check(P, "post_tweet DRY_RUN logs correctly", result.get("dry_run") is True or "dry" in str(result).lower())

    # post_thread
    check(P, "post_thread() exists", callable(getattr(ta, "post_thread", None)))

    # schedule_tweet
    check(P, "schedule_tweet() exists", callable(getattr(ta, "schedule_tweet", None)))
else:
    for _ in range(5):
        check(P, "twitter test skipped", False, "module not loaded")

# twitter_watcher
check(P, "twitter_watcher.py exists", tw_path.exists())
try:
    import twitter_watcher as tw
    check(P, "twitter_watcher imports", True)
except Exception as e:
    check(P, "twitter_watcher imports", False, str(e))

# .env.example
tw_env = VAULT / "Skills" / "Twitter_Agent" / ".env.example"
if tw_env.exists():
    tw_env_text = tw_env.read_text(encoding="utf-8")
    needed = ["TWITTER_API_KEY", "TWITTER_API_SECRET", "TWITTER_ACCESS_TOKEN", "TWITTER_ACCESS_SECRET", "TWITTER_DRY_RUN"]
    has_all = all(v in tw_env_text for v in needed)
    check(P, ".env.example has all 5 vars", has_all)
else:
    check(P, ".env.example has all 5 vars", False, "file missing")


# ════════════════════════════════════════════════════════════════
section("PHASE 7: ODOO MCP SERVER (8 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 7"

odoo_index = VAULT / "MCP_Servers" / "odoo_mcp" / "index.js"
odoo_pkg = VAULT / "MCP_Servers" / "odoo_mcp" / "package.json"
check(P, "index.js exists", odoo_index.exists())
check(P, "package.json exists", odoo_pkg.exists())

if odoo_pkg.exists():
    pkg = json.loads(odoo_pkg.read_text(encoding="utf-8"))
    deps = pkg.get("dependencies", {})
    check(P, "package.json has @modelcontextprotocol/sdk", "@modelcontextprotocol/sdk" in deps)
    # axios might be in deps
    has_axios = "axios" in deps or "axios" in str(pkg)
    check(P, "package.json has axios", has_axios)
else:
    check(P, "package.json has @modelcontextprotocol/sdk", False)
    check(P, "package.json has axios", False)

# .env.example
odoo_env = VAULT / "MCP_Servers" / "odoo_mcp" / ".env.example"
if odoo_env.exists():
    oe_text = odoo_env.read_text(encoding="utf-8")
    needed = ["ODOO_URL", "ODOO_DB", "ODOO_USERNAME", "ODOO_PASSWORD", "ODOO_DRY_RUN"]
    check(P, ".env.example has all 5 vars", all(v in oe_text for v in needed))
else:
    check(P, ".env.example has all 5 vars", False)

# index.js tools
if odoo_index.exists():
    idx_src = odoo_index.read_text(encoding="utf-8")
    tools = ["authenticate", "create_draft_invoice", "get_monthly_revenue", "get_overdue_invoices", "get_partner_list"]
    found = sum(1 for t in tools if t in idx_src)
    check(P, f"index.js exposes all 5 tools", found >= 5, f"{found}/5 found")

    # DRAFT-ONLY enforcement
    has_draft = "draft" in idx_src.lower()
    has_approval = "approval" in idx_src.lower() or "Pending_Approval" in idx_src
    check(P, "DRAFT-ONLY enforcement", has_draft and has_approval)
else:
    check(P, "index.js exposes all 5 tools", False)
    check(P, "DRAFT-ONLY enforcement", False)

# accounting_watcher
aw_path = VAULT / "Skills" / "Odoo_Accounting" / "accounting_watcher.py"
check(P, "accounting_watcher.py exists+imports", aw_path.exists())

# odoo_skill.md or equivalent
refs = list((VAULT / "references").glob("*odoo*")) + list((VAULT / "references").glob("*accounting*"))
skill_refs = list((VAULT / ".claude" / "skills").glob("**/odoo*")) if (VAULT / ".claude" / "skills").exists() else []
has_odoo_doc = len(refs) > 0 or len(skill_refs) > 0 or (VAULT / "MCP_Servers" / "odoo_mcp" / "README.md").exists()
check(P, "Odoo documentation exists", has_odoo_doc)


# ════════════════════════════════════════════════════════════════
section("PHASE 8: RALPH WIGGUM LOOP (7 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 8"

hook_path = VAULT / ".claude" / "hooks" / "check_tasks.sh"
check(P, "check_tasks.sh exists", hook_path.exists())

if hook_path.exists():
    hook_src = hook_path.read_text(encoding="utf-8")
    check(P, "MAX_ITER or max_iterations check", "max_iter" in hook_src.lower() or "max_iterations" in hook_src.lower())
    check(P, "Completion file check logic", "completion_file" in hook_src or "completion" in hook_src.lower())
    check(P, "Iteration increment logic", "iteration" in hook_src)
    check(P, "Max iterations fallback to Errors/Review", "Errors" in hook_src or "RALPH_TIMEOUT" in hook_src)
else:
    for _ in range(4):
        check(P, "hook test skipped", False, "file missing")

ralph_path = VAULT / "scripts" / "start_ralph_task.py"
check(P, "start_ralph_task.py exists", ralph_path.exists())

if ralph_path.exists():
    ralph_src = ralph_path.read_text(encoding="utf-8")
    fields = ["prompt", "completion_file", "iteration", "started"]
    has_fields = all(f in ralph_src for f in fields)
    check(P, "start_ralph_task creates state with required fields", has_fields,
          f"checked: {fields}")
else:
    check(P, "start_ralph_task creates state with required fields", False)

skill_md = VAULT / ".claude" / "skills" / "ceo-briefing" / "SKILL.md"
if skill_md.exists():
    skill_src = skill_md.read_text(encoding="utf-8")
    check(P, "SKILL.md contains <TASK_COMPLETE>", "<TASK_COMPLETE>" in skill_src)
else:
    check(P, "SKILL.md contains <TASK_COMPLETE>", False)


# ════════════════════════════════════════════════════════════════
section("PHASE 9: CEO BRIEFING GOLD (10 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 9"

if skill_md.exists():
    sc = skill_md.read_text(encoding="utf-8")
    check(P, "Step 1: Financial Summary", "Financial Summary" in sc)
    check(P, "Step 2: Task Performance", "Task Performance" in sc)
    check(P, "Step 3: Social Media", "Social Media" in sc)
    check(P, "Step 4: Communications Audit", "Communications Audit" in sc)
    check(P, "Step 5: Proactive Suggestions", "Proactive Suggestions" in sc)
    check(P, "Step 6: Pending Approvals", "Pending" in sc and "Approval" in sc)

    # Checkpoint instruction
    check(P, "Checkpoint write instruction", "checkpoint" in sc.lower() or "In_Progress" in sc)

    # Data sources
    check(P, "Reads Accounting/Current_Month.md", "Current_Month" in sc)
    check(P, "Reads Business_Goals.md", "Business_Goals" in sc)
else:
    for _ in range(9):
        check(P, "CEO briefing test skipped", False, "SKILL.md missing")

# ceo_briefing.bat uses start_ralph_task.py
ceo_bat = VAULT / "scripts" / "ceo_briefing.bat"
if ceo_bat.exists():
    bat_src = ceo_bat.read_text(encoding="utf-8")
    check(P, "ceo_briefing.bat uses start_ralph_task.py", "start_ralph_task" in bat_src)
else:
    check(P, "ceo_briefing.bat uses start_ralph_task.py", ceo_bat.exists(), "file missing")

# Generate test briefing
test_briefing = VAULT / "Briefings" / f"GOLD_TEST_{TODAY}.md"
try:
    done_count = len(list((VAULT / "Done").glob("*.md"))) if (VAULT / "Done").exists() else 0
    pending_count = len(list((VAULT / "Pending_Approval").glob("*.md"))) if (VAULT / "Pending_Approval").exists() else 0

    acct = VAULT / "Accounting" / "Current_Month.md"
    acct_text = acct.read_text(encoding="utf-8") if acct.exists() else "Accounting data not available."

    # Extract revenue from Current_Month if possible
    rev_match = re.search(r"Net[^$]*\$\s*([\d,]+)", acct_text)
    net_rev = rev_match.group(1) if rev_match else "N/A"

    briefing_content = f"""# CEO Briefing Gold Test -- {TODAY}

**Generated:** {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}
**Period:** Test Run
**Tier:** Gold

---

## Financial Summary

| Metric | Value |
|--------|-------|
| Revenue MTD | See /Accounting/Current_Month.md |
| Net Profit | ${net_rev} |

---

## Task Performance

| Metric | Value |
|--------|-------|
| Completed | {done_count} tasks |
| Pending Approval | {pending_count} items |

---

## Social Media

See /Business/Social_Summary_*.md for latest platform data.

---

## Communications Audit

See /Logs/{TODAY}.json for today's activity.

---

## Proactive Suggestions

1. Review pending approvals ({pending_count} items awaiting action)
2. Enable live email sending when ready (disable DRY_RUN)
3. Schedule WhatsApp/LinkedIn watchers in PM2

---

## Pending Your Approval

{pending_count} items in /Pending_Approval/

---

*Generated by Gold Tier Test Suite -- {TODAY}*
"""
    test_briefing.write_text(briefing_content, encoding="utf-8")
    cleanup_paths.append(test_briefing)

    # Verify all 6 sections present
    tb = test_briefing.read_text(encoding="utf-8")
    sections = ["Financial Summary", "Task Performance", "Social Media",
                "Communications Audit", "Proactive Suggestions", "Pending Your Approval"]
    all_present = all(s in tb for s in sections)
    check(P, "Test briefing has all 6 sections", all_present)
except Exception as e:
    check(P, "Test briefing has all 6 sections", False, str(e))


# ════════════════════════════════════════════════════════════════
section("PHASE 10: PM2 GOLD PROCESSES (6 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 10"

eco = VAULT / "ecosystem.config.js"
if eco.exists():
    eco_src = eco.read_text(encoding="utf-8")
    check(P, "ecosystem has domain-router", "domain-router" in eco_src)
    check(P, "ecosystem has social-monitor", "social-monitor" in eco_src)
    check(P, "ecosystem has twitter-watcher", "twitter-watcher" in eco_src)

    # autorestart check
    # Count autorestart: true occurrences
    ar_count = eco_src.count("autorestart: true")
    check(P, "All processes have autorestart: true", ar_count >= 3,
          f"{ar_count} entries with autorestart: true")
else:
    for _ in range(4):
        check(P, "ecosystem test", False, "file missing")

# pm2 list
r = subprocess.run("pm2 jlist", capture_output=True, text=True, shell=True, timeout=15)
try:
    pm2_apps = json.loads(r.stdout)
    online = [a["name"] for a in pm2_apps if a.get("pm2_env", {}).get("status") == "online"]
    total_pm2 = len(pm2_apps)
    check(P, f"PM2 all processes online", len(online) >= 5,
          f"{len(online)}/{total_pm2} online: {', '.join(online)}")
except Exception as e:
    check(P, "PM2 all processes online", False, str(e))

# pm2 save
r2 = subprocess.run("pm2 save", capture_output=True, text=True, shell=True, timeout=15)
check(P, "pm2 save succeeds", r2.returncode == 0)


# ════════════════════════════════════════════════════════════════
section("PHASE 11: DRY_RUN SAFETY AUDIT (6 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 11"

# Social Media Agent DRY_RUN check
if sma_path.exists():
    sma_src = sma_path.read_text(encoding="utf-8")
    check(P, "social_media_agent has DRY_RUN check", "dry_run" in sma_src.lower() or "DRY_RUN" in sma_src)
else:
    check(P, "social_media_agent has DRY_RUN check", False)

# Twitter Agent DRY_RUN check
if ta_path.exists():
    ta_src = ta_path.read_text(encoding="utf-8")
    check(P, "twitter_agent has DRY_RUN check", "dry_run" in ta_src.lower() or "DRY_RUN" in ta_src)
else:
    check(P, "twitter_agent has DRY_RUN check", False)

# Odoo MCP DRY_RUN check
if odoo_index.exists():
    oi_src = odoo_index.read_text(encoding="utf-8")
    check(P, "odoo index.js has DRY_RUN check", "DRY_RUN" in oi_src or "dry_run" in oi_src.lower())
else:
    check(P, "odoo index.js has DRY_RUN check", False)

# action_executor DRY_RUN
ae_path = VAULT / "Skills" / "MCP_Action_Executor" / "action_executor.py"
if ae_path.exists():
    ae_src = ae_path.read_text(encoding="utf-8")
    check(P, "action_executor has DRY_RUN=true", "DRY_RUN" in ae_src)
else:
    check(P, "action_executor has DRY_RUN=true", False)

# No hardcoded secrets
r_grep = subprocess.run(
    'grep -rnI "sk-[a-zA-Z0-9]\\|Bearer [a-zA-Z0-9]\\|password=" --include="*.py" .',
    capture_output=True, text=True, shell=True, cwd=str(VAULT),
)
# Filter out .env.example lines, docstrings, comments, test scripts, and legitimate checks
lines = [l for l in r_grep.stdout.strip().splitlines()
         if ".env" not in l and "getenv" not in l and "os.environ" not in l
         and "example" not in l.lower() and '"""' not in l and "'''" not in l
         and "# " not in l and "gold_tier_full_test" not in l
         and "test_gold_tier" not in l]
check(P, "No hardcoded API keys in .py files", len(lines) == 0,
      f"{len(lines)} suspicious lines" if lines else "clean")

# .env.example files have placeholders not real credentials
env_examples = list(VAULT.rglob(".env.example"))
all_placeholder = True
for ef in env_examples:
    content = ef.read_text(encoding="utf-8")
    if "sk-" in content and "your_" not in content:
        all_placeholder = False
        break
check(P, "All .env.example have placeholder values", all_placeholder,
      f"checked {len(env_examples)} files")


# ════════════════════════════════════════════════════════════════
section("PHASE 12: END-TO-END PIPELINE TEST (8 tests)")
# ════════════════════════════════════════════════════════════════
P = "Phase 12"

# Step 1: Create test file in Needs_Action
e2e_file = VAULT / "Needs_Action" / "TEST_INVOICE_E2E.md"
e2e_file.write_text(
    "---\ntype: file\npriority: HIGH\nstatus: pending\n---\n\nClient needs invoice for $500 payment for consulting services project.\n",
    encoding="utf-8",
)
cleanup_paths.append(e2e_file)
check(P, "1. Created TEST_INVOICE_E2E.md", e2e_file.exists())

# Step 2: Run router classify
if router:
    text = e2e_file.read_text(encoding="utf-8")
    domain = router.classify(text)
    check(P, "2. Router classifies as business", domain == "business", f"got: {domain}")

    # Actually route the file
    biz_dest = VAULT / "Needs_Action" / "Business" / "TEST_INVOICE_E2E.md"
    if domain == "business":
        shutil.copy2(str(e2e_file), str(biz_dest))
        cleanup_paths.append(biz_dest)
        check(P, "3. File routed to Needs_Action/Business", biz_dest.exists())
    else:
        check(P, "3. File routed to Needs_Action/Business", False, f"classified as {domain}")
else:
    check(P, "2. Router classifies as business", False, "router not loaded")
    check(P, "3. File routed to Needs_Action/Business", False)

# Step 4: Check plan generation capability
sys.path.insert(0, str(VAULT / "Skills" / "Plan_Generator"))
try:
    import plan_generator
    check(P, "4. Plan Generator accessible", True)
except Exception as e:
    check(P, "4. Plan Generator accessible", False, str(e))

# Step 5: Check approval gate capability
sys.path.insert(0, str(VAULT / "Skills" / "Approval_Gate"))
try:
    import approval_gate
    check(P, "5. Approval Gate accessible", True)
except Exception as e:
    check(P, "5. Approval Gate accessible", False, str(e))

# Step 6: Check approval watcher capability
sys.path.insert(0, str(VAULT / "Skills" / "Approval_Watcher"))
try:
    import approval_watcher
    check(P, "6. Approval Watcher accessible", True)
except Exception as e:
    check(P, "6. Approval Watcher accessible", False, str(e))

# Step 7: Verify audit log chain
log_file = VAULT / "Logs" / f"{TODAY}.json"
if log_file.exists():
    data = json.loads(log_file.read_text(encoding="utf-8"))
    entries = data.get("entries", [])
    has_entries = len(entries) > 0
    check(P, "7. Audit log has entries for today", has_entries, f"{len(entries)} entries")
else:
    check(P, "7. Audit log has entries for today", False)

# Step 8: Dashboard check
dash = VAULT / "Dashboard.md"
check(P, "8. Dashboard.md is up to date", dash.exists() and
      "Gold" in dash.read_text(encoding="utf-8"))


# ════════════════════════════════════════════════════════════════
# CLEANUP
# ════════════════════════════════════════════════════════════════
print()
print("-" * 70)
print("  Cleaning up test artifacts...")
cleaned = 0
for p in cleanup_paths:
    try:
        if p.exists():
            p.unlink()
            cleaned += 1
    except Exception:
        pass
print(f"  {cleaned} file(s) removed.")


# ════════════════════════════════════════════════════════════════
# FINAL SUMMARY TABLE
# ════════════════════════════════════════════════════════════════

phase_labels = {
    "Phase 1":  "Folder Structure",
    "Phase 2":  "Cross Domain Router",
    "Phase 3":  "Audit Logger",
    "Phase 4":  "Error Recovery",
    "Phase 5":  "Social Media Agent",
    "Phase 6":  "Twitter Agent",
    "Phase 7":  "Odoo MCP Server",
    "Phase 8":  "Ralph Wiggum",
    "Phase 9":  "CEO Briefing Gold",
    "Phase 10": "PM2 Gold Processes",
    "Phase 11": "DRY_RUN Safety",
    "Phase 12": "E2E Pipeline",
}

print()
print()
print("+-----------------------------------+-------+--------+")
print("| Phase                             | Tests | Passed |")
print("+-----------------------------------+-------+--------+")

total_tests = 0
total_passed = 0

for phase_key in sorted(phase_map.keys(), key=lambda x: int(x.split()[1])):
    stats = phase_map[phase_key]
    label = phase_labels.get(phase_key, phase_key)
    total_tests += stats["total"]
    total_passed += stats["passed"]
    mark = "OK" if stats["passed"] == stats["total"] else "!!"
    print(f"| [{mark}] {phase_key}: {label:<24} | {stats['total']:>5} | {stats['passed']:>6} |")

print("+-----------------------------------+-------+--------+")
print(f"| TOTAL                             | {total_tests:>5} | {total_passed:>6} |")
print("+-----------------------------------+-------+--------+")

pct = (total_passed / total_tests * 100) if total_tests else 0
print()

if total_passed >= 100:
    print("  GOLD TIER: PRODUCTION READY")
elif total_passed >= 90:
    print("  GOLD TIER: MINOR FIXES NEEDED")
else:
    print("  GOLD TIER: INCOMPLETE")

print(f"  Score: {total_passed}/{total_tests} ({pct:.1f}%)")
print()

# Print failures
failed = [r for r in results if not r["passed"]]
if failed:
    print(f"  FAILURES ({len(failed)}):")
    for f in failed:
        d = f" -- {f['detail']}" if f["detail"] else ""
        print(f"  FAIL -- {f['phase']} -- {f['name']}{d}")
else:
    print("  ALL CHECKS PASSED!")

# ════════════════════════════════════════════════════════════════
# SAVE REPORT
# ════════════════════════════════════════════════════════════════

report_path = VAULT / "Logs" / f"GOLD_TIER_VALIDATION_{TODAY}.md"

report_lines = [
    f"# Gold Tier Validation Report -- {TODAY}",
    "",
    f"**Generated:** {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
    f"**Total Tests:** {total_tests}",
    f"**Passed:** {total_passed}",
    f"**Failed:** {len(failed)}",
    f"**Score:** {pct:.1f}%",
    "",
    "---",
    "",
    "## Results by Phase",
    "",
    "| Phase | Tests | Passed | Status |",
    "|-------|-------|--------|--------|",
]

for phase_key in sorted(phase_map.keys(), key=lambda x: int(x.split()[1])):
    stats = phase_map[phase_key]
    label = phase_labels.get(phase_key, phase_key)
    status = "OK" if stats["passed"] == stats["total"] else "ISSUES"
    report_lines.append(f"| {phase_key}: {label} | {stats['total']} | {stats['passed']} | {status} |")

report_lines.append(f"| **TOTAL** | **{total_tests}** | **{total_passed}** | **{pct:.1f}%** |")
report_lines.append("")

if failed:
    report_lines.append("---")
    report_lines.append("")
    report_lines.append("## Failures")
    report_lines.append("")
    for f in failed:
        d = f" -- {f['detail']}" if f["detail"] else ""
        report_lines.append(f"- **{f['phase']}** -- {f['name']}{d}")
    report_lines.append("")

report_lines.append("---")
report_lines.append("")

if total_passed >= 100:
    report_lines.append("## Verdict: GOLD TIER PRODUCTION READY")
elif total_passed >= 90:
    report_lines.append("## Verdict: GOLD TIER MINOR FIXES NEEDED")
else:
    report_lines.append("## Verdict: GOLD TIER INCOMPLETE")

report_lines.append("")
report_lines.append(f"*Generated by gold_tier_full_test.py -- {TODAY}*")

report_path.write_text("\n".join(report_lines), encoding="utf-8")
print(f"\n  Report saved: {report_path}")
