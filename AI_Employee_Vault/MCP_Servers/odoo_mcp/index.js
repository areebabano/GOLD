#!/usr/bin/env node
/**
 * Odoo Community MCP Server — Gold Tier
 * =======================================
 * Connects to Odoo ERP via JSON-RPC 2.0 and exposes accounting tools
 * to Claude Code through the Model Context Protocol.
 *
 * Tools Exposed:
 *   - authenticate         → establish Odoo session
 *   - create_draft_invoice → create invoice in DRAFT state (never auto-posts)
 *   - get_monthly_revenue  → income / expenses / net for a given month
 *   - get_overdue_invoices → invoices >30 days unpaid
 *   - get_partner_list     → customer list for invoice creation
 *   - get_expense_summary  → expenses grouped by category
 *
 * APPROVAL RULE (hardcoded):
 *   Any action that would POST/confirm an invoice MUST:
 *     1. Create /Pending_Approval/Business/ODOO_POST_<invoice_id>_<date>.md
 *     2. Wait for human to move to /Approved/
 *     3. NEVER auto-confirm. Always draft-only without explicit approval.
 *
 * Usage:
 *   node index.js          # starts MCP server on stdio
 *
 * Environment:
 *   ODOO_URL       = http://localhost:8069
 *   ODOO_DB        = your_db_name
 *   ODOO_USERNAME  = admin
 *   ODOO_PASSWORD  = admin
 *   ODOO_DRY_RUN   = true
 *   VAULT_PATH     = D:/AI_Employee_Vault
 */

import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import {
  CallToolRequestSchema,
  ListToolsRequestSchema,
} from "@modelcontextprotocol/sdk/types.js";
import axios from "axios";
import { existsSync, mkdirSync, readFileSync, writeFileSync, readdirSync } from "fs";
import { join, resolve } from "path";

// ── Configuration ──────────────────────────────────────────────────────────

const ODOO_URL    = process.env.ODOO_URL    || "http://localhost:8069";
const ODOO_DB     = process.env.ODOO_DB     || "";
const ODOO_USER   = process.env.ODOO_USERNAME || "admin";
const ODOO_PASS   = process.env.ODOO_PASSWORD || "admin";
const DRY_RUN     = (process.env.ODOO_DRY_RUN || "true").toLowerCase() === "true";
const VAULT_PATH  = process.env.VAULT_PATH  || resolve(join(__dirname, "..", ".."));

const PENDING_DIR    = join(VAULT_PATH, "Pending_Approval");
const ACCOUNTING_DIR = join(VAULT_PATH, "Accounting");
const OFFLINE_QUEUE  = join(ACCOUNTING_DIR, "Offline_Queue");
const LOGS_DIR       = join(VAULT_PATH, "Logs");

// Ensure directories exist
for (const dir of [PENDING_DIR, ACCOUNTING_DIR, OFFLINE_QUEUE, LOGS_DIR]) {
  if (!existsSync(dir)) mkdirSync(dir, { recursive: true });
}

// ── Session state ──────────────────────────────────────────────────────────

let sessionUid = null;
let sessionDb  = ODOO_DB;

// ── JSON-RPC 2.0 client ───────────────────────────────────────────────────

let rpcId = 0;

async function jsonRpc(service, method, args) {
  rpcId++;
  const url = `${ODOO_URL}/jsonrpc`;
  const payload = {
    jsonrpc: "2.0",
    id: rpcId,
    method: "call",
    params: { service, method, args },
  };

  const resp = await axios.post(url, payload, {
    headers: { "Content-Type": "application/json" },
    timeout: 30000,
  });

  if (resp.data.error) {
    const err = resp.data.error;
    throw new Error(
      err.data?.message || err.message || JSON.stringify(err)
    );
  }

  return resp.data.result;
}

// Convenience: call Odoo object method
async function odooCall(model, method, args = [], kwargs = {}) {
  return jsonRpc("object", "execute_kw", [
    sessionDb,
    sessionUid,
    ODOO_PASS,
    model,
    method,
    args,
    kwargs,
  ]);
}

// ── ISO timestamp helper ───────────────────────────────────────────────────

function utcNow() {
  return new Date().toISOString().replace(/\.\d+Z$/, "Z");
}

function todayStr() {
  return new Date().toISOString().slice(0, 10);
}

// ── Vault logging ──────────────────────────────────────────────────────────

function vaultLog(event, details = {}) {
  const today = todayStr();
  const logFile = join(LOGS_DIR, `${today}.json`);

  let data = { log_date: today, tier: "Gold", entries: [] };
  if (existsSync(logFile)) {
    try {
      data = JSON.parse(readFileSync(logFile, "utf-8"));
    } catch { /* reset on parse error */ }
  }
  if (!Array.isArray(data.entries)) data.entries = [];

  data.entries.push({
    timestamp: utcNow(),
    level: "AUDIT",
    component: "OdooMCP",
    event,
    actor: "Odoo MCP Server (Gold Tier)",
    status: "success",
    ...details,
  });

  writeFileSync(logFile, JSON.stringify(data, null, 2));
}

// ── Approval file writer ───────────────────────────────────────────────────

function createPostApproval(invoiceId, invoiceName, amountTotal, partnerName) {
  const ts = utcNow().replace(/[-:T]/g, "").slice(0, 15);
  const filename = `ODOO_POST_${invoiceId}_${todayStr()}.md`;
  const filepath = join(PENDING_DIR, filename);

  const now = utcNow();
  const content = `---
type: approval_request
action: odoo_post_invoice
source_type: accounting
invoice_id: ${invoiceId}
invoice_name: ${invoiceName}
partner: ${partnerName}
amount_total: ${amountTotal}
created: ${now}
reason: Invoice posting requires human approval before confirmation in Odoo
status: pending
---

## Odoo Invoice Post — Approval Request

**Invoice:** ${invoiceName}
**Partner:** ${partnerName}
**Amount:** $${amountTotal}
**State:** Draft (will be posted/confirmed upon approval)

### Action

Posting this invoice will:
1. Change state from **draft** to **posted** in Odoo
2. Generate accounting journal entries
3. Make the invoice visible to the customer

### To Approve

Move this file to /Approved folder.

### To Reject

Move this file to /Rejected folder.

---

*Auto-generated by Odoo MCP Server (Gold Tier) — ${now}*
`;

  writeFileSync(filepath, content);
  vaultLog("odoo_approval_created", { file: filename, invoice_id: invoiceId });
  return filename;
}

// ── Offline Queue (graceful degradation) ───────────────────────────────────

function saveToOfflineQueue(action, params) {
  const ts = utcNow().replace(/[-:T]/g, "").slice(0, 15);
  const filename = `OFFLINE_ODOO_${action}_${ts}.json`;
  const filepath = join(OFFLINE_QUEUE, filename);

  writeFileSync(filepath, JSON.stringify({
    action,
    params,
    created: utcNow(),
    status: "pending_retry",
  }, null, 2));

  return filename;
}

// ── DRY_RUN sample data generators ─────────────────────────────────────────

function sampleMonthlyRevenue(month, year) {
  return {
    month,
    year,
    income: 8450.00,
    expenses: 3200.00,
    net: 5250.00,
    invoice_count: 12,
    expense_count: 8,
    currency: "USD",
    source: "DRY_RUN sample data",
  };
}

function sampleOverdueInvoices() {
  return [
    {
      id: 1001,
      name: "INV/2026/0042",
      partner: "Acme Corp",
      amount_total: 2500.00,
      amount_residual: 2500.00,
      date_invoice: "2026-01-15",
      date_due: "2026-02-14",
      days_overdue: 20,
      state: "posted",
    },
    {
      id: 1002,
      name: "INV/2026/0038",
      partner: "GlobalTech Ltd",
      amount_total: 4800.00,
      amount_residual: 4800.00,
      date_invoice: "2026-01-05",
      date_due: "2026-02-04",
      days_overdue: 30,
      state: "posted",
    },
  ];
}

function samplePartners() {
  return [
    { id: 1, name: "Acme Corp", email: "billing@acme.com" },
    { id: 2, name: "GlobalTech Ltd", email: "accounts@globaltech.com" },
    { id: 3, name: "StartupXYZ", email: "finance@startupxyz.io" },
  ];
}

function sampleExpenseSummary(month, year) {
  return {
    month,
    year,
    total: 3200.00,
    by_category: [
      { category: "Software & SaaS", amount: 850.00, count: 4 },
      { category: "Cloud Infrastructure", amount: 1200.00, count: 2 },
      { category: "Office Supplies", amount: 350.00, count: 5 },
      { category: "Marketing", amount: 500.00, count: 3 },
      { category: "Travel", amount: 300.00, count: 1 },
    ],
    currency: "USD",
    source: "DRY_RUN sample data",
  };
}

// ══════════════════════════════════════════════════════════════════════════════
// MCP TOOL DEFINITIONS
// ══════════════════════════════════════════════════════════════════════════════

const TOOLS = [
  {
    name: "odoo_authenticate",
    description:
      "Authenticate with Odoo ERP via JSON-RPC. Returns uid and session info. " +
      "Must be called before any other Odoo tool.",
    inputSchema: {
      type: "object",
      properties: {
        url:      { type: "string", description: "Odoo server URL (e.g. http://localhost:8069)" },
        db:       { type: "string", description: "Database name" },
        username: { type: "string", description: "Odoo username" },
        password: { type: "string", description: "Odoo password" },
      },
      required: ["url", "db", "username", "password"],
    },
  },
  {
    name: "odoo_create_draft_invoice",
    description:
      "Create a DRAFT customer invoice in Odoo. NEVER auto-posts. " +
      "The invoice remains in draft state until a human moves the approval file " +
      "from /Pending_Approval to /Approved. Returns invoice_id, name, amount, state.",
    inputSchema: {
      type: "object",
      properties: {
        partner_id: { type: "number", description: "Odoo partner (customer) ID" },
        invoice_lines: {
          type: "array",
          description: "Array of line items: [{name, quantity, price_unit}]",
          items: {
            type: "object",
            properties: {
              name:       { type: "string", description: "Product/service description" },
              quantity:   { type: "number", description: "Quantity (default 1)" },
              price_unit: { type: "number", description: "Unit price" },
            },
            required: ["name", "price_unit"],
          },
        },
        date:  { type: "string", description: "Invoice date (YYYY-MM-DD). Defaults to today." },
        notes: { type: "string", description: "Internal notes for the invoice" },
      },
      required: ["partner_id", "invoice_lines"],
    },
  },
  {
    name: "odoo_get_monthly_revenue",
    description:
      "Get monthly revenue summary from Odoo: total income, expenses, and net profit.",
    inputSchema: {
      type: "object",
      properties: {
        month: { type: "number", description: "Month number (1-12)" },
        year:  { type: "number", description: "Four-digit year" },
      },
      required: ["month", "year"],
    },
  },
  {
    name: "odoo_get_overdue_invoices",
    description:
      "Get list of customer invoices that are >30 days past due and still unpaid.",
    inputSchema: {
      type: "object",
      properties: {},
    },
  },
  {
    name: "odoo_get_partner_list",
    description:
      "Get list of customers (partners) from Odoo for invoice creation.",
    inputSchema: {
      type: "object",
      properties: {},
    },
  },
  {
    name: "odoo_get_expense_summary",
    description:
      "Get expense summary for a given month, grouped by category.",
    inputSchema: {
      type: "object",
      properties: {
        month: { type: "number", description: "Month number (1-12)" },
        year:  { type: "number", description: "Four-digit year" },
      },
      required: ["month", "year"],
    },
  },
];

// ══════════════════════════════════════════════════════════════════════════════
// TOOL HANDLERS
// ══════════════════════════════════════════════════════════════════════════════

async function handleAuthenticate({ url, db, username, password }) {
  if (DRY_RUN) {
    const result = {
      uid: 2,
      db,
      username,
      session: "dry_run_session",
      dry_run: true,
      message: "[DRY_RUN] Simulated authentication — no actual Odoo connection",
    };
    vaultLog("odoo_auth_dry_run", { db, username });
    return result;
  }

  try {
    const uid = await jsonRpc("common", "authenticate", [db, username, password, {}]);

    if (!uid) {
      return { success: false, error: "Authentication failed — invalid credentials" };
    }

    sessionUid = uid;
    sessionDb  = db;

    vaultLog("odoo_authenticated", { db, username, uid });
    return { uid, db, username, session: "active", dry_run: false };
  } catch (err) {
    // Graceful degradation
    saveToOfflineQueue("authenticate", { url, db, username });
    return {
      success: false,
      error: `Odoo connection failed: ${err.message}`,
      offline_queued: true,
    };
  }
}

async function handleCreateDraftInvoice({ partner_id, invoice_lines, date, notes }) {
  const invoiceDate = date || todayStr();

  if (DRY_RUN) {
    const lines = (invoice_lines || []).map((l, i) => ({
      name: l.name,
      quantity: l.quantity || 1,
      price_unit: l.price_unit,
      subtotal: (l.quantity || 1) * l.price_unit,
    }));
    const total = lines.reduce((s, l) => s + l.subtotal, 0);

    const dryResult = {
      invoice_id: 9999,
      name: `DRY/INV/${todayStr().replace(/-/g, "")}/0001`,
      amount_total: total,
      state: "draft",
      partner_id,
      date: invoiceDate,
      lines,
      dry_run: true,
      message: "[DRY_RUN] Invoice NOT created in Odoo — simulation only",
    };

    // Still create approval file even in dry run
    const approvalFile = createPostApproval(
      9999,
      dryResult.name,
      total,
      `Partner #${partner_id}`
    );
    dryResult.approval_file = approvalFile;

    vaultLog("odoo_draft_invoice_dry_run", {
      partner_id,
      amount: total,
      lines: lines.length,
    });

    return dryResult;
  }

  if (!sessionUid) {
    return { success: false, error: "Not authenticated. Call odoo_authenticate first." };
  }

  try {
    // Build invoice lines in Odoo format: [(0, 0, {...})]
    const odooLines = (invoice_lines || []).map((l) => [
      0,
      0,
      {
        name: l.name,
        quantity: l.quantity || 1,
        price_unit: l.price_unit,
      },
    ]);

    // Create invoice in DRAFT state
    const invoiceId = await odooCall("account.move", "create", [
      {
        move_type: "out_invoice",
        partner_id,
        invoice_date: invoiceDate,
        narration: notes || "",
        invoice_line_ids: odooLines,
      },
    ]);

    // Read back the created invoice
    const invoices = await odooCall("account.move", "read", [[invoiceId]], {
      fields: ["name", "amount_total", "state", "partner_id"],
    });

    const inv = invoices[0];
    const partnerName =
      Array.isArray(inv.partner_id) ? inv.partner_id[1] : `Partner #${partner_id}`;

    // Create approval file (NEVER auto-post)
    const approvalFile = createPostApproval(
      invoiceId,
      inv.name,
      inv.amount_total,
      partnerName
    );

    vaultLog("odoo_draft_invoice_created", {
      invoice_id: invoiceId,
      name: inv.name,
      amount: inv.amount_total,
      approval_file: approvalFile,
    });

    return {
      invoice_id: invoiceId,
      name: inv.name,
      amount_total: inv.amount_total,
      state: "draft",
      partner: partnerName,
      approval_file: approvalFile,
      message:
        "Invoice created as DRAFT. Move the approval file from " +
        "/Pending_Approval to /Approved to post it.",
    };
  } catch (err) {
    saveToOfflineQueue("create_draft_invoice", {
      partner_id,
      invoice_lines,
      date: invoiceDate,
      notes,
    });
    return {
      success: false,
      error: `Failed to create invoice: ${err.message}`,
      offline_queued: true,
    };
  }
}

async function handleGetMonthlyRevenue({ month, year }) {
  if (DRY_RUN) {
    const result = sampleMonthlyRevenue(month, year);
    vaultLog("odoo_revenue_dry_run", { month, year });
    return result;
  }

  if (!sessionUid) {
    return { success: false, error: "Not authenticated." };
  }

  try {
    const startDate = `${year}-${String(month).padStart(2, "0")}-01`;
    const endMonth = month === 12 ? 1 : month + 1;
    const endYear  = month === 12 ? year + 1 : year;
    const endDate  = `${endYear}-${String(endMonth).padStart(2, "0")}-01`;

    // Income: posted customer invoices
    const invoices = await odooCall("account.move", "search_read", [
      [
        ["move_type", "=", "out_invoice"],
        ["state", "=", "posted"],
        ["invoice_date", ">=", startDate],
        ["invoice_date", "<", endDate],
      ],
    ], { fields: ["amount_total"] });

    const income = invoices.reduce((s, i) => s + (i.amount_total || 0), 0);

    // Expenses: posted vendor bills
    const bills = await odooCall("account.move", "search_read", [
      [
        ["move_type", "=", "in_invoice"],
        ["state", "=", "posted"],
        ["invoice_date", ">=", startDate],
        ["invoice_date", "<", endDate],
      ],
    ], { fields: ["amount_total"] });

    const expenses = bills.reduce((s, b) => s + (b.amount_total || 0), 0);

    const result = {
      month,
      year,
      income: Math.round(income * 100) / 100,
      expenses: Math.round(expenses * 100) / 100,
      net: Math.round((income - expenses) * 100) / 100,
      invoice_count: invoices.length,
      expense_count: bills.length,
      currency: "USD",
    };

    vaultLog("odoo_revenue_fetched", { month, year, ...result });
    return result;
  } catch (err) {
    return { success: false, error: `Revenue fetch failed: ${err.message}` };
  }
}

async function handleGetOverdueInvoices() {
  if (DRY_RUN) {
    const result = sampleOverdueInvoices();
    vaultLog("odoo_overdue_dry_run", { count: result.length });
    return { invoices: result, count: result.length, dry_run: true };
  }

  if (!sessionUid) {
    return { success: false, error: "Not authenticated." };
  }

  try {
    const today = new Date();
    const cutoff = new Date(today);
    cutoff.setDate(cutoff.getDate() - 30);
    const cutoffStr = cutoff.toISOString().slice(0, 10);

    const invoices = await odooCall("account.move", "search_read", [
      [
        ["move_type", "=", "out_invoice"],
        ["state", "=", "posted"],
        ["payment_state", "in", ["not_paid", "partial"]],
        ["invoice_date_due", "<", cutoffStr],
      ],
    ], {
      fields: [
        "name",
        "partner_id",
        "amount_total",
        "amount_residual",
        "invoice_date",
        "invoice_date_due",
        "state",
      ],
    });

    const results = invoices.map((inv) => {
      const dueDate = new Date(inv.invoice_date_due);
      const daysOverdue = Math.floor((today - dueDate) / 86400000);
      return {
        id: inv.id,
        name: inv.name,
        partner: Array.isArray(inv.partner_id) ? inv.partner_id[1] : "Unknown",
        amount_total: inv.amount_total,
        amount_residual: inv.amount_residual,
        date_invoice: inv.invoice_date,
        date_due: inv.invoice_date_due,
        days_overdue: daysOverdue,
        state: inv.state,
      };
    });

    vaultLog("odoo_overdue_fetched", { count: results.length });
    return { invoices: results, count: results.length };
  } catch (err) {
    return { success: false, error: `Overdue fetch failed: ${err.message}` };
  }
}

async function handleGetPartnerList() {
  if (DRY_RUN) {
    const result = samplePartners();
    vaultLog("odoo_partners_dry_run", { count: result.length });
    return { partners: result, count: result.length, dry_run: true };
  }

  if (!sessionUid) {
    return { success: false, error: "Not authenticated." };
  }

  try {
    const partners = await odooCall("res.partner", "search_read", [
      [["customer_rank", ">", 0]],
    ], {
      fields: ["name", "email", "phone", "city", "country_id"],
      limit: 100,
    });

    const results = partners.map((p) => ({
      id: p.id,
      name: p.name,
      email: p.email || "",
      phone: p.phone || "",
      city: p.city || "",
      country: Array.isArray(p.country_id) ? p.country_id[1] : "",
    }));

    vaultLog("odoo_partners_fetched", { count: results.length });
    return { partners: results, count: results.length };
  } catch (err) {
    return { success: false, error: `Partner fetch failed: ${err.message}` };
  }
}

async function handleGetExpenseSummary({ month, year }) {
  if (DRY_RUN) {
    const result = sampleExpenseSummary(month, year);
    vaultLog("odoo_expenses_dry_run", { month, year });
    return result;
  }

  if (!sessionUid) {
    return { success: false, error: "Not authenticated." };
  }

  try {
    const startDate = `${year}-${String(month).padStart(2, "0")}-01`;
    const endMonth = month === 12 ? 1 : month + 1;
    const endYear  = month === 12 ? year + 1 : year;
    const endDate  = `${endYear}-${String(endMonth).padStart(2, "0")}-01`;

    // Vendor bills
    const bills = await odooCall("account.move", "search_read", [
      [
        ["move_type", "=", "in_invoice"],
        ["state", "=", "posted"],
        ["invoice_date", ">=", startDate],
        ["invoice_date", "<", endDate],
      ],
    ], {
      fields: ["amount_total", "invoice_line_ids"],
    });

    // For category grouping, read invoice lines
    const lineIds = bills.flatMap((b) => b.invoice_line_ids || []);
    let byCategory = {};
    let total = 0;

    if (lineIds.length > 0) {
      const lines = await odooCall("account.move.line", "read", [lineIds], {
        fields: ["name", "price_subtotal", "account_id"],
      });

      for (const line of lines) {
        const cat = Array.isArray(line.account_id)
          ? line.account_id[1]
          : "Uncategorized";
        if (!byCategory[cat]) byCategory[cat] = { amount: 0, count: 0 };
        byCategory[cat].amount += line.price_subtotal || 0;
        byCategory[cat].count += 1;
        total += line.price_subtotal || 0;
      }
    } else {
      total = bills.reduce((s, b) => s + (b.amount_total || 0), 0);
      byCategory["General"] = { amount: total, count: bills.length };
    }

    const result = {
      month,
      year,
      total: Math.round(total * 100) / 100,
      by_category: Object.entries(byCategory).map(([cat, v]) => ({
        category: cat,
        amount: Math.round(v.amount * 100) / 100,
        count: v.count,
      })),
      currency: "USD",
    };

    vaultLog("odoo_expenses_fetched", { month, year, total: result.total });
    return result;
  } catch (err) {
    return { success: false, error: `Expense fetch failed: ${err.message}` };
  }
}

// ══════════════════════════════════════════════════════════════════════════════
// MCP SERVER SETUP
// ══════════════════════════════════════════════════════════════════════════════

const server = new Server(
  {
    name: "odoo-mcp",
    version: "1.0.0",
  },
  {
    capabilities: {
      tools: {},
    },
  }
);

// List tools
server.setRequestHandler(ListToolsRequestSchema, async () => ({
  tools: TOOLS,
}));

// Handle tool calls
server.setRequestHandler(CallToolRequestSchema, async (request) => {
  const { name, arguments: args } = request.params;

  try {
    let result;

    switch (name) {
      case "odoo_authenticate":
        result = await handleAuthenticate(args);
        break;
      case "odoo_create_draft_invoice":
        result = await handleCreateDraftInvoice(args);
        break;
      case "odoo_get_monthly_revenue":
        result = await handleGetMonthlyRevenue(args);
        break;
      case "odoo_get_overdue_invoices":
        result = await handleGetOverdueInvoices(args);
        break;
      case "odoo_get_partner_list":
        result = await handleGetPartnerList(args);
        break;
      case "odoo_get_expense_summary":
        result = await handleGetExpenseSummary(args);
        break;
      default:
        return {
          content: [
            {
              type: "text",
              text: JSON.stringify({ error: `Unknown tool: ${name}` }),
            },
          ],
        };
    }

    return {
      content: [
        {
          type: "text",
          text: JSON.stringify(result, null, 2),
        },
      ],
    };
  } catch (err) {
    return {
      content: [
        {
          type: "text",
          text: JSON.stringify({
            error: err.message,
            tool: name,
          }),
        },
      ],
      isError: true,
    };
  }
});

// ── Start server ───────────────────────────────────────────────────────────

async function main() {
  const transport = new StdioServerTransport();
  await server.connect(transport);
  console.error(`Odoo MCP Server started (DRY_RUN=${DRY_RUN})`);
}

main().catch((err) => {
  console.error("Fatal error:", err);
  process.exit(1);
});
