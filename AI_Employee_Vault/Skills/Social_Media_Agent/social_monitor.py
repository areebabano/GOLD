#!/usr/bin/env python3
"""
Social Monitor — Gold Tier Agent Skill
========================================
Runs every 6 hours (via PM2 cron_restart) to:

1. Execute approved social media posts from /Social_Queue/ (status: approved)
2. Generate daily social summary in /Business/Social_Summary_YYYY-MM-DD.md

DRY_RUN mode (default: True)
-----------------------------
Logs intended posts without calling any API.
Set SOCIAL_DRY_RUN=false in .env for live execution.

Usage:
    python social_monitor.py            # single pass
    python social_monitor.py --watch    # continuous polling (for PM2)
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

# ── Social Media Agent ───────────────────────────────────────────────────────
from social_media_agent import SocialMediaAgent

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [%(levelname)-8s]  %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "social_monitor.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("social_monitor")

# ── Configuration ─────────────────────────────────────────────────────────────
VAULT_PATH = Path(os.getenv(
    "VAULT_PATH",
    str(Path(__file__).resolve().parents[2]),
)).resolve()

SOCIAL_QUEUE  = VAULT_PATH / "Social_Queue"
DONE_DIR      = VAULT_PATH / "Done"
BUSINESS_DIR  = VAULT_PATH / "Business"
LOGS_DIR      = VAULT_PATH / "Logs"
SOCIAL_LOG    = LOGS_DIR / "social_log.json"
DASHBOARD     = VAULT_PATH / "Dashboard.md"

DRY_RUN       = os.getenv("SOCIAL_DRY_RUN", "true").lower() == "true"
POLL_INTERVAL = int(os.getenv("SOCIAL_POLL_INTERVAL", "21600"))  # 6 hours

ACTOR = "Social Monitor (Gold Tier)"


# ── Frontmatter parser ───────────────────────────────────────────────────────

def parse_frontmatter(text: str) -> dict:
    """Return YAML frontmatter fields as a dict."""
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
    if not m:
        return {}
    fm: dict = {}
    current_key = None
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith(" "):
            key, _, val = line.partition(":")
            current_key = key.strip()
            fm[current_key] = val.strip()
        elif current_key and line.startswith("  "):
            # Multi-line value (content field)
            existing = fm.get(current_key, "")
            fm[current_key] = (existing + "\n" + line.strip()).strip()
    return fm


def update_frontmatter_field(text: str, field: str, new_value: str) -> str:
    """Replace a frontmatter field value in-place."""
    pattern = rf"(^{re.escape(field)}:\s*)(.+)$"
    updated = re.sub(pattern, rf"\g<1>{new_value}", text, count=1, flags=re.MULTILINE)
    return updated


# ── Process approved posts ────────────────────────────────────────────────────

def process_approved_posts(agent: SocialMediaAgent) -> int:
    """
    Scan /Social_Queue/ for posts with status: approved.
    Execute them (or dry-run), update status to posted, save post_id.
    Returns count of posts executed.
    """
    if not SOCIAL_QUEUE.exists():
        return 0

    executed = 0

    for filepath in sorted(SOCIAL_QUEUE.glob("DRAFT_*.md")):
        try:
            text = filepath.read_text(encoding="utf-8")
            fm = parse_frontmatter(text)

            if fm.get("status") != "approved":
                continue

            platform = fm.get("platform", "").lower()
            content = fm.get("content", "").strip()
            image_path = fm.get("image_path", "null")
            if image_path in ("null", "None", ""):
                image_path = None

            if not content:
                log.warning("Empty content in %s — skipping", filepath.name)
                continue

            log.info("Executing approved post: %s [%s]", filepath.name, platform)

            # ── Execute post ──────────────────────────────────────────────────
            results = []

            if platform in ("facebook", "both"):
                result = agent.post_to_facebook(content, image_path)
                results.append(("facebook", result))

            if platform in ("instagram", "both"):
                if not image_path:
                    log.warning("Instagram post in %s has no image — skipping IG", filepath.name)
                    results.append(("instagram", {
                        "success": False,
                        "platform": "instagram",
                        "error": "No image provided",
                    }))
                else:
                    result = agent.post_to_instagram(content, image_path)
                    results.append(("instagram", result))

            # ── Update draft file status ──────────────────────────────────────
            all_success = all(r.get("success") for _, r in results)
            post_ids = []
            for plat, r in results:
                pid = r.get("post_id", "")
                if pid:
                    post_ids.append(f"{plat}:{pid}")

            new_status = "posted" if all_success else "partial_failure"
            text = update_frontmatter_field(text, "status", new_status)

            if post_ids:
                text = update_frontmatter_field(text, "post_id", " | ".join(post_ids))

            filepath.write_text(text, encoding="utf-8")

            # Move to Done if fully posted
            if all_success and not DRY_RUN:
                DONE_DIR.mkdir(exist_ok=True)
                dest = DONE_DIR / filepath.name
                if dest.exists():
                    stem = filepath.stem
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    dest = DONE_DIR / f"{stem}_{ts}.md"
                import shutil
                shutil.move(str(filepath), str(dest))
                log.info("Posted and archived: %s → Done/%s", filepath.name, dest.name)

            # ── Audit log ─────────────────────────────────────────────────────
            audit.log_action(
                action_type="social_execute",
                actor="social_monitor",
                domain="business",
                target=filepath.name,
                parameters={
                    "platform": platform,
                    "results": [{"p": p, "ok": r.get("success")} for p, r in results],
                    "dry_run": DRY_RUN,
                },
                result="success" if all_success else "partial",
            )

            executed += 1

        except Exception as exc:
            log.error("Error processing %s: %s", filepath.name, exc, exc_info=True)
            error_handler.handle(
                "LOGIC_ERROR",
                context=f"Social monitor failed on {filepath.name}: {exc}",
                file_path=filepath,
            )

    return executed


# ── Social summary generator ─────────────────────────────────────────────────

def generate_social_summary() -> Path | None:
    """
    Generate /Business/Social_Summary_YYYY-MM-DD.md with:
    - Posts made today
    - Platforms used
    - Upcoming scheduled posts
    """
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # ── Load social log ───────────────────────────────────────────────────────
    entries: list[dict] = []
    if SOCIAL_LOG.exists():
        try:
            data = json.loads(SOCIAL_LOG.read_text(encoding="utf-8"))
            entries = data.get("entries", []) if isinstance(data, dict) else data
        except (json.JSONDecodeError, OSError):
            pass

    # Filter today's events
    today_entries = [
        e for e in entries
        if e.get("timestamp", "").startswith(today)
    ]

    posts_made = [e for e in today_entries if e.get("event") in ("post_published", "dry_run_post")]
    posts_scheduled = [e for e in today_entries if e.get("event") == "post_scheduled"]

    # Platform breakdown
    platforms_used: dict[str, int] = {}
    for e in posts_made:
        p = e.get("platform", "unknown")
        platforms_used[p] = platforms_used.get(p, 0) + 1

    # ── Upcoming scheduled posts from /Social_Queue ───────────────────────────
    upcoming: list[dict] = []
    if SOCIAL_QUEUE.exists():
        for f in sorted(SOCIAL_QUEUE.glob("DRAFT_*.md")):
            try:
                fm = parse_frontmatter(f.read_text(encoding="utf-8"))
                if fm.get("status") in ("draft", "approved"):
                    upcoming.append({
                        "file": f.name,
                        "platform": fm.get("platform", "?"),
                        "scheduled": fm.get("scheduled_time", "—"),
                        "status": fm.get("status", "?"),
                        "content": fm.get("content", "")[:60],
                    })
            except Exception:
                continue

    # ── Build markdown ────────────────────────────────────────────────────────
    platform_rows = "\n".join(
        f"| {p} | {c} |" for p, c in platforms_used.items()
    ) or "| — | 0 |"

    post_rows = []
    for e in posts_made:
        plat = e.get("platform", "?")
        preview = e.get("content_preview", "—")[:50]
        ts = e.get("timestamp", "—")
        dry = " [DRY_RUN]" if e.get("result", {}).get("dry_run") else ""
        post_rows.append(f"| {ts} | {plat} | {preview} | {dry.strip() or 'Live'} |")

    post_table = "\n".join(post_rows) or "| — | — | No posts today | — |"

    upcoming_rows = []
    for u in upcoming:
        upcoming_rows.append(
            f"| {u['file']} | {u['platform']} | {u['scheduled']} | {u['status']} | {u['content']}… |"
        )
    upcoming_table = "\n".join(upcoming_rows) or "| — | — | — | — | No upcoming posts |"

    content = f"""# Social Media Summary — {today}

**Generated:** {now_iso}
**Period:** {today}

---

## Posts Made Today

| Timestamp | Platform | Content | Mode |
|-----------|----------|---------|------|
{post_table}

**Total:** {len(posts_made)} post(s)

---

## Platforms Used

| Platform | Posts |
|----------|-------|
{platform_rows}

---

## Upcoming Scheduled Posts

| File | Platform | Scheduled | Status | Preview |
|------|----------|-----------|--------|---------|
{upcoming_table}

---

## Activity Log

- Posts published: {len(posts_made)}
- Posts scheduled: {len(posts_scheduled)}
- Upcoming in queue: {len(upcoming)}

---

*Auto-generated by {ACTOR} — {now_iso}*
"""

    BUSINESS_DIR.mkdir(exist_ok=True)
    summary_path = BUSINESS_DIR / f"Social_Summary_{today}.md"
    summary_path.write_text(content, encoding="utf-8")
    log.info("Social summary generated: %s", summary_path.name)

    return summary_path


# ── Dashboard updater ─────────────────────────────────────────────────────────

def update_dashboard(event: str, filename: str) -> None:
    """Insert a Recent Activity row in Dashboard.md."""
    if not DASHBOARD.exists():
        return

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = DASHBOARD.read_text(encoding="utf-8")

    row = f"\n| {now} | {event} | {filename} | {ACTOR} |\n"
    sentinel = "---\n\n## Flags & Alerts"
    if sentinel in text:
        text = text.replace(sentinel, row + sentinel)
    else:
        text += row

    text = re.sub(r"\*\*Last Updated:\*\* .+", f"**Last Updated:** {now}", text)
    DASHBOARD.write_text(text, encoding="utf-8")


# ── Vault log ─────────────────────────────────────────────────────────────────

def vault_log(event: str, details: str = "") -> None:
    """Append an entry to /Logs/YYYY-MM-DD.json."""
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
        "component": "SocialMonitor",
        "event": event,
        "status": "success",
        "actor": ACTOR,
    }
    if details:
        entry["details"] = details

    data["entries"].append(entry)
    log_file.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ── Main loop ─────────────────────────────────────────────────────────────────

def run_once() -> None:
    """Single pass: execute approved posts + generate summary."""
    agent = SocialMediaAgent()

    # 1. Execute approved posts
    count = process_approved_posts(agent)
    log.info("Executed %d approved post(s)", count)

    # 2. Generate social summary
    summary_path = generate_social_summary()
    if summary_path:
        update_dashboard("social_summary_generated", summary_path.name)
        vault_log("social_summary_generated", summary_path.name)


def main() -> None:
    parser = argparse.ArgumentParser(description="Social Monitor — Gold Tier")
    parser.add_argument("--watch", action="store_true", help="Run continuously (PM2 managed)")
    args = parser.parse_args()

    log.info("=" * 62)
    log.info("  Social Monitor — Gold Tier")
    log.info("  Vault       : %s", VAULT_PATH)
    log.info("  Social Queue: %s", SOCIAL_QUEUE)
    log.info("  DRY_RUN     : %s", DRY_RUN)
    log.info("  Poll        : every %ds (%dh)", POLL_INTERVAL, POLL_INTERVAL // 3600)
    log.info("=" * 62)

    if args.watch:
        log.info("Watch mode — press Ctrl+C to stop.")
        try:
            while True:
                run_once()
                log.info("Next cycle in %ds ...", POLL_INTERVAL)
                time.sleep(POLL_INTERVAL)
        except KeyboardInterrupt:
            log.info("\nStopped by user.")
    else:
        run_once()
        log.info("Single pass complete.")


if __name__ == "__main__":
    main()
