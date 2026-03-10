# Cross-Domain Router — Gold Tier

Routes incoming `/Needs_Action/*.md` files into domain-specific sub-folders.

## Routing Rules

| Domain | Keywords | Destination |
|--------|----------|-------------|
| Business | invoice, payment, client, project, revenue, business, contract, proposal, quote, budget, accounting, salary, vendor, supplier, tax, profit, expense, billing, deal, partnership, meeting, deadline, milestone, deliverable | `/Needs_Action/Business/` |
| Personal | personal, family, health, home, grocery, doctor, appointment, school, kids, vacation, birthday, gym, recipe, shopping, errand | `/Needs_Action/Personal/` |
| Unclassified | (no keywords matched) | stays in `/Needs_Action/` |

## How It Works

1. Polls `/Needs_Action/` every 10 seconds for root-level `.md` files
2. Reads file content and counts keyword hits for each domain
3. Domain with more hits wins; ties stay unclassified
4. Moves file to the winning sub-folder
5. Logs every decision to `/Logs/routing_log.json`
6. Dedup via `.router_seen.json` — each file routed only once

## Usage

```bash
# Standalone
python router.py

# Via PM2 (recommended)
pm2 start ecosystem.config.js
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| VAULT_PATH | auto-detected | Path to vault root |
| ROUTER_POLL_INTERVAL | 10 | Seconds between scans |
| BUSINESS_KEYWORDS | (see router.py) | Comma-separated business keywords |
| PERSONAL_KEYWORDS | (see router.py) | Comma-separated personal keywords |

## Files

- `router.py` — Main router script
- `.router_seen.json` — Dedup registry (auto-created)
- `logs/router.log` — Skill-level log
