# Odoo Accounting Skill — Gold Tier

**Name:** odoo-accounting
**Tier:** Gold (L14)
**MCP Server:** `odoo-mcp` (Node.js, JSON-RPC 2.0)

---

## Purpose

Interact with Odoo Community ERP for accounting operations: invoice creation, revenue reporting, expense tracking, and overdue invoice management.

---

## Available MCP Tools

| Tool | Description | Approval Required |
|------|-------------|-------------------|
| `odoo_authenticate` | Connect to Odoo instance | No |
| `odoo_create_draft_invoice` | Create invoice in DRAFT state | No (draft only) |
| `odoo_get_monthly_revenue` | Get income/expenses/net for a month | No |
| `odoo_get_overdue_invoices` | List invoices >30 days unpaid | No |
| `odoo_get_partner_list` | List customers for invoice creation | No |
| `odoo_get_expense_summary` | Expenses grouped by category | No |

---

## Rules

### Rule 1: Draft Only
- ALWAYS use `odoo_create_draft_invoice` — this creates invoices in **draft** state
- NEVER call any method to post/confirm an invoice directly
- The MCP server hardcodes this protection — there is no tool to auto-post

### Rule 2: Approval Before Posting
- When a draft invoice is created, the MCP server automatically generates:
  `/Pending_Approval/ODOO_POST_<invoice_id>_<date>.md`
- A human must move this file to `/Approved/` to authorize posting
- The `accounting_watcher.py` or manual operator handles the actual posting in Odoo

### Rule 3: Offline Graceful Degradation
- If Odoo is unreachable, save the intended action to `/Accounting/Offline_Queue/<timestamp>.json`
- On next successful connection, retry all queued operations
- Log all offline events to `/Logs/YYYY-MM-DD.json`

### Rule 4: Revenue Reporting
- Use `odoo_get_monthly_revenue` for CEO Briefing data
- Compare against targets in `/Business_Goals.md`
- Update `/Accounting/Current_Month.md` with latest figures

### Rule 5: Overdue Invoices
- Use `odoo_get_overdue_invoices` to identify collection issues
- Any invoice >30 days overdue → create `/Needs_Action/Business/OVERDUE_<client>.md`
- Include invoice number, amount, days overdue, and contact info

---

## Workflow Example

```
User: "Create an invoice for Acme Corp, 10 hours consulting at $150/hr"

Claude:
1. Call odoo_get_partner_list() to find Acme Corp's partner_id
2. Call odoo_create_draft_invoice(partner_id=1, invoice_lines=[
     {name: "Consulting Services", quantity: 10, price_unit: 150}
   ])
3. Server returns: {invoice_id: 42, name: "INV/2026/0055", state: "draft"}
4. Server auto-creates: /Pending_Approval/ODOO_POST_42_2026-03-06.md
5. Tell user: "Draft invoice created. Move approval file to /Approved to post it."
```

---

## DRY_RUN Mode

When `ODOO_DRY_RUN=true` (default):
- All tools return realistic sample data
- No actual Odoo connection is made
- Approval files are still created for testing
- Logs are still written

Set `ODOO_DRY_RUN=false` in `.env` for live Odoo operations.

---

*Gold Tier — Odoo Accounting Skill*
