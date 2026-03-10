# Odoo MCP Server — Gold Tier

MCP server exposing Odoo ERP tools via JSON-RPC 2.0.

## Tools

| Tool | Description |
|------|-------------|
| `odoo_authenticate` | Establish Odoo session |
| `odoo_create_draft_invoice` | Create invoice in DRAFT only (never auto-posts) |
| `odoo_get_monthly_revenue` | Income/expenses/net for a month |
| `odoo_get_overdue_invoices` | Invoices >30 days unpaid |
| `odoo_get_partner_list` | Customer list |
| `odoo_get_expense_summary` | Expenses grouped by category |

## Safety Rules

- **DRAFT-ONLY:** Invoices are created in draft state only. Posting requires human approval via `/Pending_Approval/`.
- **DRY_RUN:** Default `ODOO_DRY_RUN=true` returns sample data without Odoo calls.
- **Offline Queue:** Failed operations saved to `/Accounting/Offline_Queue/` for retry.

## Setup

```bash
cd MCP_Servers/odoo_mcp
cp .env.example .env   # Fill in Odoo credentials
npm install
npm start
```

## Environment Variables

See `.env.example` for required configuration.
