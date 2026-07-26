'use strict';
/**
 * Tests for scripts/company.js — the read-only Node status view of the company.
 */

const assert = require('assert');
const os = require('os');
const path = require('path');

const { filterSnapshot, formatComms, formatRoster, formatStatus, main, parseArgs } = require('../../scripts/company');

let passed = 0;
let failed = 0;

function test(name, fn) {
  try {
    fn();
    console.log(`  PASS ${name}`);
    passed += 1;
  } catch (error) {
    console.log(`  FAIL ${name}`);
    console.log(`    ${error.message}`);
    failed += 1;
  }
}

async function asyncTest(name, fn) {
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

/** Run main() with console output captured, so CLI paths are exercised quietly. */
async function runCli(args) {
  const stdout = [];
  const stderr = [];
  const originalLog = console.log;
  const originalError = console.error;
  console.log = (...parts) => stdout.push(parts.join(' '));
  console.error = (...parts) => stderr.push(parts.join(' '));
  try {
    const code = await main(['node', 'company.js', ...args]);
    return { code, stdout: stdout.join('\n'), stderr: stderr.join('\n') };
  } finally {
    console.log = originalLog;
    console.error = originalError;
  }
}

// Point at paths that do not exist: the roster still loads from the repo, so the
// snapshot is enabled with an empty board — which is exactly the cold-start case.
const MISSING_DBS = ['--state-db', path.join(os.tmpdir(), 'ecc-company-absent-state.db'), '--db', path.join(os.tmpdir(), 'ecc-company-absent-ecc2.db')];

const snapshot = {
  enabled: true,
  company: { name: 'ECC Agent Company', gateOwner: 'ceo', orchestrator: 'chief' },
  roles: [
    { id: 'ceo', title: 'CEO', reportsTo: null, gate: false, inFlight: 0, maxConcurrent: 2, saturated: false },
    { id: 'chief', title: 'Chief', reportsTo: 'ceo', gate: false, inFlight: 1, maxConcurrent: 4, saturated: false },
    { id: 'qa-editor', title: 'QA Editor', reportsTo: 'chief', gate: true, inFlight: 4, maxConcurrent: 4, saturated: true }
  ],
  edges: [],
  workItems: {
    total: 2,
    byStatus: { proposed: 1, ready: 1 },
    items: [
      { id: 'plan-1-t1', role: 'chief', status: 'ready', title: 'Route it' },
      { id: 'plan-1-t2', role: 'qa-editor', status: 'proposed', title: 'Review it' }
    ]
  },
  comms: [
    { from: 'chief', to: 'qa-editor', msgType: 'task_handoff', timestamp: '2026-07-26T08:00:00+00:00', summary: 'Review it' },
    { from: 'qa-editor', to: 'chief', msgType: 'response', timestamp: '2026-07-26T08:05:00+00:00', summary: 'Two findings' }
  ],
  counts: { roles: 3, workItems: 2, comms: 2, saturated: 1 }
};

console.log('\nscripts/company.js\n');

// ---- argument parsing ---------------------------------------------------

test('parseArgs: defaults to status', () => {
  const args = parseArgs(['node', 'company.js']);
  assert.strictEqual(args.command, 'status');
  assert.strictEqual(args.json, false);
  assert.strictEqual(args.limit, 20);
});

test('parseArgs: accepts each command', () => {
  for (const command of ['status', 'roster', 'comms']) {
    assert.strictEqual(parseArgs(['node', 'company.js', command]).command, command);
  }
});

test('parseArgs: reads value flags', () => {
  const args = parseArgs(['node', 'company.js', 'comms', '--limit', '5', '--role', 'qa-editor', '--state-db', '/s.db', '--db', '/m.db']);
  assert.strictEqual(args.limit, 5);
  assert.strictEqual(args.role, 'qa-editor');
  assert.strictEqual(args.stateDbPath, '/s.db');
  assert.strictEqual(args.dbPath, '/m.db');
});

test('parseArgs: --messages-db aliases --db', () => {
  assert.strictEqual(parseArgs(['node', 'company.js', '--messages-db', '/m.db']).dbPath, '/m.db');
});

test('parseArgs: --json sets the flag', () => {
  assert.strictEqual(parseArgs(['node', 'company.js', 'status', '--json']).json, true);
});

test('parseArgs: -h and --help set help', () => {
  assert.strictEqual(parseArgs(['node', 'company.js', '--help']).help, true);
  assert.strictEqual(parseArgs(['node', 'company.js', '-h']).help, true);
});

test('parseArgs: rejects an unknown command', () => {
  assert.throws(() => parseArgs(['node', 'company.js', 'explode']), /Unknown command/);
});

test('parseArgs: rejects an unknown flag', () => {
  assert.throws(() => parseArgs(['node', 'company.js', '--nope']), /Unknown argument/);
});

test('parseArgs: rejects a missing flag value', () => {
  assert.throws(() => parseArgs(['node', 'company.js', '--limit']), /Missing value/);
  assert.throws(() => parseArgs(['node', 'company.js', '--limit', '--json']), /Missing value/);
});

test('parseArgs: rejects a non-positive limit', () => {
  assert.throws(() => parseArgs(['node', 'company.js', '--limit', 'nope']), /positive integer/);
  assert.throws(() => parseArgs(['node', 'company.js', '--limit', '0']), /positive integer/);
});

// ---- formatting ---------------------------------------------------------

test('formatRoster: indents by reporting depth', () => {
  const lines = formatRoster(snapshot).split('\n');
  assert.ok(lines[0].startsWith('ceo'));
  assert.ok(lines[1].startsWith('  chief'));
  assert.ok(lines[2].startsWith('    qa-editor'));
});

test('formatRoster: shows load, gate, and saturation', () => {
  const output = formatRoster(snapshot);
  assert.ok(output.includes('[1/4]'), 'chief load');
  assert.ok(output.includes('gate'), 'gate marker');
  assert.ok(output.includes('SATURATED'), 'saturation marker');
});

test('formatRoster: lists an orphaned role rather than dropping it', () => {
  // A hand-edited roster can leave a role pointing at a missing manager. The
  // tree walk never reaches it, so it must be appended — a role missing from
  // the output is worse than one shown out of place.
  const orphaned = {
    ...snapshot,
    roles: [...snapshot.roles, { id: 'ghost', title: 'Ghost', reportsTo: 'nobody', gate: false, inFlight: 0, maxConcurrent: 1, saturated: false }]
  };
  assert.ok(formatRoster(orphaned).includes('ghost'), 'orphaned role must still be listed');
});

test('formatRoster: survives a reporting cycle', () => {
  const cyclic = {
    ...snapshot,
    roles: [
      { id: 'a', title: 'A', reportsTo: 'b', gate: false, inFlight: 0, maxConcurrent: 1, saturated: false },
      { id: 'b', title: 'B', reportsTo: 'a', gate: false, inFlight: 0, maxConcurrent: 1, saturated: false }
    ]
  };
  const output = formatRoster(cyclic);
  assert.ok(output.includes('a'), 'cycle members must still be listed');
  assert.ok(output.includes('b'));
});

test('formatComms: renders direction, type, and summary', () => {
  const output = formatComms(snapshot);
  assert.ok(output.includes('chief -> qa-editor'));
  assert.ok(output.includes('[task_handoff]'));
  assert.ok(output.includes('Review it'));
});

test('formatComms: empty feed has a readable message', () => {
  assert.strictEqual(formatComms({ ...snapshot, comms: [] }), 'No agent traffic yet.');
});

test('formatStatus: includes the org chart, counts, and feed', () => {
  const output = formatStatus(snapshot);
  assert.ok(output.includes('ECC Agent Company'));
  assert.ok(output.includes('gate: ceo'));
  assert.ok(output.includes('Work items: 2'));
  assert.ok(output.includes('proposed: 1'));
  assert.ok(output.includes('Comms:'));
});

// ---- role filtering -----------------------------------------------------

test('filterSnapshot: no role returns the snapshot unchanged', () => {
  assert.strictEqual(filterSnapshot(snapshot, null), snapshot);
});

test('filterSnapshot: narrows work items to one role', () => {
  const filtered = filterSnapshot(snapshot, 'qa-editor');
  assert.strictEqual(filtered.workItems.total, 1);
  assert.strictEqual(filtered.workItems.items[0].id, 'plan-1-t2');
  assert.deepStrictEqual(filtered.workItems.byStatus, { proposed: 1 });
});

test('filterSnapshot: keeps messages in either direction', () => {
  const filtered = filterSnapshot(snapshot, 'qa-editor');
  assert.strictEqual(filtered.comms.length, 2);
});

test('filterSnapshot: unknown role yields an empty view', () => {
  const filtered = filterSnapshot(snapshot, 'nobody');
  assert.strictEqual(filtered.workItems.total, 0);
  assert.strictEqual(filtered.comms.length, 0);
});

// ---- CLI end to end ----------------------------------------------------

async function runCliTests() {
  await asyncTest('main: status renders the org chart against a cold board', async () => {
    const { code, stdout } = await runCli(['status', ...MISSING_DBS]);
    assert.strictEqual(code, 0);
    assert.ok(stdout.includes('ECC Agent Company'));
    assert.ok(stdout.includes('ceo — CEO'));
    assert.ok(stdout.includes('Work items: 0'));
    assert.ok(stdout.includes('No agent traffic yet.'));
  });

  await asyncTest('main: defaults to status with no command', async () => {
    const { code, stdout } = await runCli([...MISSING_DBS]);
    assert.strictEqual(code, 0);
    assert.ok(stdout.includes('ECC Agent Company'));
  });

  await asyncTest('main: roster prints only the chart', async () => {
    const { code, stdout } = await runCli(['roster', ...MISSING_DBS]);
    assert.strictEqual(code, 0);
    assert.ok(stdout.includes('qa-editor'));
    assert.ok(!stdout.includes('Work items:'));
  });

  await asyncTest('main: comms prints only the feed', async () => {
    const { code, stdout } = await runCli(['comms', ...MISSING_DBS]);
    assert.strictEqual(code, 0);
    assert.strictEqual(stdout.trim(), 'No agent traffic yet.');
  });

  await asyncTest('main: --json emits a parseable snapshot', async () => {
    const { code, stdout } = await runCli(['status', '--json', ...MISSING_DBS]);
    assert.strictEqual(code, 0);
    const payload = JSON.parse(stdout);
    assert.strictEqual(payload.enabled, true);
    assert.ok(payload.roles.length >= 7);
    assert.strictEqual(payload.counts.workItems, 0);
  });

  await asyncTest('main: --role narrows the view', async () => {
    const { code, stdout } = await runCli(['status', '--json', '--role', 'qa-editor', ...MISSING_DBS]);
    assert.strictEqual(code, 0);
    assert.strictEqual(JSON.parse(stdout).workItems.total, 0);
  });

  await asyncTest('main: exits non-zero when the roster is missing', async () => {
    const { code, stderr } = await runCli(['status', '--roster', path.join(os.tmpdir(), 'ecc-no-roster.yaml'), ...MISSING_DBS]);
    assert.strictEqual(code, 1);
    assert.ok(stderr.includes('not configured'));
  });

  await asyncTest('main: reports a missing roster as JSON when asked', async () => {
    const { code, stdout } = await runCli(['status', '--json', '--roster', path.join(os.tmpdir(), 'ecc-no-roster.yaml'), ...MISSING_DBS]);
    assert.strictEqual(code, 1);
    assert.strictEqual(JSON.parse(stdout).enabled, false);
  });

  console.log(`\nResults: Passed: ${passed}, Failed: ${failed}`);
  if (failed > 0) process.exit(1);
}

runCliTests();
