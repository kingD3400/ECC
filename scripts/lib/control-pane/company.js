'use strict';

/**
 * Agent-company view for the control pane: the org chart, per-role load, and
 * the inter-agent comms feed.
 *
 * The company's own runtime is Python (`src/company/`), but it writes to state
 * this repo already owns — the `work_items` table in the ECC state store and the
 * `messages` table in the ecc2 database. This module is the read side of that
 * contract, so the board and the feed render without the Python process running.
 *
 * Opt-in, like proximity: the snapshot only includes it when asked, because it
 * opens a second database and parses the roster.
 */

const fs = require('fs');
const path = require('path');

const yaml = require('js-yaml');
const initSqlJs = require('sql.js');

/** `source` value the Python runtime stamps on its work items. */
const COMPANY_SOURCE = 'company';

/** Bus address prefix for company roles (see `session_for` in orchestrator.py). */
const COMPANY_SESSION_PREFIX = 'company:';

/** Company statuses that consume a role's capacity (mirrors IN_FLIGHT_STATUSES). */
const IN_FLIGHT_STATUSES = new Set(['ready', 'running', 'returned']);

/** Roster location relative to the repo root. */
const ROSTER_RELATIVE_PATH = path.join('config', 'agent-company.yaml');

function defaultRepoRoot() {
  return path.join(__dirname, '..', '..', '..');
}

async function openSqlDatabase(dbPath) {
  if (!dbPath || !fs.existsSync(dbPath)) return null;
  const SQL = await initSqlJs();
  return new SQL.Database(fs.readFileSync(dbPath));
}

function execRows(db, sql, params = []) {
  const stmt = db.prepare(sql);
  try {
    stmt.bind(params);
    const rows = [];
    while (stmt.step()) rows.push(stmt.getAsObject());
    return rows;
  } finally {
    stmt.free();
  }
}

function tableExists(db, tableName) {
  return execRows(db, "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1", [tableName]).length > 0;
}

function parseJson(value, fallback) {
  if (typeof value !== 'string' || value.length === 0) return fallback;
  try {
    const parsed = JSON.parse(value);
    return parsed === null || parsed === undefined ? fallback : parsed;
  } catch {
    return fallback;
  }
}

function stringList(value) {
  return Array.isArray(value) ? value.filter(item => typeof item === 'string') : [];
}

/**
 * Load and shape the roster. Returns `null` when the file is missing or invalid
 * — the company view degrades to disabled rather than breaking the whole
 * snapshot.
 */
function loadRoster(rosterPath) {
  if (!fs.existsSync(rosterPath)) return null;

  let document;
  try {
    document = yaml.load(fs.readFileSync(rosterPath, 'utf8'));
  } catch {
    return null;
  }
  if (!document || typeof document !== 'object' || !document.roles || typeof document.roles !== 'object') {
    return null;
  }

  const companyMeta = document.company && typeof document.company === 'object' ? document.company : {};
  const roles = Object.entries(document.roles)
    .filter(([, role]) => role && typeof role === 'object')
    .map(([id, role]) => ({
      id,
      title: typeof role.title === 'string' ? role.title : id,
      reportsTo: typeof role.reports_to === 'string' ? role.reports_to : null,
      agent: typeof role.agent === 'string' ? role.agent : null,
      skills: stringList(role.skills),
      capabilities: stringList(role.capabilities),
      mayDelegateTo: stringList(role.may_delegate_to),
      maxConcurrent: Number.isInteger(role.max_concurrent) && role.max_concurrent > 0 ? role.max_concurrent : 1,
      gate: role.gate === true,
      integrations: stringList(role.integrations)
    }));

  if (roles.length === 0) return null;

  return {
    version: Number.isInteger(document.version) ? document.version : 0,
    company: {
      name: typeof companyMeta.name === 'string' ? companyMeta.name : 'Agent Company',
      gateOwner: typeof companyMeta.gate_owner === 'string' ? companyMeta.gate_owner : null,
      orchestrator: typeof companyMeta.orchestrator === 'string' ? companyMeta.orchestrator : null
    },
    roles,
    edges: roles.filter(role => role.reportsTo).map(role => ({ from: role.reportsTo, to: role.id }))
  };
}

/** Company work items from the ECC state store. */
function readCompanyWorkItems(db) {
  if (!tableExists(db, 'work_items')) return [];
  return execRows(db, 'SELECT * FROM work_items WHERE source = ? ORDER BY created_at ASC, id ASC LIMIT 200', [COMPANY_SOURCE]).map(row => {
    const metadata = parseJson(row.metadata, {});
    const meta = metadata && typeof metadata === 'object' ? metadata : {};
    return {
      id: String(row.id || ''),
      title: String(row.title || ''),
      role: String(meta.company_role || row.owner || ''),
      planId: String(meta.plan_id || row.source_id || ''),
      capability: String(meta.capability || ''),
      status: String(meta.company_status || row.status || ''),
      dbStatus: String(row.status || ''),
      priority: row.priority ? String(row.priority) : 'normal',
      blocker: meta.blocker ? String(meta.blocker) : null,
      updatedAt: String(row.updated_at || '')
    };
  });
}

/**
 * Display-only summary of a message body. The canonical encoders live in
 * `ecc2/src/comms/mod.rs` and `src/company/bus.py`; this only needs to render.
 */
function previewMessage(msgType, content) {
  const parsed = parseJson(content, null);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return String(content || '');
  }
  const [variant, payload] = Object.entries(parsed)[0] || [];
  if (!payload || typeof payload !== 'object') return String(content || '');

  if (variant === 'TaskHandoff') return String(payload.task || '');
  if (variant === 'Query') return String(payload.question || '');
  if (variant === 'Response') return String(payload.answer || '');
  if (variant === 'Completed') return String(payload.summary || '');
  if (variant === 'Conflict') return `${payload.file || ''}: ${payload.description || ''}`;
  return String(msgType || '');
}

/** Recent messages between company roles, newest first. */
function readCompanyMessages(db, limit = 25) {
  if (!tableExists(db, 'messages')) return [];
  const pattern = `${COMPANY_SESSION_PREFIX}%`;
  return execRows(
    db,
    'SELECT * FROM messages WHERE from_session LIKE ? OR to_session LIKE ? ORDER BY id DESC LIMIT ?',
    [pattern, pattern, Math.max(1, Math.min(Number(limit) || 25, 200))]
  ).map(row => ({
    id: Number(row.id || 0),
    from: String(row.from_session || '').replace(COMPANY_SESSION_PREFIX, ''),
    to: String(row.to_session || '').replace(COMPANY_SESSION_PREFIX, ''),
    msgType: String(row.msg_type || ''),
    read: Number(row.read || 0) === 1,
    timestamp: String(row.timestamp || ''),
    summary: previewMessage(row.msg_type, row.content)
  }));
}

/** In-flight work item count per role. */
function loadByRole(workItems) {
  const counts = {};
  for (const item of workItems) {
    if (!IN_FLIGHT_STATUSES.has(item.status)) continue;
    counts[item.role] = (counts[item.role] || 0) + 1;
  }
  return counts;
}

function summarizeWorkItems(workItems) {
  const byStatus = {};
  for (const item of workItems) {
    byStatus[item.status] = (byStatus[item.status] || 0) + 1;
  }
  return { total: workItems.length, byStatus };
}

/**
 * Build the company block for the control-pane snapshot.
 *
 * @param {object} options
 * @param {string} [options.repoRoot]     Repo root, used to locate the roster.
 * @param {string} [options.rosterPath]   Explicit roster path (overrides repoRoot).
 * @param {string} [options.stateDbPath]  ECC state store (work_items).
 * @param {string} [options.dbPath]       ecc2 database (messages).
 * @param {number} [options.commsLimit]   Comms feed length.
 */
async function buildCompanySnapshot(options = {}) {
  const repoRoot = path.resolve(options.repoRoot || defaultRepoRoot());
  const rosterPath = options.rosterPath ? path.resolve(options.rosterPath) : path.join(repoRoot, ROSTER_RELATIVE_PATH);
  const roster = loadRoster(rosterPath);

  if (!roster) {
    return { enabled: false, rosterPath, reason: 'roster missing or invalid', roles: [], edges: [], comms: [] };
  }

  let workItems = [];
  const stateDb = await openSqlDatabase(options.stateDbPath);
  if (stateDb) {
    try {
      workItems = readCompanyWorkItems(stateDb);
    } catch {
      workItems = [];
    } finally {
      stateDb.close();
    }
  }

  let comms = [];
  const messagesDb = await openSqlDatabase(options.dbPath);
  if (messagesDb) {
    try {
      comms = readCompanyMessages(messagesDb, options.commsLimit);
    } catch {
      comms = [];
    } finally {
      messagesDb.close();
    }
  }

  const counts = loadByRole(workItems);
  const roles = roster.roles.map(role => ({
    ...role,
    inFlight: counts[role.id] || 0,
    saturated: (counts[role.id] || 0) >= role.maxConcurrent
  }));

  return {
    enabled: true,
    rosterPath,
    version: roster.version,
    company: roster.company,
    roles,
    edges: roster.edges,
    workItems: { ...summarizeWorkItems(workItems), items: workItems },
    comms,
    counts: {
      roles: roles.length,
      workItems: workItems.length,
      comms: comms.length,
      saturated: roles.filter(role => role.saturated).length
    }
  };
}

module.exports = {
  COMPANY_SESSION_PREFIX,
  COMPANY_SOURCE,
  IN_FLIGHT_STATUSES,
  buildCompanySnapshot,
  loadByRole,
  loadRoster,
  previewMessage,
  readCompanyMessages,
  readCompanyWorkItems,
  summarizeWorkItems
};
