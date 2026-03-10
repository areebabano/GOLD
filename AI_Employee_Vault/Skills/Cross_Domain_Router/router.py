#!/usr/bin/env python3
"""
Cross-Domain Router — Gold Tier Agent Skill
============================================
Watches /Needs_Action/ for new .md files and routes them into
domain-specific sub-folders based on keyword matching.

Routing rules
-------------
- BUSINESS keywords  → /Needs_Action/Business/
- PERSONAL keywords  → /Needs_Action/Personal/
- No match           → stays in /Needs_Action/ (unclassified)

Every routing decision is logged to /Logs/routing_log.json.
"""

import json
import logging
import os
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

# ── Environment ─────────────────────────────────────────────────────────────
_VAULT_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"
_SKILL_LOCAL_ENV = Path(__file__).resolve().parent / ".env"
load_dotenv(_VAULT_ROOT_ENV)
load_dotenv(_SKILL_LOCAL_ENV, override=True)

# ── Logging ─────────────────────────────────────────────────────────────────
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [%(levelname)-8s]  %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "router.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("cross_domain_router")

# ── Configuration ───────────────────────────────────────────────────────────

VAULT_PATH = Path(os.getenv("VAULT_PATH", str(Path(__file__).parent.parent.parent)))
NEEDS_ACTION = VAULT_PATH / "Needs_Action"
BUSINESS_DIR = NEEDS_ACTION / "Business"
PERSONAL_DIR = NEEDS_ACTION / "Personal"
ROUTING_LOG = VAULT_PATH / "Logs" / "routing_log.json"
POLL_INTERVAL = int(os.getenv("ROUTER_POLL_INTERVAL", "10"))

# ── Keyword lists ───────────────────────────────────────────────────────────

BUSINESS_KEYWORDS = [
    kw.strip().lower()
    for kw in os.getenv(
        "BUSINESS_KEYWORDS",
        "invoice,payment,client,project,revenue,business,"
        "contract,proposal,quote,budget,accounting,salary,"
        "vendor,supplier,tax,profit,expense,billing,deal,"
        "partnership,meeting,deadline,milestone,deliverable"
    ).split(",")
    if kw.strip()
]

PERSONAL_KEYWORDS = [
    kw.strip().lower()
    for kw in os.getenv(
        "PERSONAL_KEYWORDS",
        "personal,family,health,home,grocery,"
        "doctor,appointment,school,kids,vacation,"
        "birthday,gym,recipe,shopping,errand"
    ).split(",")
    if kw.strip()
]

# ── Seen registry ───────────────────────────────────────────────────────────

SEEN_REGISTRY = Path(__file__).parent / ".router_seen.json"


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


# ── Helpers ─────────────────────────────────────────────────────────────────

def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def classify(text: str) -> str:
    """
    Classify text into 'business', 'personal', or 'unclassified'.

    Counts keyword hits for each domain; the domain with more hits wins.
    On tie or zero hits, returns 'unclassified'.
    """
    lower = text.lower()

    biz_hits = sum(1 for kw in BUSINESS_KEYWORDS if kw in lower)
    per_hits = sum(1 for kw in PERSONAL_KEYWORDS if kw in lower)

    if biz_hits > per_hits and biz_hits > 0:
        return "business"
    elif per_hits > biz_hits and per_hits > 0:
        return "personal"
    else:
        return "unclassified"


def log_routing(filename: str, domain: str, keywords_found: list) -> None:
    """Append a routing decision to routing_log.json."""
    entry = {
        "timestamp": utc_now(),
        "filename": filename,
        "domain": domain,
        "keywords_matched": keywords_found,
    }

    data = []
    if ROUTING_LOG.exists():
        try:
            data = json.loads(ROUTING_LOG.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            data = []

    data.append(entry)
    ROUTING_LOG.write_text(json.dumps(data, indent=2), encoding="utf-8")


def find_matched_keywords(text: str) -> dict:
    """Return dict with business and personal keyword matches."""
    lower = text.lower()
    return {
        "business": [kw for kw in BUSINESS_KEYWORDS if kw in lower],
        "personal": [kw for kw in PERSONAL_KEYWORDS if kw in lower],
    }


# ── Core routing ────────────────────────────────────────────────────────────

def route_file(filepath: Path, seen: set) -> str | None:
    """
    Read a file, classify it, and move to the appropriate sub-folder.

    Returns the domain string ('business', 'personal', 'unclassified')
    or None if skipped.
    """
    key = filepath.name

    if key in seen:
        return None

    if not filepath.exists():
        return None

    try:
        content = filepath.read_text(encoding="utf-8")
    except Exception as exc:
        log.warning("Could not read %s: %s", filepath.name, exc)
        return None

    domain = classify(content)
    matches = find_matched_keywords(content)
    all_matched = matches["business"] + matches["personal"]

    if domain == "business":
        dest = BUSINESS_DIR / filepath.name
        shutil.move(str(filepath), str(dest))
        log.info("ROUTED  %s  →  Business/  (keywords: %s)", filepath.name, matches["business"])
    elif domain == "personal":
        dest = PERSONAL_DIR / filepath.name
        shutil.move(str(filepath), str(dest))
        log.info("ROUTED  %s  →  Personal/  (keywords: %s)", filepath.name, matches["personal"])
    else:
        log.info("UNCLASSIFIED  %s  — stays in /Needs_Action/", filepath.name)

    log_routing(filepath.name, domain, all_matched)

    seen.add(key)
    save_seen(seen)
    return domain


def scan(seen: set) -> dict:
    """
    Scan /Needs_Action/ root for .md files and route each one.

    Returns counts: {"business": N, "personal": N, "unclassified": N}
    """
    counts = {"business": 0, "personal": 0, "unclassified": 0}

    BUSINESS_DIR.mkdir(parents=True, exist_ok=True)
    PERSONAL_DIR.mkdir(parents=True, exist_ok=True)

    # Only scan root-level .md files (not inside sub-folders)
    for filepath in sorted(NEEDS_ACTION.glob("*.md")):
        if filepath.name == ".gitkeep":
            continue

        domain = route_file(filepath, seen)
        if domain:
            counts[domain] += 1

    return counts


# ── Entry point ─────────────────────────────────────────────────────────────

def run() -> None:
    log.info("=" * 62)
    log.info("  Cross-Domain Router  —  Gold Tier Agent Skill")
    log.info("  Vault          : %s", VAULT_PATH)
    log.info("  Needs_Action   : %s", NEEDS_ACTION)
    log.info("  Business dir   : %s", BUSINESS_DIR)
    log.info("  Personal dir   : %s", PERSONAL_DIR)
    log.info("  Poll interval  : %ds", POLL_INTERVAL)
    log.info("  Biz keywords   : %d", len(BUSINESS_KEYWORDS))
    log.info("  Personal kw    : %d", len(PERSONAL_KEYWORDS))
    log.info("=" * 62)

    seen = load_seen()
    log.info("Loaded %d already-routed file(s) from registry.", len(seen))

    try:
        while True:
            try:
                counts = scan(seen)
                total = sum(counts.values())
                if total > 0:
                    log.info(
                        "Scan complete — routed %d file(s): "
                        "business=%d, personal=%d, unclassified=%d",
                        total, counts["business"], counts["personal"],
                        counts["unclassified"],
                    )
                else:
                    log.debug("Scan complete — no new files to route.")
            except Exception as exc:
                log.warning("Scan error (will retry): %s", exc)

            time.sleep(POLL_INTERVAL)

    except KeyboardInterrupt:
        log.info("Stopped by user.")


if __name__ == "__main__":
    run()
