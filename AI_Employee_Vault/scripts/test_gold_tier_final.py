#!/usr/bin/env python3
"""
Gold Tier — Final Deep Validation
===================================
Tests every Gold tier component end-to-end:

  Phase 1:  Approval Generator (unit + functional)
  Phase 2:  MCP Action Executor (unit + DRY_RUN dispatch)
  Phase 3:  WhatsApp Watcher (unit)
  Phase 4:  LinkedIn Watcher (unit)
  Phase 5:  CEO Briefing Skill (structure + data sources)
  Phase 6:  Watchdog Gold (unit + crash-loop logic)
  Phase 7:  Audit Logger + Error Handler integration
  Phase 8:  E2E Pipeline (Plan → Approval Gen → Approve → Executor DRY_RUN)
  Phase 9:  Cross-component consistency checks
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
VAULT = Path("D:/AI_Employee_Vault")

results = []
cleanup_paths = []


def check(name, passed, detail=""):
    results.append({"name": name, "passed": passed, "detail": detail})
    status = "PASS" if passed else "FAIL"
    d = f"  --  {detail}" if detail else ""
    print(f"  [{status}] {name}{d}")


def section(title):
    print()
    print("=" * 66)
    print(f"  {title}")
    print("=" * 66)


# ════════════════════════════════════════════════════════════════════
section("PHASE 1: APPROVAL GENERATOR — Deep Unit Tests")
# ════════════════════════════════════════════════════════════════════

sys.path.insert(0, str(VAULT / "Skills" / "Approval_Generator"))
try:
    import approval_generator as ag

    check("AG: Module import", True)
except Exception as e:
    ag = None
    check("AG: Module import", False, str(e))

if ag:
    # 1.1 Config validation
    check("AG: VAULT_PATH valid", ag.VAULT_PATH.exists())
    check("AG: PLANS dir exists", ag.PLANS.exists() or ag.PLANS.parent.exists())
    check("AG: PENDING_APPROVAL dir", ag.PENDING_APPROVAL.exists())
    check("AG: PAYMENT_THRESHOLD numeric", isinstance(ag.PAYMENT_THRESHOLD, float))
    check("AG: EXPIRY_HOURS has all keys",
          all(k in ag.EXPIRY_HOURS for k in ["HIGH", "MEDIUM", "LOW", "payment", "post", "default"]))

    # 1.2 Known contacts
    contacts = ag.load_known_contacts()
    check("AG: known_contacts loads", isinstance(contacts, dict))
    check("AG: contacts has domains", "domains" in contacts)
    check("AG: contacts has addresses", "addresses" in contacts)

    # 1.3 is_known_contact logic
    check("AG: known domain match", ag.is_known_contact("user@mycompany.com", contacts) is True)
    check("AG: known address match", ag.is_known_contact("boss@company.com", contacts) is True)
    check("AG: unknown contact", ag.is_known_contact("stranger@unknown.com", contacts) is False)
    check("AG: display name format", ag.is_known_contact("Boss <boss@company.com>", contacts) is True)
    check("AG: empty address safe", ag.is_known_contact("", contacts) is False)

    # 1.4 Front matter parsing
    test_fm = "---\ntype: email\npriority: HIGH\nfrom: test@test.com\n---\n\n## Body"
    fm = ag.parse_front_matter(test_fm)
    check("AG: parse_front_matter type", fm.get("type") == "email")
    check("AG: parse_front_matter priority", fm.get("priority") == "HIGH")
    check("AG: strip_front_matter", ag.strip_front_matter(test_fm).startswith("## Body"))

    # 1.5 Section extraction
    body = "## Objective\nDo the thing\n\n## Approval Required\nHuman must approve this payment.\n\n## Steps\n1. Do it"
    check("AG: get_section Objective", ag.get_section(body, "Objective") == "Do the thing")
    check("AG: get_section Approval Required", "Human must approve" in ag.get_section(body, "Approval Required"))
    check("AG: get_section missing", ag.get_section(body, "Nonexistent") == "")

    # 1.6 Table field extraction
    table_text = "| **From** | alice@example.com |\n| Subject | Invoice #42 |"
    check("AG: get_table_field bold", ag.get_table_field(table_text, "From") == "alice@example.com")
    check("AG: get_table_field plain", ag.get_table_field(table_text, "Subject") == "Invoice #42")

    # 1.7 Amount extraction
    check("AG: extract_amounts single", ag.extract_amounts("Pay $250.00 now") == [250.0])
    check("AG: extract_amounts comma", ag.extract_amounts("Total: $1,234.56") == [1234.56])
    check("AG: extract_amounts multi", len(ag.extract_amounts("$50 and $100 and $200")) == 3)
    check("AG: extract_amounts none", ag.extract_amounts("No money here") == [])

    # 1.8 Expiry calculation
    check("AG: expires_at HIGH", "T" in ag.expires_at("send_email", "HIGH"))
    check("AG: expires_at payment action", "T" in ag.expires_at("payment", "MEDIUM"))

    # 1.9 safe_filename
    check("AG: safe_filename cleans", ag.safe_filename('test@email.com / "file"') == "test_email.com___file_")

    # 1.10 Trivial approval phrases
    check("AG: trivial phrases defined", len(ag.TRIVIAL_APPROVAL_PHRASES) >= 5)

    # 1.11 Sensitivity detection — Email to unknown contact
    # Create a temporary plan + source to test detection
    test_plan = VAULT / "Plans" / "PLAN_GOLDTEST_EMAIL.md"
    test_source = VAULT / "Needs_Action" / "EMAIL_goldtest_src.md"
    test_source.write_text(
        "---\ntype: email\nfrom: newclient@external.com\nsubject: Project Inquiry\nreceived: 2026-03-06T10:00:00Z\n---\n\nI want to hire you.",
        encoding="utf-8",
    )
    test_plan.write_text(
        "---\nstatus: pending_approval\npriority: HIGH\nsource_type: email\nsource_file: EMAIL_goldtest_src.md\n---\n\n## Objective\nReply to inquiry.\n\n## Draft Reply\nThank you for reaching out.",
        encoding="utf-8",
    )
    cleanup_paths.extend([test_plan, test_source])

    plan_text = test_plan.read_text(encoding="utf-8")
    plan_fm = ag.parse_front_matter(plan_text)
    plan_body = ag.strip_front_matter(plan_text)
    sensitive = ag.detect_sensitive_actions(test_plan, plan_fm, plan_body, contacts)

    check("AG: detects email to unknown contact", len(sensitive) >= 1)
    if sensitive:
        check("AG: action is send_email", sensitive[0]["action"] == "send_email")
        check("AG: recipient captured", "newclient@external.com" in sensitive[0].get("recipient", ""))

    # 1.12 Sensitivity detection — Payment above threshold
    payment_plan = VAULT / "Plans" / "PLAN_GOLDTEST_PAY.md"
    payment_plan.write_text(
        "---\nstatus: pending_approval\npriority: MEDIUM\nsource_type: file\n---\n\n## Objective\nPay invoice $250.00 to Acme Corp.",
        encoding="utf-8",
    )
    cleanup_paths.append(payment_plan)

    pay_text = payment_plan.read_text(encoding="utf-8")
    pay_fm = ag.parse_front_matter(pay_text)
    pay_body = ag.strip_front_matter(pay_text)
    pay_sens = ag.detect_sensitive_actions(payment_plan, pay_fm, pay_body, contacts)

    check("AG: detects payment above threshold", any(s["action"] == "payment" for s in pay_sens))
    if pay_sens:
        pay_item = [s for s in pay_sens if s["action"] == "payment"]
        if pay_item:
            check("AG: payment amount captured", "$250.00" in pay_item[0].get("amount", ""))

    # 1.13 Sensitivity detection — LinkedIn post
    li_plan = VAULT / "Plans" / "PLAN_GOLDTEST_LI.md"
    li_plan.write_text(
        "---\nstatus: pending_approval\npriority: HIGH\nsource_type: linkedin\n---\n\n## Objective\nCreate a post announcing new service offering on LinkedIn.",
        encoding="utf-8",
    )
    cleanup_paths.append(li_plan)

    li_text = li_plan.read_text(encoding="utf-8")
    li_fm = ag.parse_front_matter(li_text)
    li_body = ag.strip_front_matter(li_text)
    li_sens = ag.detect_sensitive_actions(li_plan, li_fm, li_body, contacts)

    check("AG: detects LinkedIn post", any(s["action"] == "post" for s in li_sens))

    # 1.14 Non-trivial Approval Required section
    appr_plan = VAULT / "Plans" / "PLAN_GOLDTEST_APPR.md"
    appr_plan.write_text(
        "---\nstatus: pending_approval\npriority: MEDIUM\nsource_type: file\n---\n\n## Objective\nDo something.\n\n## Approval Required\nThis plan involves deleting production data and requires explicit sign-off.\n\n## Steps\n1. Delete data.",
        encoding="utf-8",
    )
    cleanup_paths.append(appr_plan)

    appr_text = appr_plan.read_text(encoding="utf-8")
    appr_fm = ag.parse_front_matter(appr_text)
    appr_body = ag.strip_front_matter(appr_text)
    appr_sens = ag.detect_sensitive_actions(appr_plan, appr_fm, appr_body, contacts)

    check("AG: detects non-trivial approval section", any(s["action"] == "approve_plan" for s in appr_sens))

    # 1.15 Trivial Approval Required section should NOT trigger
    trivial_plan = VAULT / "Plans" / "PLAN_GOLDTEST_TRIVIAL.md"
    trivial_plan.write_text(
        "---\nstatus: pending_approval\npriority: LOW\nsource_type: file\n---\n\n## Objective\nMinor update.\n\n## Approval Required\nNo approval required.",
        encoding="utf-8",
    )
    cleanup_paths.append(trivial_plan)

    triv_text = trivial_plan.read_text(encoding="utf-8")
    triv_fm = ag.parse_front_matter(triv_text)
    triv_body = ag.strip_front_matter(triv_text)
    triv_sens = ag.detect_sensitive_actions(trivial_plan, triv_fm, triv_body, contacts)

    check("AG: trivial approval NOT triggered", len(triv_sens) == 0)

    # 1.16 Dedup: write_approval_file
    seen = set()
    old_approvals = list((VAULT / "Pending_Approval").glob("APPROVAL_*GOLDTEST*.md"))
    for f in old_approvals:
        f.unlink()

    if sensitive:
        result1 = ag.write_approval_file(sensitive[0], seen)
        check("AG: write_approval_file creates file", result1 is not None and result1.exists())
        if result1:
            cleanup_paths.append(result1)
            # Verify frontmatter
            aprv_text = result1.read_text(encoding="utf-8")
            check("AG: approval has expires field", "expires:" in aprv_text)
            check("AG: approval has status pending", "status: pending" in aprv_text)
            check("AG: approval has action field", "action: send_email" in aprv_text)
            check("AG: approval has To Approve section", "## To Approve" in aprv_text)
            check("AG: approval has To Reject section", "## To Reject" in aprv_text)

        # Dedup test
        result2 = ag.write_approval_file(sensitive[0], seen)
        check("AG: dedup blocks duplicate", result2 is None)

    # 1.17 Expiry checker
    check("AG: check_expiry callable", callable(ag.check_expiry))

    # 1.18 Vault logger
    check("AG: append_vault_log callable", callable(ag.append_vault_log))

    # 1.19 Dashboard updater
    check("AG: update_dashboard callable", callable(ag.update_dashboard))


# ════════════════════════════════════════════════════════════════════
section("PHASE 2: MCP ACTION EXECUTOR — Deep Unit Tests")
# ════════════════════════════════════════════════════════════════════

sys.path.insert(0, str(VAULT / "Skills" / "MCP_Action_Executor"))
try:
    import action_executor as ae

    check("AE: Module import", True)
except Exception as e:
    ae = None
    check("AE: Module import", False, str(e))

if ae:
    # 2.1 Config
    check("AE: VAULT_PATH valid", ae.VAULT_PATH.exists())
    check("AE: APPROVED dir exists", ae.APPROVED.exists())
    check("AE: DONE dir exists", ae.DONE.exists())
    check("AE: DRY_RUN env active", ae.DRY_RUN or os.getenv("DRY_RUN") == "true")

    # 2.2 Front matter parsing
    fm = ae.parse_front_matter("---\ntype: email\nto_email: x@y.com\n---\nBody")
    check("AE: parse_front_matter", fm.get("type") == "email")
    check("AE: strip_front_matter", ae.strip_front_matter("---\nk: v\n---\nBody").startswith("Body"))

    # 2.3 Section extraction
    check("AE: get_section works", ae.get_section("## Draft Reply\nHello there\n\n## Steps\n1.", "Draft Reply") == "Hello there")

    # 2.4 Table field
    check("AE: get_table_field works", ae.get_table_field("| From | alice@x.com |", "From") == "alice@x.com")

    # 2.5 Draft reply extraction
    plan_body = "## Draft Reply\n\nThank you for your inquiry.\n\nBest regards,\nTeam\n\n## Steps\n1. Send"
    draft = ae.extract_draft_reply(plan_body)
    check("AE: extract_draft_reply", "Thank you" in draft)

    # Fallback headings
    plan_body2 = "## Suggested Reply\n\nWe got your message.\n\n## Steps\n1."
    check("AE: extract_draft_reply fallback to Suggested Reply", "got your message" in ae.extract_draft_reply(plan_body2))

    # 2.6 MCP Gateway classes exist
    check("AE: GmailMCP class", hasattr(ae, "GmailMCP"))
    check("AE: WhatsAppMCP class", hasattr(ae, "WhatsAppMCP"))
    check("AE: LinkedInMCP class", hasattr(ae, "LinkedInMCP"))
    check("AE: MCPGateway class", hasattr(ae, "MCPGateway"))

    # 2.7 MCPGateway DRY_RUN dispatch test
    gateway = ae.MCPGateway()

    test_packet = {
        "action_type": "email",
        "plan_file": Path("TEST_DRY.md"),
        "source_file": None,
        "to": "test@example.com",
        "subject": "Re: Test Subject",
        "draft": "This is a test email body.",
        "priority": "HIGH",
    }

    dry_result = gateway.execute(test_packet, dry_run=True)
    check("AE: DRY_RUN returns success", dry_result.get("success") is True)
    check("AE: DRY_RUN has note", "DRY_RUN" in dry_result.get("note", ""))
    check("AE: DRY_RUN has would_send", "would_send" in dry_result)
    check("AE: DRY_RUN would_send.to correct", dry_result.get("would_send", {}).get("to") == "test@example.com")

    # 2.8 WhatsApp DRY_RUN test
    wa_packet = {**test_packet, "action_type": "whatsapp", "to": "John Doe"}
    wa_result = gateway.execute(wa_packet, dry_run=True)
    check("AE: WhatsApp DRY_RUN success", wa_result.get("success") is True)

    # 2.9 LinkedIn DRY_RUN test
    li_packet = {**test_packet, "action_type": "linkedin", "to": "Jane Smith"}
    li_result = gateway.execute(li_packet, dry_run=True)
    check("AE: LinkedIn DRY_RUN success", li_result.get("success") is True)

    # 2.10 Unknown action type
    unk_packet = {**test_packet, "action_type": "telegram"}
    unk_result = gateway.execute(unk_packet, dry_run=False)
    check("AE: Unknown action type fails gracefully", unk_result.get("success") is False)
    check("AE: Unknown type error message", "Unknown action type" in unk_result.get("error", ""))

    # 2.11 Empty recipient guard
    empty_packet = {**test_packet, "to": ""}
    empty_result = gateway.execute(empty_packet, dry_run=False)
    check("AE: Empty recipient blocked", empty_result.get("success") is False)
    check("AE: Empty recipient error msg", "empty" in empty_result.get("error", "").lower())

    # 2.12 build_action_packet with real approved file
    test_approved = VAULT / "Approved" / "PLAN_GOLDTEST_EXEC.md"
    test_exec_source = VAULT / "Needs_Action" / "EMAIL_goldtest_exec_src.md"
    test_exec_source.write_text(
        "---\ntype: email\nfrom: vendor@external.com\nsubject: Invoice Attached\n---\n\nPlease find attached invoice.",
        encoding="utf-8",
    )
    test_approved.write_text(
        "---\nsource_type: email\npriority: HIGH\nsource_file: EMAIL_goldtest_exec_src.md\n---\n\n## Draft Reply\n\nThank you, invoice received. Will process shortly.\n\n## Steps\n1. Confirm receipt",
        encoding="utf-8",
    )
    cleanup_paths.extend([test_approved, test_exec_source])

    try:
        packet = ae.build_action_packet(test_approved)
        check("AE: build_action_packet parses", packet is not None)
        check("AE: packet action_type=email", packet.get("action_type") == "email")
        check("AE: packet recipient resolved", packet.get("to") == "vendor@external.com")
        check("AE: packet subject has Re:", packet.get("subject", "").startswith("Re:"))
        check("AE: packet draft extracted", "invoice received" in packet.get("draft", ""))
    except Exception as e:
        check("AE: build_action_packet parses", False, str(e))

    # 2.13 Seen registry
    seen = ae.load_seen()
    check("AE: load_seen returns set", isinstance(seen, set))

    # 2.14 Offline queue retry
    check("AE: retry_offline_queue callable", callable(ae.retry_offline_queue))

    # 2.15 Playwright availability check
    check("AE: _PLAYWRIGHT_AVAILABLE flag exists", hasattr(ae, "_PLAYWRIGHT_AVAILABLE"))
    pw_status = "available" if ae._PLAYWRIGHT_AVAILABLE else "not installed"
    check("AE: Playwright status noted", True, pw_status)

    # 2.16 SMTP credentials
    check("AE: GMAIL_USER set", bool(ae.GMAIL_USER), ae.GMAIL_USER or "(empty)")
    check("AE: GMAIL_APP_PASSWORD set", bool(ae.GMAIL_APP_PASSWORD), "***" if ae.GMAIL_APP_PASSWORD else "(empty)")


# ════════════════════════════════════════════════════════════════════
section("PHASE 3: WHATSAPP WATCHER — Deep Unit Tests")
# ════════════════════════════════════════════════════════════════════

sys.path.insert(0, str(VAULT / "Skills" / "WhatsApp_Watcher"))
try:
    import whatsapp_watcher as ww

    check("WA: Module import", True)
except Exception as e:
    ww = None
    check("WA: Module import", False, str(e))

if ww:
    check("WA: VAULT_PATH valid", ww.VAULT_PATH.exists())
    check("WA: NEEDS_ACTION dir", ww.NEEDS_ACTION.exists())
    check("WA: Keywords loaded", len(ww.KEYWORDS) > 0, f"{len(ww.KEYWORDS)} keywords: {', '.join(ww.KEYWORDS[:5])}")

    # 3.1 Keyword matching
    check("WA: find_keywords match", ww.find_keywords("This is URGENT please help") == ["urgent", "help"])
    check("WA: find_keywords no match", ww.find_keywords("Just a normal chat") == [])
    check("WA: find_keywords case insensitive", "invoice" in ww.find_keywords("Your Invoice is ready"))

    # 3.2 safe_sender
    check("WA: safe_sender cleans", ww.safe_sender('John "Doe" / Test') == 'John__Doe____Test')

    # 3.3 Dedup logic — write_action_file
    seen = set()
    test_wa_file = ww.NEEDS_ACTION / f"WHATSAPP_TestSender_{datetime.now().strftime('%Y%m%d')}.md"
    if test_wa_file.exists():
        test_wa_file.unlink()

    wrote = ww.write_action_file("TestSender", "Urgent: need invoice ASAP", seen)
    check("WA: write_action_file creates file", wrote is True)
    if test_wa_file.exists():
        cleanup_paths.append(test_wa_file)
        wa_content = test_wa_file.read_text(encoding="utf-8")
        check("WA: file has frontmatter type", "type: whatsapp" in wa_content)
        check("WA: file has from field", "from: TestSender" in wa_content)
        check("WA: file has message content", "Urgent: need invoice ASAP" in wa_content)
        check("WA: file has priority high", "priority: high" in wa_content)

    # Dedup
    wrote2 = ww.write_action_file("TestSender", "Another urgent msg", seen)
    check("WA: dedup blocks same sender/day", wrote2 is False)

    # 3.4 CSS selectors defined
    check("WA: SEL_CHAT_LIST defined", bool(ww.SEL_CHAT_LIST))
    check("WA: SEL_UNREAD defined", bool(ww.SEL_UNREAD))
    check("WA: SEL_MSG_TEXT defined", bool(ww.SEL_MSG_TEXT))

    # 3.5 Dashboard updater
    check("WA: update_dashboard callable", callable(ww.update_dashboard))


# ════════════════════════════════════════════════════════════════════
section("PHASE 4: LINKEDIN WATCHER — Deep Unit Tests")
# ════════════════════════════════════════════════════════════════════

sys.path.insert(0, str(VAULT / "Skills" / "LinkedIn_Watcher"))
try:
    import linkedin_watcher as lw

    check("LI: Module import", True)
except Exception as e:
    lw = None
    check("LI: Module import", False, str(e))

if lw:
    check("LI: VAULT_PATH valid", lw.VAULT_PATH.exists())
    check("LI: NEEDS_ACTION dir", lw.NEEDS_ACTION.exists())
    check("LI: Service keywords loaded", len(lw.SERVICE_KEYWORDS) > 0, f"{len(lw.SERVICE_KEYWORDS)} keywords")

    # 4.1 Keyword matching
    check("LI: keyword match", "consulting" in lw.find_service_keywords("I need consulting services"))
    check("LI: keyword multi-match", len(lw.find_service_keywords("hire me for a project quote")) >= 2)
    check("LI: keyword no match", lw.find_service_keywords("Nice weather today") == [])

    # 4.2 safe_name
    check("LI: safe_name cleans", "_" not in lw.safe_name("John") or lw.safe_name("John") == "John")

    # 4.3 Dedup — message vs comment distinction
    seen = set()
    date_str = datetime.now().strftime("%Y%m%d")
    test_li_msg = lw.NEEDS_ACTION / f"LINKEDIN_LI_Tester_{date_str}.md"
    test_li_cmt = lw.NEEDS_ACTION / f"LINKEDIN_LI_Tester_CMT_{date_str}.md"
    for f in [test_li_msg, test_li_cmt]:
        if f.exists():
            f.unlink()

    wrote_msg = lw.write_action_file("LI_Tester", "I want to hire you for consulting", "message", seen)
    check("LI: write_action_file message creates", wrote_msg is True)
    if test_li_msg.exists():
        cleanup_paths.append(test_li_msg)
        li_content = test_li_msg.read_text(encoding="utf-8")
        check("LI: file has type linkedin", "type: linkedin" in li_content)
        check("LI: file has platform field", "platform: linkedin" in li_content)

    # Same sender, same day, but COMMENT — should create separate file
    wrote_cmt = lw.write_action_file("LI_Tester", "Great post about consulting!", "comment", seen)
    check("LI: comment creates separate file", wrote_cmt is True)
    if test_li_cmt.exists():
        cleanup_paths.append(test_li_cmt)

    # Same sender, same day, same type — dedup
    wrote_dup = lw.write_action_file("LI_Tester", "Another message", "message", seen)
    check("LI: dedup blocks same sender/type/day", wrote_dup is False)

    # 4.4 Dual surface scanning
    check("LI: scan_messages function", callable(lw.scan_messages))
    check("LI: scan_notifications function", callable(lw.scan_notifications))
    check("LI: full_scan function", callable(lw.full_scan))

    # 4.5 Login check
    check("LI: ensure_logged_in function", callable(lw.ensure_logged_in))

    # 4.6 CSS selectors defined
    check("LI: SEL_MSG_UNREAD defined", bool(lw.SEL_MSG_UNREAD))
    check("LI: SEL_NOTIF_UNREAD defined", bool(lw.SEL_NOTIF_UNREAD))
    check("LI: SEL_MSG_BUBBLE defined", bool(lw.SEL_MSG_BUBBLE))

    # 4.7 Anti-detection measures in launch config
    lw_src = (VAULT / "Skills" / "LinkedIn_Watcher" / "linkedin_watcher.py").read_text(encoding="utf-8")
    check("LI: Anti-automation flag", "disable-blink-features=AutomationControlled" in lw_src)
    check("LI: Custom user agent", "user_agent=" in lw_src)
    check("LI: ignore_default_args", "ignore_default_args" in lw_src)


# ════════════════════════════════════════════════════════════════════
section("PHASE 5: CEO BRIEFING SKILL — Structural Validation")
# ════════════════════════════════════════════════════════════════════

skill_path = VAULT / ".claude" / "skills" / "ceo-briefing" / "SKILL.md"
check("CEO: SKILL.md exists", skill_path.exists())

if skill_path.exists():
    sc = skill_path.read_text(encoding="utf-8")

    # 5.1 All 6 steps present
    check("CEO: Step 1 Financial Summary", "### STEP 1: Financial Summary" in sc)
    check("CEO: Step 2 Task Performance", "### STEP 2: Task Performance" in sc)
    check("CEO: Step 3 Social Media", "### STEP 3: Social Media" in sc)
    check("CEO: Step 4 Communications Audit", "### STEP 4: Communications Audit" in sc)
    check("CEO: Step 5 Proactive Suggestions", "### STEP 5: Proactive Suggestions" in sc)
    check("CEO: Step 6 Pending Approvals", "### STEP 6: Pending Approvals" in sc)

    # 5.2 Data source paths referenced
    data_sources = [
        "/Accounting/Current_Month.md",
        "/Business_Goals.md",
        "/references/audit-rules.md",
        "/Done/",
        "/Plans/",
        "/Logs/",
        "/Pending_Approval/",
        "/Dashboard.md",
        "/System_Status.md",
    ]
    for ds in data_sources:
        check(f"CEO: Data source {ds}", ds in sc)

    # 5.3 Checkpoint/Resume logic
    check("CEO: Checkpoint JSON format", "In_Progress/ceo_" in sc)
    check("CEO: Resume logic described", "resume" in sc.lower())
    check("CEO: TASK_COMPLETE directive", "<TASK_COMPLETE>" in sc)

    # 5.4 Output format
    check("CEO: Output to /Briefings/", "/Briefings/" in sc)
    check("CEO: Monday naming convention", "Monday_CEO_Briefing.md" in sc)

    # 5.5 Revenue analysis specifics
    check("CEO: Revenue MTD metric", "Revenue MTD" in sc)
    check("CEO: Overdue invoices section", "Overdue Invoices" in sc)
    check("CEO: Unusual expenses flag", "Unusual Expenses" in sc)

    # 5.6 Bottleneck detection
    check("CEO: 1.5x threshold", "1.5x" in sc)
    check("CEO: Bottleneck severity", "Severity" in sc or "severity" in sc)

    # 5.7 Subscription audit
    check("CEO: Subscription cross-ref", "Subscription" in sc)
    check("CEO: Potential savings flag", "savings" in sc.lower())

    # 5.8 Integration
    check("CEO: Task Scheduler integration", "Task Scheduler" in sc)
    check("CEO: Ralph Wiggum loop", "Ralph Wiggum" in sc)
    check("CEO: start_ralph_task.py", "start_ralph_task.py" in sc)

# 5.9 Supporting data sources exist
check("CEO: Business_Goals.md exists", (VAULT / "Business_Goals.md").exists())
check("CEO: audit-rules.md exists", (VAULT / "references" / "audit-rules.md").exists())
check("CEO: Briefings/ dir exists", (VAULT / "Briefings").is_dir())
check("CEO: ceo_briefing.sh script", (VAULT / "scripts" / "ceo_briefing.sh").exists())
check("CEO: ceo_briefing.bat script", (VAULT / "scripts" / "ceo_briefing.bat").exists())
check("CEO: start_ralph_task.py", (VAULT / "scripts" / "start_ralph_task.py").exists())

# 5.10 Task Scheduler registration
r_ceo = subprocess.run(
    'schtasks /query /tn "AI_Employee_CEOBriefing" /fo CSV',
    capture_output=True, text=True, shell=True,
)
check("CEO: Task Scheduler registered", r_ceo.returncode == 0,
      "registered" if r_ceo.returncode == 0 else "not found")


# ════════════════════════════════════════════════════════════════════
section("PHASE 6: WATCHDOG GOLD — Unit Tests")
# ════════════════════════════════════════════════════════════════════

sys.path.insert(0, str(VAULT / "scripts"))
try:
    import watchdog_gold as wg

    check("WG: Module import", True)
except Exception as e:
    wg = None
    check("WG: Module import", False, str(e))

if wg:
    check("WG: VAULT_PATH valid", wg.VAULT_PATH.exists())
    check("WG: EXPECTED_PROCESSES defined", len(wg.EXPECTED_PROCESSES) >= 4)
    check("WG: CRASH_THRESHOLD set", wg.CRASH_THRESHOLD == 3)
    check("WG: CRASH_WINDOW_SECONDS set", wg.CRASH_WINDOW_SECONDS == 600)

    # 6.1 Crash-loop detection logic
    wg._restart_history.clear()
    wg._crash_looping.clear()

    check("WG: record_restart first call ok", wg.record_restart("test-proc") is False)
    check("WG: record_restart second call ok", wg.record_restart("test-proc") is False)
    check("WG: record_restart third triggers crash-loop", wg.record_restart("test-proc") is True)
    check("WG: crash-looping set populated", "test-proc" in wg._crash_looping)

    # Reset
    wg._restart_history.clear()
    wg._crash_looping.clear()

    # 6.2 PM2 integration
    check("WG: pm2_jlist callable", callable(wg.pm2_jlist))
    check("WG: pm2_restart callable", callable(wg.pm2_restart))

    # 6.3 System_Status.md writer
    check("WG: update_system_status callable", callable(wg.update_system_status))

    # 6.4 Vault logging
    check("WG: vault_log callable", callable(wg.vault_log))

    # 6.5 Dashboard alert
    check("WG: update_dashboard_alert callable", callable(wg.update_dashboard_alert))

    # 6.6 Crash alert file writer
    check("WG: write_crash_alert callable", callable(wg.write_crash_alert))

    # 6.7 Check processes (live test)
    summary = wg.check_processes()
    check("WG: check_processes returns dict", isinstance(summary, dict))
    check("WG: summary has online key", "online" in summary)
    check("WG: summary has total key", "total" in summary)
    check("WG: some processes online", summary.get("online", 0) >= 1,
          f"{summary.get('online', 0)}/{summary.get('total', 0)} online")

    # 6.8 System_Status.md was created/updated
    check("WG: System_Status.md exists", (VAULT / "System_Status.md").exists())


# ════════════════════════════════════════════════════════════════════
section("PHASE 7: AUDIT LOGGER + ERROR HANDLER")
# ════════════════════════════════════════════════════════════════════

sys.path.insert(0, str(VAULT / "Skills" / "Audit_Logger"))
sys.path.insert(0, str(VAULT / "Skills" / "Error_Recovery"))

try:
    from audit_logger import AuditLogger
    audit = AuditLogger()
    check("AUDIT: AuditLogger import", True)
    check("AUDIT: log_action callable", callable(audit.log_action))

    # Test audit logging
    audit.log_action(
        action_type="gold_test",
        actor="test_gold_tier_final",
        domain="test",
        target="test_file.md",
        parameters={"phase": "validation"},
        result="success",
    )
    check("AUDIT: log_action succeeded", True)
except Exception as e:
    check("AUDIT: AuditLogger import", False, str(e))

try:
    from error_handler import ErrorHandler
    eh = ErrorHandler()
    check("ERR: ErrorHandler import", True)
    check("ERR: handle callable", callable(eh.handle))
    check("ERR: with_retry callable", callable(eh.with_retry))

    # Test retry logic
    _retry_counter = {"n": 0}
    def flaky_func():
        _retry_counter["n"] += 1
        if _retry_counter["n"] < 2:
            raise ValueError("transient error")
        return "ok"

    result = eh.with_retry(flaky_func, max_attempts=3, error_context="gold_test")
    check("ERR: with_retry succeeds after transient", result == "ok")
    check("ERR: with_retry called correct times", _retry_counter["n"] == 2)
except Exception as e:
    check("ERR: ErrorHandler import", False, str(e))


# ════════════════════════════════════════════════════════════════════
section("PHASE 8: E2E PIPELINE -- Plan > Approval > Execute (DRY_RUN)")
# ════════════════════════════════════════════════════════════════════

if ag and ae:
    # Step 1: Create a test plan with email to unknown contact
    e2e_source = VAULT / "Needs_Action" / "EMAIL_e2e_goldtest.md"
    e2e_plan = VAULT / "Plans" / "PLAN_E2E_GOLDTEST.md"

    e2e_source.write_text(
        "---\ntype: email\nfrom: e2e_test@newclient.org\nsubject: Urgent Project\nreceived: 2026-03-06T12:00:00Z\n---\n\nWe need your help with a new project ASAP.",
        encoding="utf-8",
    )
    e2e_plan.write_text(
        "---\nstatus: pending_approval\npriority: HIGH\nsource_type: email\nsource_file: EMAIL_e2e_goldtest.md\n---\n\n## Objective\nReply to urgent project inquiry.\n\n## Draft Reply\n\nThank you for reaching out. I would be happy to help with your project. Let me review the details and get back to you by end of day.\n\nBest regards\n\n## Steps\n1. Send reply",
        encoding="utf-8",
    )
    cleanup_paths.extend([e2e_source, e2e_plan])

    # Step 2: Run Approval Generator to detect + create approval request
    ag_seen = set()
    ag_contacts = ag.load_known_contacts()
    # Clean old e2e approvals
    for f in (VAULT / "Pending_Approval").glob("APPROVAL_*e2e*"):
        f.unlink()
    for f in (VAULT / "Pending_Approval").glob("APPROVAL_*E2E*"):
        f.unlink()

    plan_text = e2e_plan.read_text(encoding="utf-8")
    plan_fm = ag.parse_front_matter(plan_text)
    plan_body = ag.strip_front_matter(plan_text)
    e2e_sensitive = ag.detect_sensitive_actions(e2e_plan, plan_fm, plan_body, ag_contacts)

    check("E2E: Approval Generator detects sensitive action",
          len(e2e_sensitive) >= 1, f"{len(e2e_sensitive)} action(s)")

    approval_path = None
    if e2e_sensitive:
        approval_path = ag.write_approval_file(e2e_sensitive[0], ag_seen)
        check("E2E: Approval request created", approval_path is not None and approval_path.exists())
        if approval_path:
            cleanup_paths.append(approval_path)

    # Step 3: Simulate human approval — move plan to /Approved with correct frontmatter
    if approval_path and approval_path.exists():
        # Create an "approved" version of the plan in /Approved
        approved_file = VAULT / "Approved" / "PLAN_E2E_GOLDTEST.md"
        # Copy plan to Approved (this is what the human would do)
        shutil.copy2(str(e2e_plan), str(approved_file))
        cleanup_paths.append(approved_file)

        check("E2E: Plan moved to /Approved", approved_file.exists())

        # Step 4: Run Action Executor in DRY_RUN
        ae_seen = ae.load_seen()
        # Remove from seen if previously processed
        ae_seen.discard("PLAN_E2E_GOLDTEST.md")
        ae.save_seen(ae_seen)

        try:
            packet = ae.build_action_packet(approved_file)
            check("E2E: Executor parses approved file", packet is not None)
            check("E2E: Executor resolves recipient",
                  packet.get("to") == "e2e_test@newclient.org")
            check("E2E: Executor extracts draft",
                  "happy to help" in packet.get("draft", ""))
            check("E2E: Executor resolves subject",
                  packet.get("subject", "").startswith("Re:"))

            # Execute in DRY_RUN
            gateway = ae.MCPGateway()
            result = gateway.execute(packet, dry_run=True)
            check("E2E: DRY_RUN execution succeeds", result.get("success") is True)
            check("E2E: DRY_RUN has correct recipient",
                  result.get("would_send", {}).get("to") == "e2e_test@newclient.org")
            check("E2E: DRY_RUN body matches draft",
                  "happy to help" in result.get("would_send", {}).get("body", ""))

        except Exception as e:
            check("E2E: Executor parses approved file", False, str(e))
    else:
        check("E2E: Pipeline skipped (approval not created)", False)
else:
    check("E2E: Pipeline skipped (modules not loaded)", False)


# ════════════════════════════════════════════════════════════════════
section("PHASE 9: CROSS-COMPONENT CONSISTENCY")
# ════════════════════════════════════════════════════════════════════

# 9.1 All Gold skills have README
gold_skills = [
    "Approval_Generator",
    "MCP_Action_Executor",
    "WhatsApp_Watcher",
    "LinkedIn_Watcher",
]
for skill in gold_skills:
    readme = VAULT / "Skills" / skill / "README.md"
    check(f"XCHECK: {skill} has README", readme.exists())

# 9.2 All Gold skills have requirements.txt
for skill in gold_skills:
    req = VAULT / "Skills" / skill / "requirements.txt"
    check(f"XCHECK: {skill} has requirements.txt", req.exists())

# 9.3 All Gold skills have .env.example
for skill in gold_skills:
    env = VAULT / "Skills" / skill / ".env.example"
    check(f"XCHECK: {skill} has .env.example", env.exists())

# 9.4 All Gold skills have examples/
for skill in gold_skills:
    examples = list((VAULT / "Skills" / skill / "examples").glob("*.md"))
    check(f"XCHECK: {skill} has examples", len(examples) > 0, f"{len(examples)} example(s)")

# 9.5 Root .env exists
check("XCHECK: Root .env exists", (VAULT / ".env").exists())

# 9.6 Dashboard.md has Gold tier references
dash_text = (VAULT / "Dashboard.md").read_text(encoding="utf-8") if (VAULT / "Dashboard.md").exists() else ""
check("XCHECK: Dashboard.md exists", bool(dash_text))

# 9.7 CLAUDE.md references Gold tier
claude_text = (VAULT / "CLAUDE.md").read_text(encoding="utf-8") if (VAULT / "CLAUDE.md").exists() else ""
check("XCHECK: CLAUDE.md references Gold tier", "Gold" in claude_text)
check("XCHECK: CLAUDE.md lists Approval_Generator", "Approval_Generator" in claude_text)
check("XCHECK: CLAUDE.md lists MCP_Action_Executor", "MCP_Action_Executor" in claude_text)
check("XCHECK: CLAUDE.md lists WhatsApp_Watcher", "WhatsApp_Watcher" in claude_text)
check("XCHECK: CLAUDE.md lists LinkedIn_Watcher", "LinkedIn_Watcher" in claude_text)

# 9.8 Vault log integrity
today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
log_file = VAULT / "Logs" / f"{today}.json"
if log_file.exists():
    try:
        data = json.loads(log_file.read_text(encoding="utf-8"))
        check("XCHECK: Today's log valid JSON", True)
        entries = data.get("entries", [])
        check("XCHECK: Log has entries", len(entries) > 0, f"{len(entries)}")
        # Check for required fields
        if entries:
            last = entries[-1]
            required_fields = ["timestamp", "level", "component", "event"]
            has_all = all(f in last for f in required_fields)
            check("XCHECK: Log entry has required fields", has_all)
    except json.JSONDecodeError as e:
        check("XCHECK: Today's log valid JSON", False, str(e))
else:
    check("XCHECK: Today's log exists", False, "no log file for today")

# 9.9 PM2 processes running
r_pm2 = subprocess.run("pm2 jlist", capture_output=True, text=True, shell=True)
try:
    pm2_apps = json.loads(r_pm2.stdout)
    online_procs = [a["name"] for a in pm2_apps if a.get("pm2_env", {}).get("status") == "online"]
    check("XCHECK: PM2 has online processes", len(online_procs) >= 1,
          f"{len(online_procs)}: {', '.join(online_procs)}")
except Exception:
    check("XCHECK: PM2 accessible", False)

# 9.10 Ecosystem config has Gold-aware entries
eco = VAULT / "ecosystem.config.js"
if eco.exists():
    eco_text = eco.read_text(encoding="utf-8")
    check("XCHECK: ecosystem.config.js exists", True)
else:
    check("XCHECK: ecosystem.config.js exists", False)


# ════════════════════════════════════════════════════════════════════
# CLEANUP
# ════════════════════════════════════════════════════════════════════

print()
print("-" * 66)
print("  Cleaning up test artifacts...")
cleaned = 0
for p in cleanup_paths:
    try:
        if p.exists():
            p.unlink()
            cleaned += 1
    except Exception:
        pass

# Also clean any .approval_seen.json test pollution
ag_seen_file = VAULT / "Skills" / "Approval_Generator" / ".approval_seen.json"
if ag_seen_file.exists():
    try:
        seen_data = json.loads(ag_seen_file.read_text(encoding="utf-8"))
        cleaned_data = [k for k in seen_data if "GOLDTEST" not in k and "E2E" not in k]
        ag_seen_file.write_text(json.dumps(cleaned_data, indent=2), encoding="utf-8")
    except Exception:
        pass

# Clean executor seen
ae_seen_file = VAULT / "Skills" / "MCP_Action_Executor" / ".executor_seen.json"
if ae_seen_file.exists():
    try:
        seen_data = json.loads(ae_seen_file.read_text(encoding="utf-8"))
        cleaned_data = [k for k in seen_data if "GOLDTEST" not in k and "E2E" not in k]
        ae_seen_file.write_text(json.dumps(cleaned_data, indent=2), encoding="utf-8")
    except Exception:
        pass

# Clean WA/LI seen registries
for registry in [
    VAULT / "Skills" / "WhatsApp_Watcher" / ".whatsapp_seen.json",
    VAULT / "Skills" / "LinkedIn_Watcher" / ".linkedin_seen.json",
]:
    if registry.exists():
        try:
            seen_data = json.loads(registry.read_text(encoding="utf-8"))
            cleaned_data = [k for k in seen_data if "TestSender" not in k and "LI_Tester" not in k]
            registry.write_text(json.dumps(cleaned_data, indent=2), encoding="utf-8")
        except Exception:
            pass

print(f"  {cleaned} file(s) removed.")


# ════════════════════════════════════════════════════════════════════
# FINAL SUMMARY
# ════════════════════════════════════════════════════════════════════

section("FINAL GOLD TIER VALIDATION SUMMARY")

passed = sum(1 for r in results if r["passed"])
total = len(results)
failed_list = [r for r in results if not r["passed"]]
pct = (passed / total * 100) if total else 0

# Phase breakdown
phases = {}
current_phase = "Unknown"
for r in results:
    name = r["name"]
    if name.startswith("AG:"):
        current_phase = "Approval Generator"
    elif name.startswith("AE:"):
        current_phase = "MCP Action Executor"
    elif name.startswith("WA:"):
        current_phase = "WhatsApp Watcher"
    elif name.startswith("LI:"):
        current_phase = "LinkedIn Watcher"
    elif name.startswith("CEO:"):
        current_phase = "CEO Briefing"
    elif name.startswith("WG:"):
        current_phase = "Watchdog Gold"
    elif name.startswith("AUDIT:") or name.startswith("ERR:"):
        current_phase = "Audit/Error"
    elif name.startswith("E2E:"):
        current_phase = "E2E Pipeline"
    elif name.startswith("XCHECK:"):
        current_phase = "Cross-Check"

    if current_phase not in phases:
        phases[current_phase] = {"passed": 0, "total": 0}
    phases[current_phase]["total"] += 1
    if r["passed"]:
        phases[current_phase]["passed"] += 1

print()
print("  Component Breakdown:")
print("  " + "-" * 50)
for phase, stats in phases.items():
    p_pct = (stats["passed"] / stats["total"] * 100) if stats["total"] else 0
    status = "OK" if stats["passed"] == stats["total"] else "!!"
    print(f"  [{status}]  {phase:<25} {stats['passed']}/{stats['total']} ({p_pct:.0f}%)")

print("  " + "-" * 50)
print(f"  TOTAL: {passed}/{total} PASSED ({pct:.1f}%)")
print()

if failed_list:
    print(f"  FAILURES ({len(failed_list)}):")
    for f in failed_list:
        d = f"  --  {f['detail']}" if f["detail"] else ""
        print(f"    - {f['name']}{d}")
else:
    print("  ALL CHECKS PASSED!")
    print("  GOLD TIER: PRODUCTION READY!")

# Save results
output = {
    "date": datetime.now(timezone.utc).isoformat(),
    "tier": "Gold",
    "total": total,
    "passed": passed,
    "failed": len(failed_list),
    "pct": round(pct, 1),
    "phases": {k: v for k, v in phases.items()},
    "failures": [{"name": f["name"], "detail": f["detail"]} for f in failed_list],
}
out_path = VAULT / "Logs" / "gold_tier_validation.json"
out_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
print(f"\n  Results saved: {out_path}")
