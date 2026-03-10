#!/usr/bin/env python3
"""
Twitter Watcher — Gold Tier Agent Skill
=========================================
Runs every 2 hours (PM2 cron_restart) to:

1. Check mentions and DMs via Twitter API v2 (or generate sample data in DRY_RUN)
2. Flag urgent mentions matching Company_Handbook keywords
   → Creates /Needs_Action/Business/TWITTER_MENTION_<id>.md
3. Generate /Business/Twitter_Summary_<date>.md with:
   - New mentions count, DM count
   - Urgent flags
   - Suggested tweet for today (from Business_Goals.md)

Usage:
    python twitter_watcher.py            # single pass
    python twitter_watcher.py --watch    # continuous polling (PM2)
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

# ── Twitter Agent ────────────────────────────────────────────────────────────
from twitter_agent import TwitterAgent

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [%(levelname)-8s]  %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "twitter_watcher.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("twitter_watcher")

# ── Configuration ─────────────────────────────────────────────────────────────
VAULT_PATH = Path(os.getenv(
    "VAULT_PATH",
    str(Path(__file__).resolve().parents[2]),
)).resolve()

BUSINESS_DIR      = VAULT_PATH / "Business"
NEEDS_ACTION_BIZ  = VAULT_PATH / "Needs_Action" / "Business"
BRIEFINGS_DIR     = VAULT_PATH / "Briefings"
LOGS_DIR          = VAULT_PATH / "Logs"
SOCIAL_LOG        = LOGS_DIR / "social_log.json"
DASHBOARD         = VAULT_PATH / "Dashboard.md"
HANDBOOK_PATH     = VAULT_PATH / "Company_Handbook.md"
GOALS_PATH        = VAULT_PATH / "Business_Goals.md"

DRY_RUN       = os.getenv("TWITTER_DRY_RUN", "true").lower() == "true"
POLL_INTERVAL = int(os.getenv("TWITTER_POLL_INTERVAL", "7200"))  # 2 hours

TWITTER_BEARER_TOKEN = os.getenv("TWITTER_BEARER_TOKEN", "")
TWITTER_USER_ID      = os.getenv("TWITTER_USER_ID", "")

ACTOR = "Twitter Watcher (Gold Tier)"

# Dedup registry
SEEN_REGISTRY = Path(__file__).parent / ".twitter_seen.json"

# ── Urgency keywords ─────────────────────────────────────────────────────────
# Base urgency keywords + loaded from Company_Handbook if available
URGENCY_KEYWORDS = [
    "urgent", "emergency", "critical", "asap", "immediately",
    "deadline", "overdue", "breach", "outage", "lawsuit",
    "complaint", "refund", "escalate", "security", "hack",
    "down", "broken", "failure", "suspended", "terminated",
]


def load_handbook_keywords() -> list[str]:
    """Extract additional keywords from Company_Handbook.md if it exists."""
    if not HANDBOOK_PATH.exists():
        return []

    text = HANDBOOK_PATH.read_text(encoding="utf-8").lower()
    # Look for flagged terms in the handbook
    extra = []
    # Extract words near "flag", "alert", "urgent", "critical"
    for pattern in [
        r"flag.*?[:]\s*(.+)",
        r"alert.*?[:]\s*(.+)",
        r"escalat.*?[:]\s*(.+)",
    ]:
        for m in re.finditer(pattern, text):
            words = re.findall(r"[a-z]{4,}", m.group(1))
            extra.extend(words[:5])  # Cap per match

    return list(set(extra))


def get_all_urgency_keywords() -> list[str]:
    """Combine base + handbook keywords."""
    handbook_kw = load_handbook_keywords()
    combined = list(set(URGENCY_KEYWORDS + handbook_kw))
    return combined


# ── Seen registry ────────────────────────────────────────────────────────────

def load_seen() -> set:
    if SEEN_REGISTRY.exists():
        try:
            return set(json.loads(SEEN_REGISTRY.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            return set()
    return set()


def save_seen(seen: set) -> None:
    SEEN_REGISTRY.write_text(
        json.dumps(sorted(seen), indent=2), encoding="utf-8"
    )


# ── Mention checking ─────────────────────────────────────────────────────────

def check_urgency(text: str, keywords: list[str]) -> list[str]:
    """Return list of matched urgency keywords found in text."""
    text_lower = text.lower()
    return [kw for kw in keywords if kw in text_lower]


def generate_sample_mentions() -> list[dict]:
    """Generate sample mention data for DRY_RUN testing."""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [
        {
            "id": "sample_001",
            "text": "@company Great product launch! When is the next feature update?",
            "author_id": "user_123",
            "created_at": now_iso,
        },
        {
            "id": "sample_002",
            "text": "@company URGENT: Our account seems to have a billing issue, please help ASAP",
            "author_id": "user_456",
            "created_at": now_iso,
        },
        {
            "id": "sample_003",
            "text": "@company Love the new dashboard! Keep it up",
            "author_id": "user_789",
            "created_at": now_iso,
        },
    ]


def generate_sample_dms() -> list[dict]:
    """Generate sample DM data for DRY_RUN testing."""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [
        {
            "id": "dm_001",
            "text": "Hi, I have a question about pricing for enterprise plans.",
            "sender_id": "user_321",
            "created_at": now_iso,
        },
    ]


def fetch_mentions(agent: TwitterAgent) -> list[dict]:
    """Fetch recent mentions — live API or sample data."""
    if DRY_RUN:
        log.info("[DRY_RUN] Generating sample mention data for testing")
        return generate_sample_mentions()

    if not TWITTER_BEARER_TOKEN or not TWITTER_USER_ID:
        log.warning("TWITTER_BEARER_TOKEN or TWITTER_USER_ID not set — no mentions fetched")
        return []

    try:
        resp = agent._api_get_mentions(TWITTER_USER_ID, max_results=20)
        return resp.get("data", [])
    except Exception as exc:
        log.error("Failed to fetch mentions: %s", exc)
        return []


def fetch_dms() -> list[dict]:
    """Fetch recent DMs — live API or sample data."""
    if DRY_RUN:
        log.info("[DRY_RUN] Generating sample DM data for testing")
        return generate_sample_dms()

    # Twitter API v2 DM endpoints require elevated access
    # For now, return empty in live mode — can be extended with DM API
    log.info("DM fetching requires elevated API access — skipping")
    return []


# ── Flag urgent mentions ─────────────────────────────────────────────────────

def flag_urgent_mention(mention: dict, matched_keywords: list[str]) -> Path:
    """Create /Needs_Action/Business/TWITTER_MENTION_<id>.md for urgent mentions."""
    NEEDS_ACTION_BIZ.mkdir(parents=True, exist_ok=True)

    mention_id = mention.get("id", "unknown")
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    filename = f"TWITTER_MENTION_{mention_id}.md"
    filepath = NEEDS_ACTION_BIZ / filename

    content = (
        f"---\n"
        f"type: twitter_mention\n"
        f"source_type: social\n"
        f"platform: twitter\n"
        f"mention_id: {mention_id}\n"
        f"author_id: {mention.get('author_id', 'unknown')}\n"
        f"priority: HIGH\n"
        f"urgency_keywords: {', '.join(matched_keywords)}\n"
        f"created: {now_iso}\n"
        f"status: pending\n"
        f"---\n\n"
        f"## Urgent Twitter Mention\n\n"
        f"**Mention ID:** {mention_id}\n"
        f"**Author:** {mention.get('author_id', 'unknown')}\n"
        f"**Time:** {mention.get('created_at', now_iso)}\n"
        f"**Urgency Keywords:** {', '.join(matched_keywords)}\n\n"
        f"### Content\n\n"
        f"> {mention.get('text', '')}\n\n"
        f"### Suggested Action\n\n"
        f"Review and respond to this urgent mention. "
        f"Consider creating a reply via the Twitter Agent.\n"
    )

    filepath.write_text(content, encoding="utf-8")
    log.warning("Urgent mention flagged: %s (keywords: %s)", filename, matched_keywords)

    audit.log_action(
        action_type="twitter_urgent_flag",
        actor="twitter_watcher",
        domain="business",
        target=filename,
        parameters={
            "mention_id": mention_id,
            "keywords": matched_keywords,
        },
        result="success",
    )

    return filepath


# ── Suggested tweet generator ─────────────────────────────────────────────────

def generate_suggested_tweet() -> str:
    """Generate a suggested tweet based on Business_Goals.md."""
    if not GOALS_PATH.exists():
        return "Share an update about our latest progress and upcoming features!"

    text = GOALS_PATH.read_text(encoding="utf-8")

    # Extract key goals/targets for tweet inspiration
    suggestions = []

    # Look for revenue targets
    revenue_match = re.search(r"revenue.*?(\$[\d,]+)", text, re.IGNORECASE)
    if revenue_match:
        suggestions.append(
            f"Working towards our {revenue_match.group(1)} revenue target! "
            "Every milestone matters. #growth #startup"
        )

    # Look for KPIs
    kpi_match = re.search(r"KPI.*?:\s*(.+)", text, re.IGNORECASE)
    if kpi_match:
        suggestions.append(
            f"Tracking our KPIs closely: {kpi_match.group(1).strip()[:100]} "
            "#productivity #goals"
        )

    # Default suggestion
    if not suggestions:
        suggestions.append(
            "Building the future of autonomous business operations. "
            "AI-powered productivity that works while you sleep. #AI #automation"
        )

    return suggestions[0]


# ── Twitter Summary generator ────────────────────────────────────────────────

def generate_twitter_summary(
    mentions: list[dict],
    dms: list[dict],
    urgent_count: int,
    suggested_tweet: str,
) -> Path:
    """Generate /Business/Twitter_Summary_<date>.md."""
    BUSINESS_DIR.mkdir(parents=True, exist_ok=True)

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    dry_tag = " [DRY_RUN]" if DRY_RUN else ""

    # Mention rows
    mention_rows = []
    for m in mentions[:10]:
        mid = m.get("id", "?")
        preview = m.get("text", "")[:60].replace("\n", " ")
        ts = m.get("created_at", "—")
        mention_rows.append(f"| {mid} | {preview} | {ts} |")

    mention_table = "\n".join(mention_rows) or "| — | No mentions | — |"

    # Upcoming from Social_Queue
    upcoming = []
    social_queue = VAULT_PATH / "Social_Queue"
    if social_queue.exists():
        for f in sorted(social_queue.glob("DRAFT_TWITTER_*.md")):
            try:
                text = f.read_text(encoding="utf-8")
                fm_match = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
                if fm_match:
                    for line in fm_match.group(1).splitlines():
                        if line.startswith("scheduled_time:"):
                            sched = line.split(":", 1)[1].strip()
                            upcoming.append(f"| {f.name} | {sched} |")
                            break
            except Exception:
                continue

    upcoming_table = "\n".join(upcoming) or "| — | No scheduled tweets |"

    content = f"""# Twitter Summary — {today}{dry_tag}

**Generated:** {now_iso}
**Mode:** {'DRY_RUN (sample data)' if DRY_RUN else 'Live API'}

---

## Overview

| Metric | Value |
|--------|-------|
| New Mentions | {len(mentions)} |
| DMs Received | {len(dms)} |
| Urgent Flags | {urgent_count} |

---

## Recent Mentions

| ID | Content | Time |
|----|---------|------|
{mention_table}

---

## Upcoming Scheduled Tweets

| Draft File | Scheduled Time |
|-----------|----------------|
{upcoming_table}

---

## Suggested Tweet for Today

> {suggested_tweet}

**Characters:** {len(suggested_tweet)}/280

---

*Auto-generated by {ACTOR} — {now_iso}*
"""

    summary_path = BUSINESS_DIR / f"Twitter_Summary_{today}.md"
    summary_path.write_text(content, encoding="utf-8")
    log.info("Twitter summary generated: %s", summary_path.name)

    return summary_path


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
        "component": "TwitterWatcher",
        "event": event,
        "status": "success",
        "actor": ACTOR,
    }
    if details:
        entry["details"] = details

    data["entries"].append(entry)
    log_file.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ── Dashboard updater ─────────────────────────────────────────────────────────

def update_dashboard(event: str, filename: str) -> None:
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


# ── Core run ──────────────────────────────────────────────────────────────────

def run_once() -> None:
    """Single pass: fetch mentions/DMs, flag urgents, generate summary."""
    agent = TwitterAgent()
    seen = load_seen()
    keywords = get_all_urgency_keywords()

    # 1. Fetch mentions
    mentions = fetch_mentions(agent)
    log.info("Fetched %d mentions", len(mentions))

    # 2. Fetch DMs
    dms = fetch_dms()
    log.info("Fetched %d DMs", len(dms))

    # 3. Check urgency and flag
    urgent_count = 0
    for mention in mentions:
        mid = mention.get("id", "")
        if mid in seen:
            continue

        matched = check_urgency(mention.get("text", ""), keywords)
        if matched:
            flag_urgent_mention(mention, matched)
            urgent_count += 1

        seen.add(mid)

    save_seen(seen)

    if urgent_count:
        log.warning("Flagged %d urgent mention(s)", urgent_count)

    # 4. Generate suggested tweet
    suggested_tweet = generate_suggested_tweet()

    # 5. Generate Twitter summary
    summary_path = generate_twitter_summary(mentions, dms, urgent_count, suggested_tweet)
    update_dashboard("twitter_summary_generated", summary_path.name)
    vault_log("twitter_summary_generated", summary_path.name)

    audit.log_action(
        action_type="twitter_watch_cycle",
        actor="twitter_watcher",
        domain="business",
        target=summary_path.name,
        parameters={
            "mentions": len(mentions),
            "dms": len(dms),
            "urgent": urgent_count,
            "dry_run": DRY_RUN,
        },
        result="success",
    )


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Twitter Watcher — Gold Tier")
    parser.add_argument("--watch", action="store_true", help="Run continuously (PM2)")
    args = parser.parse_args()

    log.info("=" * 62)
    log.info("  Twitter Watcher — Gold Tier")
    log.info("  Vault     : %s", VAULT_PATH)
    log.info("  DRY_RUN   : %s", DRY_RUN)
    log.info("  Poll      : every %ds (%dh)", POLL_INTERVAL, POLL_INTERVAL // 3600)
    log.info("  Keywords  : %d urgency keywords loaded", len(get_all_urgency_keywords()))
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
