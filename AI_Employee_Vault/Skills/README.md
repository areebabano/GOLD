# AI Employee — Gold Tier Skills

Autonomous skills forming a complete Watcher → Brain → Approval Gate → Approval Watcher → Executor pipeline with social media, accounting, and self-healing workflows.

---

## Vault Flow

```
External Sources                  Vault Folders
─────────────────                 ──────────────────────────────────────────────
Gmail           ──┐
Local Drop Folder──┼──►  /Needs_Action
File Inbox      ──┘         │
                             │  Plan_Generator reads each .md
                             ▼
                         /Plans/PLAN_*.md   (status: pending_approval)
                             │
                             │  Approval_Gate scans for HIGH + email + pending
                             ▼
                   /Pending_Approval/APPROVAL_*.md
                             │
                             │  Human operator reviews (approve / reject)
                             ▼
                    /Approved/ or /Rejected/
                             │
                             │  Approval_Watcher detects + logs + archives
                             ▼
                          /Done            ←── file archived here
                             │
                   Daily_Briefing + CEO_Briefing read logs + tasks
                             ▼
                     DAILY_BRIEFING.md  +  /Briefings/  +  Dashboard.md
```

---

## Skills

### Watcher Layer (Silver L08)
| Skill | Trigger | Output |
|-------|---------|--------|
| [Gmail_Watcher](Gmail_Watcher/README.md) | Unread + Important Gmail emails | `EMAIL_*.md` in `/Needs_Action` |
| [File_System_Watcher](File_System_Watcher/README.md) | Files dropped in `/Inbox` | `FILE_*.md` in `/Needs_Action` |

### Brain Layer (Bronze)
| Skill | Input | Output |
|-------|-------|--------|
| [Plan_Generator](Plan_Generator/README.md) | `/Needs_Action/*.md` | `PLAN_*.md` in `/Plans` |
| [Daily_Briefing](Daily_Briefing/README.md) | `/Plans`, `/Needs_Action`, `/Done` | `DAILY_BRIEFING.md` + `Dashboard.md` |

### Approval Layer (Silver L09)
| Skill | Input | Output |
|-------|-------|--------|
| [Approval_Gate](Approval_Gate/README.md) | `/Plans/*.md` — HIGH + email + pending_approval | `APPROVAL_*.md` in `/Pending_Approval` |
| [Approval_Watcher](Approval_Watcher/README.md) | `/Approved/*.md` and `/Rejected/*.md` | Logs + archives to `/Done/` |

### Gold Layer
| Skill | Input | Output |
|-------|-------|--------|
| [Social_Media_Agent](Social_Media_Agent/) | CLI / scheduled posts | Facebook + Instagram via Meta Graph API |
| [Social_Monitor](Social_Media_Agent/social_monitor.py) | PM2 cron (6h) | Processes approved posts, `/Business/Social_Summary_*.md` |
| [Twitter_Agent](Twitter_Agent/) | CLI / scheduled tweets | Twitter/X via API v2 (OAuth 1.0a) |
| [Twitter_Watcher](Twitter_Agent/twitter_watcher.py) | PM2 cron (2h) | Mentions → `/Needs_Action/`, `/Business/Twitter_Summary_*.md` |
| [Odoo_MCP](../MCP_Servers/odoo_mcp/) | MCP server (Node.js) | 6 Odoo tools via JSON-RPC 2.0 |
| [Accounting_Watcher](Odoo_Accounting/accounting_watcher.py) | Nightly 11 PM | `/Accounting/Current_Month.md`, overdue flags |
| [Cross_Domain_Router](../scripts/) | PM2 | Routes tasks to Personal/Business domains |
| [Watchdog_Gold](../scripts/watchdog_gold.py) | PM2 | Error recovery + self-healing |

---

## Quick Start (Silver Tier)

```bash
# ── Step 1: Install dependencies ─────────────────────────────────────────────
pip install -r Skills/File_System_Watcher/requirements.txt
pip install -r Skills/Gmail_Watcher/requirements.txt
pip install -r Skills/Approval_Gate/requirements.txt
pip install -r Skills/Approval_Watcher/requirements.txt
pip install -r Skills/Plan_Generator/requirements.txt
pip install -r Skills/Daily_Briefing/requirements.txt

# ── Step 2: Configure ────────────────────────────────────────────────────────
cp Skills/Gmail_Watcher/.env.example        Skills/Gmail_Watcher/.env
cp Skills/File_System_Watcher/.env.example  Skills/File_System_Watcher/.env
cp Skills/Approval_Watcher/.env.example     Skills/Approval_Watcher/.env
# Edit each .env — set VAULT_PATH and credentials

# ── Step 3: Start with PM2 ──────────────────────────────────────────────────
npm install -g pm2
pm2 start ecosystem.config.js
pm2 save && pm2 startup

# ── Step 4: Manual runs ─────────────────────────────────────────────────────
python Skills/Plan_Generator/plan_generator.py       # generate plans
python Skills/Daily_Briefing/daily_briefing.py       # daily briefing

# ── Step 5: Human approval ──────────────────────────────────────────────────
# Review /Pending_Approval → move to /Approved or /Rejected
# Approval Watcher auto-detects and archives to /Done
```

---

## Ralph Wiggum Stop Hook Pattern

The **Ralph Wiggum** pattern keeps Claude Code running autonomously until a multi-step task is complete. It uses a state file to track progress and a completion file to signal success.

### How It Works

```
start_ralph_task.py                check_tasks.sh (stop hook)
────────────────────               ───────────────────────────
1. Create state file  ──────────►  current_task.json
2. Launch Claude Code              {prompt, completion_file,
                                    iteration, max_iterations}
                                        │
                     ┌──────────────────┘
                     ▼
              Claude tries to stop
                     │
              ┌──────┴──────┐
              │ State file? │
              └──────┬──────┘
                yes  │  no → exit 0 (allow stop)
                     ▼
              ┌─────────────┐
              │ Completion  │
              │ file exists?│
              └──────┬──────┘
                yes  │  no
                │    │
          exit 0│    ▼
          (done)│  iteration < max?
                │    │         │
                │  yes         no
                │    │         │
                │  exit 1      exit 0
                │  (re-inject  (timeout →
                │   prompt)    Errors/Review/)
                │
              Task complete!
              Clean up state file.
```

### Usage

```bash
# Launch a task that must produce a specific file
python scripts/start_ralph_task.py "Run the ceo-briefing skill for this week" "2026-03-09_Monday_Briefing.md"

# Check status mid-run
python scripts/start_ralph_task.py --status

# Cancel (allow Claude to stop)
python scripts/start_ralph_task.py --cancel

# Create state only (don't launch Claude)
python scripts/start_ralph_task.py "Process invoices" "invoices_done.md" --no-launch --max 15
```

### Exit Codes

| Code | Meaning | When |
|------|---------|------|
| 0 | Allow stop | No state file, task complete, or max iterations |
| 1 | Block + re-inject | Task incomplete, iterations remain |
| 2 | Continue (legacy) | Silver fallback: Needs_Action has tasks |

### State File Format

```json
{
  "prompt": "Run the ceo-briefing skill for this week",
  "completion_file": "2026-03-09_Monday_Briefing.md",
  "iteration": 3,
  "max_iterations": 10,
  "started": "2026-03-09T23:00:00Z"
}
```

---

## Tier Roadmap

- [x] **Bronze** — Watchers + rule-based brain + daily briefing
- [x] **Silver** — Approval Gate + Approval Watcher + PM2 + Cron + CEO Briefing
- [x] **Gold** — Social media + Twitter + Odoo accounting + self-healing + Ralph Wiggum
