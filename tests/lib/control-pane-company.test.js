'use strict';
/**
 * Tests for the control-pane agent-company view: roster parsing, work-item and
 * comms reads from the shared databases, and the opt-in snapshot wiring.
 */

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const initSqlJs = require('sql.js');

const { buildCompanySnapshot, loadByRole, loadRoster, previewMessage, readCompanyMessages, readCompanyWorkItems, summarizeWorkItems } = require('../../scripts/lib/control-pane/company');
const { buildControlPaneSnapshot } = require('../../scripts/lib/control-pane/state');
const { renderControlPaneHtml } = require('../../scripts/lib/control-pane/ui');

const REPO_ROOT = path.join(__dirname, '..', '..');

let passed = 0;
let failed = 0;

async function test(name, fn) {
  try {
    await fn();
    console.log(`  PASS ${name}`);
    passed += 1;
  } catch (error) {
    console.log(`  FAIL ${name}`);
    console.log(`    ${error.message}`);
    failed += 1;
  }
}

function tempDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'ecc-company-'));
}

function metadataFor(overrides = {}) {
  return JSON.stringify({
    assignee_kind: 'agent',
    company_status: 'proposed',
    company_role: 'scriptwriter',
    plan_id: 'plan-1',
    capability: 'script',
    deliverable: 'A script',
    depends_on: [],
    ...overrides
  });
}

async function writeStateDb(dbPath, rows) {
  const SQL = await initSqlJs();
  const db = new SQL.Database();
  db.run(`
    CREATE TABLE work_items (
      id TEXT PRIMARY KEY,
      source TEXT NOT NULL,
      source_id TEXT,
      title TEXT NOT NULL,
      status TEXT NOT NULL,
      priority TEXT,
      url TEXT,
      owner TEXT,
      repo_root TEXT,
      session_id TEXT,
      metadata TEXT NOT NULL,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );
  `);
  for (const row of rows) {
    db.run('INSERT INTO work_items (id, source, source_id, title, status, priority, url, owner, repo_root, session_id, metadata, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', [
      row.id,
      row.source || 'company',
      row.sourceId || 'plan-1',
      row.title,
      row.status || 'blocked',
      row.priority || 'normal',
      null,
      row.owner || 'scriptwriter',
      null,
      null,
      row.metadata || metadataFor(),
      '2026-07-26T00:00:00Z',
      '2026-07-26T00:00:00Z'
    ]);
  }
  fs.writeFileSync(dbPath, Buffer.from(db.export()));
  db.close();
}

async function writeMessagesDb(dbPath, rows) {
  const SQL = await initSqlJs();
  const db = new SQL.Database();
  db.run(`
    CREATE TABLE messages (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      from_session TEXT NOT NULL,
      to_session TEXT NOT NULL,
      content TEXT NOT NULL,
      msg_type TEXT NOT NULL DEFAULT 'info',
      read INTEGER DEFAULT 0,
      timestamp TEXT NOT NULL
    );
  `);
  for (const row of rows) {
    db.run('INSERT INTO messages (from_session, to_session, content, msg_type, timestamp) VALUES (?,?,?,?,?)', [
      row.from,
      row.to,
      row.content,
      row.msgType || 'task_handoff',
      row.timestamp || '2026-07-26T00:00:00Z'
    ]);
  }
  fs.writeFileSync(dbPath, Buffer.from(db.export()));
  db.close();
}

async function runTests() {
  console.log('\nControl pane: agent company\n');

  // ---- roster ----------------------------------------------------------

  await test('loadRoster: parses the shipped roster', () => {
    const roster = loadRoster(path.join(REPO_ROOT, 'config', 'agent-company.yaml'));
    assert.ok(roster, 'roster should load');
    assert.strictEqual(roster.company.gateOwner, 'ceo');
    assert.strictEqual(roster.company.orchestrator, 'chief');
    assert.ok(roster.roles.length >= 7);
  });

  await test('loadRoster: maps snake_case yaml onto camelCase fields', () => {
    const roster = loadRoster(path.join(REPO_ROOT, 'config', 'agent-company.yaml'));
    const qa = roster.roles.find(role => role.id === 'qa-editor');
    assert.strictEqual(qa.reportsTo, 'content-lead');
    assert.strictEqual(qa.gate, true);
    assert.ok(qa.maxConcurrent >= 1);
    const chief = roster.roles.find(role => role.id === 'chief');
    assert.ok(chief.mayDelegateTo.includes('content-lead'));
  });

  await test('loadRoster: edges exclude the root', () => {
    const roster = loadRoster(path.join(REPO_ROOT, 'config', 'agent-company.yaml'));
    assert.strictEqual(roster.edges.length, roster.roles.length - 1);
    assert.ok(roster.edges.every(edge => edge.from && edge.to));
  });

  await test('loadRoster: missing file returns null', () => {
    assert.strictEqual(loadRoster(path.join(tempDir(), 'nope.yaml')), null);
  });

  await test('loadRoster: malformed yaml returns null rather than throwing', () => {
    const file = path.join(tempDir(), 'bad.yaml');
    fs.writeFileSync(file, 'roles: [unclosed\n  bad: : :');
    assert.strictEqual(loadRoster(file), null);
  });

  await test('loadRoster: yaml without roles returns null', () => {
    const file = path.join(tempDir(), 'empty.yaml');
    fs.writeFileSync(file, 'version: 1\ncompany: {}\n');
    assert.strictEqual(loadRoster(file), null);
  });

  // ---- message preview -------------------------------------------------

  await test('previewMessage: summarizes each envelope variant', () => {
    assert.strictEqual(previewMessage('task_handoff', '{"TaskHandoff":{"task":"Write it","context":"c","priority":"normal"}}'), 'Write it');
    assert.strictEqual(previewMessage('query', '{"Query":{"question":"Why?"}}'), 'Why?');
    assert.strictEqual(previewMessage('response', '{"Response":{"answer":"Because"}}'), 'Because');
    assert.strictEqual(previewMessage('completed', '{"Completed":{"summary":"Done","files_changed":[]}}'), 'Done');
    assert.strictEqual(previewMessage('conflict', '{"Conflict":{"file":"a.md","description":"clash"}}'), 'a.md: clash');
  });

  await test('previewMessage: falls back for non-envelope bodies', () => {
    assert.strictEqual(previewMessage('info', 'plain text'), 'plain text');
    assert.strictEqual(previewMessage('info', '[1,2]'), '[1,2]');
  });

  // ---- reads -----------------------------------------------------------

  await test('readCompanyWorkItems: reads only company-sourced rows', async () => {
    const dir = tempDir();
    const dbPath = path.join(dir, 'state.db');
    await writeStateDb(dbPath, [
      { id: 'plan-1-t1', title: 'Draft the script' },
      { id: 'other-1', title: 'Unrelated', source: 'github', metadata: '{}' }
    ]);

    const SQL = await initSqlJs();
    const db = new SQL.Database(fs.readFileSync(dbPath));
    try {
      const items = readCompanyWorkItems(db);
      assert.strictEqual(items.length, 1);
      assert.strictEqual(items[0].id, 'plan-1-t1');
      assert.strictEqual(items[0].role, 'scriptwriter');
      assert.strictEqual(items[0].status, 'proposed');
      assert.strictEqual(items[0].blocker, null);
    } finally {
      db.close();
    }
  });

  await test('readCompanyWorkItems: surfaces the gate blocker', async () => {
    const dir = tempDir();
    const dbPath = path.join(dir, 'state.db');
    await writeStateDb(dbPath, [{ id: 'plan-1-t1', title: 'Draft', metadata: metadataFor({ blocker: 'awaiting-gate' }) }]);

    const SQL = await initSqlJs();
    const db = new SQL.Database(fs.readFileSync(dbPath));
    try {
      assert.strictEqual(readCompanyWorkItems(db)[0].blocker, 'awaiting-gate');
    } finally {
      db.close();
    }
  });

  await test('readCompanyMessages: reads only company traffic and strips the prefix', async () => {
    const dir = tempDir();
    const dbPath = path.join(dir, 'ecc2.db');
    await writeMessagesDb(dbPath, [
      { from: 'company:chief', to: 'company:qa-editor', content: '{"Query":{"question":"Ready?"}}', msgType: 'query' },
      { from: 'sid-real-session', to: 'sid-other', content: 'unrelated', msgType: 'info' }
    ]);

    const SQL = await initSqlJs();
    const db = new SQL.Database(fs.readFileSync(dbPath));
    try {
      const messages = readCompanyMessages(db, 10);
      assert.strictEqual(messages.length, 1);
      assert.strictEqual(messages[0].from, 'chief');
      assert.strictEqual(messages[0].to, 'qa-editor');
      assert.strictEqual(messages[0].summary, 'Ready?');
    } finally {
      db.close();
    }
  });

  // ---- aggregation -----------------------------------------------------

  await test('loadByRole: only in-flight statuses consume capacity', () => {
    const counts = loadByRole([
      { role: 'scriptwriter', status: 'ready' },
      { role: 'scriptwriter', status: 'running' },
      { role: 'scriptwriter', status: 'proposed' },
      { role: 'qa-editor', status: 'done' },
      { role: 'qa-editor', status: 'returned' }
    ]);
    assert.deepStrictEqual(counts, { scriptwriter: 2, 'qa-editor': 1 });
  });

  await test('summarizeWorkItems: counts by status', () => {
    const summary = summarizeWorkItems([{ status: 'proposed' }, { status: 'proposed' }, { status: 'ready' }]);
    assert.strictEqual(summary.total, 3);
    assert.deepStrictEqual(summary.byStatus, { proposed: 2, ready: 1 });
  });

  // ---- snapshot --------------------------------------------------------

  await test('buildCompanySnapshot: disabled when the roster is missing', async () => {
    const snapshot = await buildCompanySnapshot({ rosterPath: path.join(tempDir(), 'nope.yaml') });
    assert.strictEqual(snapshot.enabled, false);
    assert.ok(snapshot.reason);
    assert.deepStrictEqual(snapshot.roles, []);
  });

  await test('buildCompanySnapshot: works with no databases present', async () => {
    const snapshot = await buildCompanySnapshot({ repoRoot: REPO_ROOT, stateDbPath: '/nonexistent/a.db', dbPath: '/nonexistent/b.db' });
    assert.strictEqual(snapshot.enabled, true);
    assert.strictEqual(snapshot.counts.workItems, 0);
    assert.strictEqual(snapshot.counts.comms, 0);
    assert.ok(snapshot.roles.every(role => role.inFlight === 0));
  });

  await test('buildCompanySnapshot: joins load onto roles and flags saturation', async () => {
    const dir = tempDir();
    const stateDbPath = path.join(dir, 'state.db');
    // scriptwriter has max_concurrent 2 in the shipped roster.
    await writeStateDb(stateDbPath, [
      { id: 'plan-1-t1', title: 'A', status: 'ready', metadata: metadataFor({ company_status: 'ready' }) },
      { id: 'plan-1-t2', title: 'B', status: 'ready', metadata: metadataFor({ company_status: 'ready' }) }
    ]);

    const snapshot = await buildCompanySnapshot({ repoRoot: REPO_ROOT, stateDbPath });
    const scriptwriter = snapshot.roles.find(role => role.id === 'scriptwriter');
    assert.strictEqual(scriptwriter.inFlight, 2);
    assert.strictEqual(scriptwriter.saturated, true);
    assert.strictEqual(snapshot.counts.saturated, 1);
  });

  await test('buildCompanySnapshot: proposed work does not saturate a role', async () => {
    const dir = tempDir();
    const stateDbPath = path.join(dir, 'state.db');
    await writeStateDb(stateDbPath, [
      { id: 'plan-1-t1', title: 'A' },
      { id: 'plan-1-t2', title: 'B' },
      { id: 'plan-1-t3', title: 'C' }
    ]);

    const snapshot = await buildCompanySnapshot({ repoRoot: REPO_ROOT, stateDbPath });
    assert.strictEqual(snapshot.roles.find(role => role.id === 'scriptwriter').saturated, false);
    assert.strictEqual(snapshot.workItems.byStatus.proposed, 3);
  });

  // ---- opt-in wiring ---------------------------------------------------

  await test('buildControlPaneSnapshot: omits company unless requested', async () => {
    const snapshot = await buildControlPaneSnapshot({
      repoRoot: REPO_ROOT,
      dbPath: path.join(tempDir(), 'missing.db'),
      stateDbPath: path.join(tempDir(), 'missing-state.db'),
      config: {}
    });
    assert.strictEqual(snapshot.company, null);
  });

  await test('buildControlPaneSnapshot: includes company when opted in, even with no ecc2 database', async () => {
    const snapshot = await buildControlPaneSnapshot({
      repoRoot: REPO_ROOT,
      dbPath: path.join(tempDir(), 'missing.db'),
      stateDbPath: path.join(tempDir(), 'missing-state.db'),
      config: {},
      includeCompany: true
    });
    assert.ok(snapshot.company, 'company block should be present');
    assert.strictEqual(snapshot.company.enabled, true);
    assert.ok(snapshot.company.roles.length >= 7);
  });

  // ---- rendering safety ------------------------------------------------

  await test('ui: message content is escaped before rendering', () => {
    const html = renderControlPaneHtml();
    assert.ok(html.includes('escapeHtml(message.summary)'), 'comms summary must be escaped');
    assert.ok(html.includes('escapeHtml(message.from)'), 'comms sender must be escaped');
    assert.ok(html.includes('escapeHtml(role.title)'), 'role title must be escaped');
    assert.ok(html.includes('escapeHtml(role.capabilities.join'), 'capabilities must be escaped');
  });

  await test('ui: company panels are mounted', () => {
    const html = renderControlPaneHtml();
    assert.ok(html.includes('id="company"'));
    assert.ok(html.includes('id="comms"'));
    assert.ok(html.includes('renderCompany(snapshot.company)'));
    assert.ok(html.includes('renderComms(snapshot.company)'));
  });

  console.log(`\nResults: Passed: ${passed}, Failed: ${failed}`);
  if (failed > 0) process.exit(1);
}

runTests();
