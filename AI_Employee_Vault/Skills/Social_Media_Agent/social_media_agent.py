#!/usr/bin/env python3
"""
Social Media Agent — Gold Tier Agent Skill
============================================
Facebook and Instagram integration via Meta Graph API.

Features
--------
- post_to_facebook(content, image_path=None)  → publish or DRY_RUN
- post_to_instagram(content, image_path)      → publish or DRY_RUN
- schedule_post(platform, content, schedule_time, image_path=None)
    → Creates draft in /Social_Queue/ + approval request in /Pending_Approval/
- get_engagement_summary(platform, days=7)
    → Reads /Logs/social_log.json for recent activity

DRY_RUN mode (default: True)
-----------------------------
Logs intended action without calling any API.
Set SOCIAL_DRY_RUN=false in .env to enable live posting.

Environment (.env)
------------------
    FB_ACCESS_TOKEN   = your_facebook_page_access_token
    FB_PAGE_ID        = your_page_id
    IG_USER_ID        = your_instagram_user_id
    IG_ACCESS_TOKEN   = your_instagram_token
    SOCIAL_DRY_RUN    = true

Usage:
    from social_media_agent import SocialMediaAgent
    agent = SocialMediaAgent()
    agent.post_to_facebook("Hello world!")
    agent.schedule_post("both", "Launch day!", "2026-03-10T09:00:00Z", "banner.png")
"""

import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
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
        logging.FileHandler(LOG_DIR / "social_media_agent.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("social_media_agent")

# ── Configuration ─────────────────────────────────────────────────────────────
VAULT_PATH = Path(os.getenv(
    "VAULT_PATH",
    str(Path(__file__).resolve().parents[2]),
)).resolve()

SOCIAL_QUEUE    = VAULT_PATH / "Social_Queue"
PENDING_DIR     = VAULT_PATH / "Pending_Approval"
BUSINESS_DIR    = VAULT_PATH / "Business"
LOGS_DIR        = VAULT_PATH / "Logs"
SOCIAL_LOG      = LOGS_DIR / "social_log.json"
DASHBOARD       = VAULT_PATH / "Dashboard.md"

# Meta Graph API
FB_ACCESS_TOKEN  = os.getenv("FB_ACCESS_TOKEN", "")
FB_PAGE_ID       = os.getenv("FB_PAGE_ID", "")
IG_USER_ID       = os.getenv("IG_USER_ID", "")
IG_ACCESS_TOKEN  = os.getenv("IG_ACCESS_TOKEN", "")

DRY_RUN = os.getenv("SOCIAL_DRY_RUN", "true").lower() == "true"

GRAPH_API_BASE = "https://graph.facebook.com/v19.0"

ACTOR = "Social Media Agent (Gold Tier)"


class SocialMediaAgent:
    """
    Gold Tier social media integration for Facebook and Instagram
    via the Meta Graph API.
    """

    def __init__(self, vault_path: str | Path | None = None):
        self.vault = Path(vault_path or VAULT_PATH).resolve()
        self.social_queue = self.vault / "Social_Queue"
        self.pending_dir  = self.vault / "Pending_Approval"
        self.logs_dir     = self.vault / "Logs"
        self.social_log   = self.logs_dir / "social_log.json"
        self.business_dir = self.vault / "Business"
        self.dashboard    = self.vault / "Dashboard.md"

        self.audit = AuditLogger(vault_path=str(self.vault))
        self.error_handler = ErrorHandler(vault_path=str(self.vault))

        # Ensure directories
        for d in [self.social_queue, self.pending_dir, self.logs_dir, self.business_dir]:
            d.mkdir(parents=True, exist_ok=True)

    # ══════════════════════════════════════════════════════════════════════════
    # PUBLIC API
    # ══════════════════════════════════════════════════════════════════════════

    def post_to_facebook(
        self,
        content: str,
        image_path: str | Path | None = None,
        dry_run: bool | None = None,
    ) -> dict:
        """
        Post to Facebook Page via Meta Graph API.

        Parameters
        ----------
        content    : Text content of the post
        image_path : Optional path to an image file to attach
        dry_run    : Override global DRY_RUN (None = use env)

        Returns
        -------
        dict with keys: success, platform, post_id (if live), dry_run, error
        """
        is_dry = dry_run if dry_run is not None else DRY_RUN

        if is_dry:
            preview = content[:120].replace("\n", " ")
            log.info("[DRY_RUN] Would post to Facebook: \"%s...\"", preview)
            result = {
                "success": True,
                "platform": "facebook",
                "dry_run": True,
                "would_post": content,
                "image": str(image_path) if image_path else None,
            }
            self._log_social_event("facebook", "dry_run_post", content, result)
            return result

        # ── Live post ────────────────────────────────────────────────────────
        if not FB_ACCESS_TOKEN or not FB_PAGE_ID:
            return self._missing_creds_error("facebook", "FB_ACCESS_TOKEN / FB_PAGE_ID")

        try:
            if image_path:
                result = self._fb_post_photo(content, Path(image_path))
            else:
                result = self._fb_post_text(content)

            self._log_social_event("facebook", "post_published", content, result)

            self.audit.log_action(
                action_type="social_post",
                actor="social_media_agent",
                domain="business",
                target=f"facebook:{result.get('post_id', 'unknown')}",
                parameters={"content_preview": content[:80]},
                result="success",
            )

            return result

        except Exception as exc:
            self.error_handler.handle(
                "TRANSIENT",
                context=f"Facebook post failed: {exc}",
            )
            error_result = {"success": False, "platform": "facebook", "error": str(exc)}
            self._log_social_event("facebook", "post_failed", content, error_result)
            return error_result

    def post_to_instagram(
        self,
        content: str,
        image_path: str | Path,
        dry_run: bool | None = None,
    ) -> dict:
        """
        Post to Instagram via Meta Graph API (Container + Publish flow).

        Parameters
        ----------
        content    : Caption text
        image_path : Path to image (REQUIRED for Instagram)
        dry_run    : Override global DRY_RUN (None = use env)

        Returns
        -------
        dict with keys: success, platform, post_id (if live), dry_run, error
        """
        is_dry = dry_run if dry_run is not None else DRY_RUN

        if is_dry:
            preview = content[:120].replace("\n", " ")
            log.info("[DRY_RUN] Would post to Instagram: \"%s...\"", preview)
            result = {
                "success": True,
                "platform": "instagram",
                "dry_run": True,
                "would_post": content,
                "image": str(image_path),
            }
            self._log_social_event("instagram", "dry_run_post", content, result)
            return result

        # ── Live post ────────────────────────────────────────────────────────
        if not IG_ACCESS_TOKEN or not IG_USER_ID:
            return self._missing_creds_error("instagram", "IG_ACCESS_TOKEN / IG_USER_ID")

        if not image_path:
            return {
                "success": False,
                "platform": "instagram",
                "error": "Instagram requires an image_path",
            }

        try:
            result = self._ig_post_photo(content, Path(image_path))
            self._log_social_event("instagram", "post_published", content, result)

            self.audit.log_action(
                action_type="social_post",
                actor="social_media_agent",
                domain="business",
                target=f"instagram:{result.get('post_id', 'unknown')}",
                parameters={"content_preview": content[:80]},
                result="success",
            )

            return result

        except Exception as exc:
            self.error_handler.handle(
                "TRANSIENT",
                context=f"Instagram post failed: {exc}",
            )
            error_result = {"success": False, "platform": "instagram", "error": str(exc)}
            self._log_social_event("instagram", "post_failed", content, error_result)
            return error_result

    def schedule_post(
        self,
        platform: str,
        content: str,
        schedule_time: str,
        image_path: str | Path | None = None,
    ) -> dict:
        """
        Schedule a social media post by creating a draft + approval request.

        Creates:
          1. /Social_Queue/DRAFT_<platform>_<YYYYMMDD_HHMMSS>.md
          2. /Pending_Approval/SOCIAL_<platform>_<id>.md

        Parameters
        ----------
        platform      : "facebook", "instagram", or "both"
        content       : Post text / caption
        schedule_time : ISO 8601 timestamp for desired publish time
        image_path    : Optional image path (required for Instagram)

        Returns
        -------
        dict with keys: success, draft_file, approval_file, platform
        """
        now = datetime.now(timezone.utc)
        ts_file = now.strftime("%Y%m%d_%H%M%S")
        ts_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")

        platform = platform.lower().strip()
        if platform not in ("facebook", "instagram", "both"):
            return {"success": False, "error": f"Invalid platform: {platform}"}

        if platform in ("instagram", "both") and not image_path:
            log.warning("Instagram posts require an image — approval will note this")

        # ── 1. Create draft in /Social_Queue ──────────────────────────────────
        draft_name = f"DRAFT_{platform}_{ts_file}.md"
        draft_path = self.social_queue / draft_name

        img_str = str(image_path) if image_path else "null"
        draft_content = (
            f"---\n"
            f"type: social_post\n"
            f"platform: {platform}\n"
            f"status: draft\n"
            f"scheduled_time: {schedule_time}\n"
            f"created: {ts_iso}\n"
            f"content: |\n"
            f"  {content}\n"
            f"image_path: {img_str}\n"
            f"post_id: null\n"
            f"---\n\n"
            f"## Post Content\n\n"
            f"{content}\n"
        )
        if image_path:
            draft_content += f"\n## Image\n\n`{image_path}`\n"

        draft_path.write_text(draft_content, encoding="utf-8")
        log.info("Draft created: %s", draft_name)

        # ── 2. Create approval request in /Pending_Approval ──────────────────
        approval_name = f"SOCIAL_{platform}_{ts_file}.md"
        approval_path = self.pending_dir / approval_name

        from datetime import timedelta
        expires_dt = now + timedelta(hours=48)
        expires_iso = expires_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

        approval_content = (
            f"---\n"
            f"type: approval_request\n"
            f"action: social_post\n"
            f"source_type: social\n"
            f"platform: {platform}\n"
            f"source_file: {draft_name}\n"
            f"scheduled_time: {schedule_time}\n"
            f"created: {ts_iso}\n"
            f"expires: {expires_iso}\n"
            f"reason: Social media post requires human approval before publishing\n"
            f"status: pending\n"
            f"---\n\n"
            f"## Social Media Post — Approval Request\n\n"
            f"**Platform:** {platform}\n"
            f"**Scheduled:** {schedule_time}\n"
            f"**Image:** {'`' + str(image_path) + '`' if image_path else 'None'}\n\n"
            f"### Content Preview\n\n"
            f"> {content}\n\n"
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
        self._log_social_event(platform, "post_scheduled", content, {
            "draft_file": draft_name,
            "approval_file": approval_name,
            "scheduled_time": schedule_time,
        })

        self.audit.log_action(
            action_type="social_schedule",
            actor="social_media_agent",
            domain="business",
            target=draft_name,
            parameters={
                "platform": platform,
                "scheduled_time": schedule_time,
                "content_preview": content[:80],
            },
            approval_status="pending",
            result="success",
        )

        self._update_dashboard(approval_name, "social_post_scheduled")

        return {
            "success": True,
            "platform": platform,
            "draft_file": draft_name,
            "approval_file": approval_name,
            "scheduled_time": schedule_time,
        }

    def get_engagement_summary(self, platform: str = "all", days: int = 7) -> dict:
        """
        Read /Logs/social_log.json and summarise recent activity.

        Parameters
        ----------
        platform : "facebook", "instagram", "all"
        days     : Number of days to look back (default 7)

        Returns
        -------
        dict with keys: period_days, total_posts, by_platform, events
        """
        entries = self._load_social_log()

        cutoff = datetime.now(timezone.utc).timestamp() - (days * 86400)
        filtered = []

        for e in entries:
            ts_str = e.get("timestamp", "")
            try:
                ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00")).timestamp()
            except (ValueError, AttributeError):
                continue

            if ts < cutoff:
                continue

            if platform != "all" and e.get("platform", "") != platform:
                continue

            filtered.append(e)

        # Aggregate
        by_platform: dict[str, int] = {}
        by_event: dict[str, int] = {}
        for e in filtered:
            p = e.get("platform", "unknown")
            ev = e.get("event", "unknown")
            by_platform[p] = by_platform.get(p, 0) + 1
            by_event[ev] = by_event.get(ev, 0) + 1

        return {
            "period_days": days,
            "total_events": len(filtered),
            "by_platform": by_platform,
            "by_event": by_event,
            "recent": filtered[-10:] if filtered else [],
        }

    # ══════════════════════════════════════════════════════════════════════════
    # META GRAPH API — FACEBOOK
    # ══════════════════════════════════════════════════════════════════════════

    def _fb_post_text(self, content: str) -> dict:
        """POST /me/feed with text-only message."""
        url = f"{GRAPH_API_BASE}/{FB_PAGE_ID}/feed"
        data = urllib.parse.urlencode({
            "message": content,
            "access_token": FB_ACCESS_TOKEN,
        }).encode()

        resp = self._api_request(url, data)
        post_id = resp.get("id", "")
        log.info("Facebook text post published: %s", post_id)
        return {"success": True, "platform": "facebook", "post_id": post_id}

    def _fb_post_photo(self, content: str, image_path: Path) -> dict:
        """POST /<page_id>/photos with image + caption."""
        url = f"{GRAPH_API_BASE}/{FB_PAGE_ID}/photos"

        # For simplicity, use URL-based photo posting if image_path is a URL,
        # otherwise read and post as multipart (not supported by urllib easily).
        # We'll post the image URL if it looks like a URL, otherwise note the limitation.
        image_str = str(image_path)
        if image_str.startswith("http"):
            data = urllib.parse.urlencode({
                "url": image_str,
                "caption": content,
                "access_token": FB_ACCESS_TOKEN,
            }).encode()
        else:
            # Local file — post as text with image path noted
            # Full multipart upload would require 'requests' library
            data = urllib.parse.urlencode({
                "message": f"{content}\n\n[Image: {image_str}]",
                "access_token": FB_ACCESS_TOKEN,
            }).encode()
            log.warning(
                "Local image upload requires 'requests' library. "
                "Posted as text with image path reference."
            )
            url = f"{GRAPH_API_BASE}/{FB_PAGE_ID}/feed"

        resp = self._api_request(url, data)
        post_id = resp.get("id", resp.get("post_id", ""))
        log.info("Facebook photo post published: %s", post_id)
        return {"success": True, "platform": "facebook", "post_id": post_id}

    # ══════════════════════════════════════════════════════════════════════════
    # META GRAPH API — INSTAGRAM
    # ══════════════════════════════════════════════════════════════════════════

    def _ig_post_photo(self, caption: str, image_path: Path) -> dict:
        """
        Instagram Container → Publish two-step flow.
        Step 1: POST /<ig_user_id>/media  (create container)
        Step 2: POST /<ig_user_id>/media_publish  (publish container)
        """
        image_str = str(image_path)

        # Instagram Graph API requires a publicly accessible image URL
        if not image_str.startswith("http"):
            return {
                "success": False,
                "platform": "instagram",
                "error": (
                    "Instagram Graph API requires a public image URL. "
                    f"Local path provided: {image_str}. "
                    "Upload the image to a CDN or public host first."
                ),
            }

        # Step 1: Create media container
        container_url = f"{GRAPH_API_BASE}/{IG_USER_ID}/media"
        container_data = urllib.parse.urlencode({
            "image_url": image_str,
            "caption": caption,
            "access_token": IG_ACCESS_TOKEN,
        }).encode()

        container_resp = self._api_request(container_url, container_data)
        container_id = container_resp.get("id", "")

        if not container_id:
            return {
                "success": False,
                "platform": "instagram",
                "error": f"Container creation failed: {container_resp}",
            }

        log.info("Instagram container created: %s", container_id)

        # Step 2: Publish the container
        publish_url = f"{GRAPH_API_BASE}/{IG_USER_ID}/media_publish"
        publish_data = urllib.parse.urlencode({
            "creation_id": container_id,
            "access_token": IG_ACCESS_TOKEN,
        }).encode()

        publish_resp = self._api_request(publish_url, publish_data)
        post_id = publish_resp.get("id", "")

        log.info("Instagram post published: %s", post_id)
        return {"success": True, "platform": "instagram", "post_id": post_id}

    # ══════════════════════════════════════════════════════════════════════════
    # HELPERS
    # ══════════════════════════════════════════════════════════════════════════

    def _api_request(self, url: str, data: bytes) -> dict:
        """Make a POST request to the Meta Graph API with retry."""
        def _do_request():
            req = urllib.request.Request(url, data=data, method="POST")
            req.add_header("Content-Type", "application/x-www-form-urlencoded")
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())

        return self.error_handler.with_retry(
            _do_request,
            max_attempts=3,
            error_context=f"Graph API POST {url.split('/')[-1]}",
        )

    def _missing_creds_error(self, platform: str, keys: str) -> dict:
        msg = f"{keys} not set in .env — cannot post to {platform}"
        log.error(msg)
        self.error_handler.handle(
            "AUTH_ERROR",
            context=msg,
            process_name="social-monitor",
        )
        return {"success": False, "platform": platform, "error": msg}

    def _load_social_log(self) -> list[dict]:
        """Load /Logs/social_log.json entries array."""
        if not self.social_log.exists():
            return []
        try:
            data = json.loads(self.social_log.read_text(encoding="utf-8"))
            return data.get("entries", []) if isinstance(data, dict) else data
        except (json.JSONDecodeError, OSError):
            return []

    def _save_social_log(self, entries: list[dict]) -> None:
        """Write entries to /Logs/social_log.json."""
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
        """Append an event to /Logs/social_log.json."""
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
        """Insert a Recent Activity row in Dashboard.md."""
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

        # Bump Social Queue count
        text = re.sub(
            r"(\| Social Queue \| )(\d+)( \|)",
            lambda m: f"{m.group(1)}{int(m.group(2)) + 1}{m.group(3)}",
            text,
        )

        text = re.sub(r"\*\*Last Updated:\*\* .+", f"**Last Updated:** {now}", text)
        self.dashboard.write_text(text, encoding="utf-8")


# ── CLI interface ─────────────────────────────────────────────────────────────

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Social Media Agent — Gold Tier")
    sub = parser.add_subparsers(dest="command")

    # post
    post_p = sub.add_parser("post", help="Post to a platform")
    post_p.add_argument("platform", choices=["facebook", "instagram"])
    post_p.add_argument("content", help="Post text / caption")
    post_p.add_argument("--image", help="Image path or URL")
    post_p.add_argument("--live", action="store_true", help="Disable DRY_RUN")

    # schedule
    sched_p = sub.add_parser("schedule", help="Schedule a post for approval")
    sched_p.add_argument("platform", choices=["facebook", "instagram", "both"])
    sched_p.add_argument("content", help="Post text")
    sched_p.add_argument("schedule_time", help="ISO 8601 publish time")
    sched_p.add_argument("--image", help="Image path or URL")

    # summary
    summ_p = sub.add_parser("summary", help="Engagement summary")
    summ_p.add_argument("--platform", default="all", choices=["facebook", "instagram", "all"])
    summ_p.add_argument("--days", type=int, default=7)

    args = parser.parse_args()
    agent = SocialMediaAgent()

    if args.command == "post":
        dry = not args.live
        if args.platform == "facebook":
            result = agent.post_to_facebook(args.content, args.image, dry_run=dry)
        else:
            if not args.image:
                print("ERROR: Instagram requires --image")
                return
            result = agent.post_to_instagram(args.content, args.image, dry_run=dry)
        print(json.dumps(result, indent=2))

    elif args.command == "schedule":
        result = agent.schedule_post(args.platform, args.content, args.schedule_time, args.image)
        print(json.dumps(result, indent=2))

    elif args.command == "summary":
        result = agent.get_engagement_summary(args.platform, args.days)
        print(json.dumps(result, indent=2))

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
