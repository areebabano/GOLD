#!/usr/bin/env python3
"""
Twitter/X Agent — Gold Tier Agent Skill
=========================================
Post tweets, threads, and schedule content via the Twitter API v2.

Features
--------
- post_tweet(content)           → auto-truncates to 280 chars, DRY_RUN default
- post_thread(tweets_list)      → posts chain, each reply to previous
- schedule_tweet(content, time) → draft in /Social_Queue + approval request

DRY_RUN mode (default: True)
-----------------------------
Logs intended action without calling the API.
Set TWITTER_DRY_RUN=false in .env for live posting.

Environment (.env)
------------------
    TWITTER_API_KEY        = consumer key
    TWITTER_API_SECRET     = consumer secret
    TWITTER_ACCESS_TOKEN   = user access token
    TWITTER_ACCESS_SECRET  = user access secret
    TWITTER_BEARER_TOKEN   = app-only bearer token (for reads)
    TWITTER_DRY_RUN        = true

Usage:
    from twitter_agent import TwitterAgent
    agent = TwitterAgent()
    agent.post_tweet("Hello from AI Employee!")
    agent.schedule_tweet("Launch day!", "2026-03-10T09:00:00Z")
"""

import hashlib
import hmac
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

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

# ── Error Handler ────────────────────────────────────────────────────────────
_sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Skills" / "Error_Recovery"))
from error_handler import ErrorHandler

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [%(levelname)-8s]  %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "twitter_agent.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("twitter_agent")

# ── Configuration ─────────────────────────────────────────────────────────────
VAULT_PATH = Path(os.getenv(
    "VAULT_PATH",
    str(Path(__file__).resolve().parents[2]),
)).resolve()

SOCIAL_QUEUE   = VAULT_PATH / "Social_Queue"
PENDING_DIR    = VAULT_PATH / "Pending_Approval"
LOGS_DIR       = VAULT_PATH / "Logs"
SOCIAL_LOG     = LOGS_DIR / "social_log.json"
DASHBOARD      = VAULT_PATH / "Dashboard.md"

# Twitter API v2 credentials
TWITTER_API_KEY       = os.getenv("TWITTER_API_KEY", "")
TWITTER_API_SECRET    = os.getenv("TWITTER_API_SECRET", "")
TWITTER_ACCESS_TOKEN  = os.getenv("TWITTER_ACCESS_TOKEN", "")
TWITTER_ACCESS_SECRET = os.getenv("TWITTER_ACCESS_SECRET", "")
TWITTER_BEARER_TOKEN  = os.getenv("TWITTER_BEARER_TOKEN", "")

DRY_RUN = os.getenv("TWITTER_DRY_RUN", "true").lower() == "true"

TWITTER_API_BASE = "https://api.twitter.com/2"
TWEET_MAX_LEN    = 280
ACTOR            = "Twitter Agent (Gold Tier)"


# ══════════════════════════════════════════════════════════════════════════════
# OAuth 1.0a Signature (for tweet posting — no external library needed)
# ══════════════════════════════════════════════════════════════════════════════

def _percent_encode(s: str) -> str:
    return urllib.parse.quote(str(s), safe="")


def _generate_oauth_signature(
    method: str,
    url: str,
    params: dict,
    consumer_secret: str,
    token_secret: str,
) -> str:
    """Generate OAuth 1.0a HMAC-SHA1 signature."""
    sorted_params = "&".join(
        f"{_percent_encode(k)}={_percent_encode(v)}"
        for k, v in sorted(params.items())
    )
    base_string = f"{method.upper()}&{_percent_encode(url)}&{_percent_encode(sorted_params)}"
    signing_key = f"{_percent_encode(consumer_secret)}&{_percent_encode(token_secret)}"

    signature = hmac.new(
        signing_key.encode(), base_string.encode(), hashlib.sha1
    ).digest()
    return b64encode(signature).decode()


def _build_oauth_header(
    method: str,
    url: str,
    body_params: dict | None = None,
) -> str:
    """Build the Authorization header for OAuth 1.0a."""
    oauth_params = {
        "oauth_consumer_key": TWITTER_API_KEY,
        "oauth_nonce": uuid4().hex,
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_token": TWITTER_ACCESS_TOKEN,
        "oauth_version": "1.0",
    }

    # Combine oauth params + body params for signature base
    all_params = {**oauth_params}
    if body_params:
        all_params.update(body_params)

    signature = _generate_oauth_signature(
        method, url, all_params, TWITTER_API_SECRET, TWITTER_ACCESS_SECRET
    )
    oauth_params["oauth_signature"] = signature

    header_parts = ", ".join(
        f'{_percent_encode(k)}="{_percent_encode(v)}"'
        for k, v in sorted(oauth_params.items())
    )
    return f"OAuth {header_parts}"


# ══════════════════════════════════════════════════════════════════════════════
# TwitterAgent class
# ══════════════════════════════════════════════════════════════════════════════

class TwitterAgent:
    """Gold Tier Twitter/X integration via API v2."""

    def __init__(self, vault_path: str | Path | None = None):
        self.vault = Path(vault_path or VAULT_PATH).resolve()
        self.social_queue = self.vault / "Social_Queue"
        self.pending_dir  = self.vault / "Pending_Approval"
        self.logs_dir     = self.vault / "Logs"
        self.social_log   = self.logs_dir / "social_log.json"
        self.dashboard    = self.vault / "Dashboard.md"

        self.audit = AuditLogger(vault_path=str(self.vault))
        self.error_handler = ErrorHandler(vault_path=str(self.vault))

        for d in [self.social_queue, self.pending_dir, self.logs_dir]:
            d.mkdir(parents=True, exist_ok=True)

    # ── Public API ────────────────────────────────────────────────────────────

    def post_tweet(
        self,
        content: str,
        dry_run: bool | None = None,
        reply_to_id: str | None = None,
    ) -> dict:
        """
        Post a single tweet. Auto-truncates to 280 chars with "..." if needed.

        Parameters
        ----------
        content     : Tweet text
        dry_run     : Override global DRY_RUN (None = use env)
        reply_to_id : If set, this tweet is a reply to the given tweet ID

        Returns
        -------
        dict: {success, platform, tweet_id, dry_run, content, error}
        """
        is_dry = dry_run if dry_run is not None else DRY_RUN

        # Auto-truncate
        truncated = self._truncate(content)

        if is_dry:
            preview = truncated[:120].replace("\n", " ")
            log.info('[DRY_RUN] Would tweet: "%s"', preview)
            result = {
                "success": True,
                "platform": "twitter",
                "dry_run": True,
                "content": truncated,
                "original_length": len(content),
                "truncated": len(content) > TWEET_MAX_LEN,
            }
            self._log_social_event("twitter", "dry_run_tweet", truncated, result)
            return result

        # ── Live post ────────────────────────────────────────────────────────
        if not self._has_credentials():
            return self._missing_creds_error()

        try:
            tweet_result = self._api_create_tweet(truncated, reply_to_id)
            tweet_id = tweet_result.get("data", {}).get("id", "")

            log.info("Tweet posted: %s", tweet_id)
            result = {
                "success": True,
                "platform": "twitter",
                "tweet_id": tweet_id,
                "content": truncated,
                "dry_run": False,
            }
            self._log_social_event("twitter", "tweet_published", truncated, result)
            self.audit.log_action(
                action_type="tweet_post",
                actor="twitter_agent",
                domain="business",
                target=f"twitter:{tweet_id}",
                parameters={"content_preview": truncated[:80]},
                result="success",
            )
            return result

        except Exception as exc:
            self.error_handler.handle(
                "TRANSIENT",
                context=f"Tweet post failed: {exc}",
            )
            error_result = {"success": False, "platform": "twitter", "error": str(exc)}
            self._log_social_event("twitter", "tweet_failed", truncated, error_result)
            return error_result

    def post_thread(
        self,
        tweets: list[str],
        dry_run: bool | None = None,
    ) -> dict:
        """
        Post a tweet thread. Each tweet is posted as a reply to the previous.

        Parameters
        ----------
        tweets  : List of tweet texts (each auto-truncated to 280 chars)
        dry_run : Override global DRY_RUN

        Returns
        -------
        dict: {success, platform, thread_ids, count, dry_run, errors}
        """
        is_dry = dry_run if dry_run is not None else DRY_RUN

        if not tweets:
            return {"success": False, "platform": "twitter", "error": "Empty thread"}

        if is_dry:
            log.info("[DRY_RUN] Would post thread of %d tweets", len(tweets))
            for i, t in enumerate(tweets):
                preview = self._truncate(t)[:80].replace("\n", " ")
                log.info("  [%d/%d] %s", i + 1, len(tweets), preview)

            result = {
                "success": True,
                "platform": "twitter",
                "dry_run": True,
                "count": len(tweets),
                "tweets": [self._truncate(t) for t in tweets],
            }
            self._log_social_event("twitter", "dry_run_thread", f"Thread of {len(tweets)} tweets", result)
            return result

        # ── Live thread ──────────────────────────────────────────────────────
        if not self._has_credentials():
            return self._missing_creds_error()

        thread_ids = []
        errors = []
        prev_id: str | None = None

        for i, tweet_text in enumerate(tweets):
            result = self.post_tweet(tweet_text, dry_run=False, reply_to_id=prev_id)

            if result.get("success"):
                tid = result.get("tweet_id", "")
                thread_ids.append(tid)
                prev_id = tid
                log.info("  Thread [%d/%d] posted: %s", i + 1, len(tweets), tid)
            else:
                errors.append({"index": i, "error": result.get("error", "unknown")})
                log.error("  Thread [%d/%d] FAILED: %s", i + 1, len(tweets), result.get("error"))
                break  # Stop thread on first failure

        all_ok = len(thread_ids) == len(tweets)
        self.audit.log_action(
            action_type="tweet_thread",
            actor="twitter_agent",
            domain="business",
            target=f"thread:{thread_ids[0] if thread_ids else 'failed'}",
            parameters={"total_tweets": len(tweets), "posted": len(thread_ids)},
            result="success" if all_ok else "partial",
        )

        return {
            "success": all_ok,
            "platform": "twitter",
            "thread_ids": thread_ids,
            "count": len(thread_ids),
            "total": len(tweets),
            "errors": errors,
            "dry_run": False,
        }

    def schedule_tweet(
        self,
        content: str,
        schedule_time: str,
        image_path: str | Path | None = None,
    ) -> dict:
        """
        Schedule a tweet by creating a draft + approval request.

        Creates:
          1. /Social_Queue/DRAFT_TWITTER_<YYYYMMDD_HHMMSS>.md
          2. /Pending_Approval/TWITTER_<YYYYMMDD_HHMMSS>.md

        Parameters
        ----------
        content       : Tweet text (will be truncated on post)
        schedule_time : ISO 8601 timestamp
        image_path    : Optional media attachment path

        Returns
        -------
        dict: {success, draft_file, approval_file, platform}
        """
        now = datetime.now(timezone.utc)
        ts_file = now.strftime("%Y%m%d_%H%M%S")
        ts_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")

        truncated = self._truncate(content)

        # ── 1. Draft in /Social_Queue ─────────────────────────────────────────
        draft_name = f"DRAFT_TWITTER_{ts_file}.md"
        draft_path = self.social_queue / draft_name

        img_str = str(image_path) if image_path else "null"
        draft_content = (
            f"---\n"
            f"type: social_post\n"
            f"platform: twitter\n"
            f"status: draft\n"
            f"scheduled_time: {schedule_time}\n"
            f"created: {ts_iso}\n"
            f"content: |\n"
            f"  {truncated}\n"
            f"image_path: {img_str}\n"
            f"post_id: null\n"
            f"char_count: {len(truncated)}\n"
            f"---\n\n"
            f"## Tweet Content\n\n"
            f"> {truncated}\n\n"
            f"**Characters:** {len(truncated)}/{TWEET_MAX_LEN}\n"
        )
        if image_path:
            draft_content += f"\n## Media\n\n`{image_path}`\n"

        draft_path.write_text(draft_content, encoding="utf-8")
        log.info("Draft created: %s", draft_name)

        # ── 2. Approval request in /Pending_Approval ─────────────────────────
        approval_name = f"TWITTER_{ts_file}.md"
        approval_path = self.pending_dir / approval_name

        expires_dt = now + timedelta(hours=48)
        expires_iso = expires_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

        approval_content = (
            f"---\n"
            f"type: approval_request\n"
            f"action: social_post\n"
            f"source_type: social\n"
            f"platform: twitter\n"
            f"source_file: {draft_name}\n"
            f"scheduled_time: {schedule_time}\n"
            f"created: {ts_iso}\n"
            f"expires: {expires_iso}\n"
            f"reason: Twitter post requires human approval before publishing\n"
            f"status: pending\n"
            f"---\n\n"
            f"## Twitter Post — Approval Request\n\n"
            f"**Platform:** Twitter/X\n"
            f"**Scheduled:** {schedule_time}\n"
            f"**Characters:** {len(truncated)}/{TWEET_MAX_LEN}\n\n"
            f"### Content Preview\n\n"
            f"> {truncated}\n\n"
            f"## To Approve\n\n"
            f"Move this file to /Approved folder.\n\n"
            f"## To Reject\n\n"
            f"Move this file to /Rejected folder.\n\n"
            f"---\n\n"
            f"*Auto-generated by {ACTOR} — {ts_iso}*\n"
        )
        approval_path.write_text(approval_content, encoding="utf-8")
        log.info("Approval request created: %s", approval_name)

        # ── Side-effects ──────────────────────────────────────────────────────
        self._log_social_event("twitter", "tweet_scheduled", truncated, {
            "draft_file": draft_name,
            "approval_file": approval_name,
            "scheduled_time": schedule_time,
        })

        self.audit.log_action(
            action_type="tweet_schedule",
            actor="twitter_agent",
            domain="business",
            target=draft_name,
            parameters={
                "scheduled_time": schedule_time,
                "content_preview": truncated[:80],
                "char_count": len(truncated),
            },
            approval_status="pending",
            result="success",
        )

        self._update_dashboard(approval_name, "tweet_scheduled")

        return {
            "success": True,
            "platform": "twitter",
            "draft_file": draft_name,
            "approval_file": approval_name,
            "scheduled_time": schedule_time,
            "char_count": len(truncated),
        }

    # ── Twitter API v2 calls ──────────────────────────────────────────────────

    def _api_create_tweet(
        self,
        text: str,
        reply_to_id: str | None = None,
    ) -> dict:
        """POST /2/tweets with OAuth 1.0a user context."""
        url = f"{TWITTER_API_BASE}/tweets"

        payload: dict = {"text": text}
        if reply_to_id:
            payload["reply"] = {"in_reply_to_tweet_id": reply_to_id}

        body = json.dumps(payload).encode()

        def _do_request():
            auth_header = _build_oauth_header("POST", url)
            req = urllib.request.Request(url, data=body, method="POST")
            req.add_header("Authorization", auth_header)
            req.add_header("Content-Type", "application/json")
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())

        return self.error_handler.with_retry(
            _do_request,
            max_attempts=3,
            error_context="Twitter API POST /2/tweets",
        )

    def _api_get_mentions(self, user_id: str, max_results: int = 20) -> dict:
        """GET /2/users/:id/mentions with Bearer token."""
        url = (
            f"{TWITTER_API_BASE}/users/{user_id}/mentions"
            f"?max_results={max_results}"
            f"&tweet.fields=created_at,author_id,text"
        )
        return self._api_get(url)

    def _api_get(self, url: str) -> dict:
        """Authenticated GET with Bearer token."""
        def _do_request():
            req = urllib.request.Request(url, method="GET")
            req.add_header("Authorization", f"Bearer {TWITTER_BEARER_TOKEN}")
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())

        return self.error_handler.with_retry(
            _do_request,
            max_attempts=3,
            error_context=f"Twitter API GET {url.split('?')[0].split('/')[-1]}",
        )

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _truncate(text: str) -> str:
        """Truncate to 280 chars, appending '...' if cut."""
        text = text.strip()
        if len(text) <= TWEET_MAX_LEN:
            return text
        return text[: TWEET_MAX_LEN - 3].rstrip() + "..."

    @staticmethod
    def _has_credentials() -> bool:
        return bool(TWITTER_API_KEY and TWITTER_API_SECRET
                     and TWITTER_ACCESS_TOKEN and TWITTER_ACCESS_SECRET)

    def _missing_creds_error(self) -> dict:
        msg = "Twitter API credentials not set in .env"
        log.error(msg)
        self.error_handler.handle(
            "AUTH_ERROR",
            context=msg,
            process_name="twitter-watcher",
        )
        return {"success": False, "platform": "twitter", "error": msg}

    def _load_social_log(self) -> list[dict]:
        if not self.social_log.exists():
            return []
        try:
            data = json.loads(self.social_log.read_text(encoding="utf-8"))
            return data.get("entries", []) if isinstance(data, dict) else data
        except (json.JSONDecodeError, OSError):
            return []

    def _save_social_log(self, entries: list[dict]) -> None:
        self.logs_dir.mkdir(exist_ok=True)
        data = {
            "log_type": "social_media",
            "last_updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "entries": entries,
        }
        self.social_log.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _log_social_event(
        self, platform: str, event: str, content: str, result: dict
    ) -> None:
        entries = self._load_social_log()
        entries.append({
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "platform": platform,
            "event": event,
            "content_preview": content[:100],
            "result": result,
        })
        self._save_social_log(entries)

    def _update_dashboard(self, filename: str, event: str) -> None:
        if not self.dashboard.exists():
            return

        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        text = self.dashboard.read_text(encoding="utf-8")

        row = f"\n| {now} | {event} | {filename} | {ACTOR} |\n"
        sentinel = "---\n\n## Flags & Alerts"
        if sentinel in text:
            text = text.replace(sentinel, row + sentinel)
        else:
            text += row

        text = re.sub(
            r"(\| Social Queue \| )(\d+)( \|)",
            lambda m: f"{m.group(1)}{int(m.group(2)) + 1}{m.group(3)}",
            text,
        )
        text = re.sub(r"\*\*Last Updated:\*\* .+", f"**Last Updated:** {now}", text)
        self.dashboard.write_text(text, encoding="utf-8")


# ── CLI ───────────────────────────────────────────────────────────────────────

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Twitter/X Agent — Gold Tier")
    sub = parser.add_subparsers(dest="command")

    tweet_p = sub.add_parser("tweet", help="Post a tweet")
    tweet_p.add_argument("content", help="Tweet text")
    tweet_p.add_argument("--live", action="store_true", help="Disable DRY_RUN")

    thread_p = sub.add_parser("thread", help="Post a thread (texts separated by |||)")
    thread_p.add_argument("texts", help="Tweets separated by |||")
    thread_p.add_argument("--live", action="store_true", help="Disable DRY_RUN")

    sched_p = sub.add_parser("schedule", help="Schedule a tweet for approval")
    sched_p.add_argument("content", help="Tweet text")
    sched_p.add_argument("schedule_time", help="ISO 8601 time")

    args = parser.parse_args()
    agent = TwitterAgent()

    if args.command == "tweet":
        result = agent.post_tweet(args.content, dry_run=not args.live)
        print(json.dumps(result, indent=2))

    elif args.command == "thread":
        tweets = [t.strip() for t in args.texts.split("|||") if t.strip()]
        result = agent.post_thread(tweets, dry_run=not args.live)
        print(json.dumps(result, indent=2))

    elif args.command == "schedule":
        result = agent.schedule_tweet(args.content, args.schedule_time)
        print(json.dumps(result, indent=2))

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
