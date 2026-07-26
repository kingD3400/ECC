#!/usr/bin/env node
'use strict';

/**
 * Read-only status view of the agent company.
 *
 * The company is driven from Python (`python -m company ...`); this is the Node
 * side that reads the same state, so `npm run company:status` works without a
 * Python environment. Mutations deliberately live only in the Python CLI and the
 * control pane, so there is one place each state change can happen.
 */

const path = require('path');

const { buildCompanySnapshot } = require('./lib/control-pane/company');
const { resolveControlPaneConfig } = require('./lib/control-pane/state');

const VALUE_FLAGS = new Set(['--db', '--limit', '--messages-db', '--role', '--roster', '--state-db']);

function showHelp(exitCode = 0) {
  console.log(`
Usage:
  node scripts/company.js [status] [options]
  node scripts/company.js roster [options]
  node scripts/company.js comms [--limit <n>] [options]

Read the agent company org chart, per-role load, and comms feed from the shared
ECC state. Plans are created and approved with the Python CLI:

  python -m company plan "<goal>"
  python -m company approve <plan-id>

Options:
  --role <role>          Filter work items and comms to one role
  --limit <n>            Comms feed length (default 20)
  --roster <path>        Roster YAML path
  --state-db <path>      ECC state store path (work_items)
  --db <path>            ecc2 database path (messages)
  --messages-db <path>   Alias for --db
  --json                 Emit JSON
`);
  process.exit(exitCode);
}

function assignOption(options, flag, value) {
  if (flag === '--db' || flag === '--messages-db') options.dbPath = value;
  else if (flag === '--limit') options.limit = value;
  else if (flag === '--role') options.role = value;
  else if (flag === '--roster') options.rosterPath = value;
  else if (flag === '--state-db') options.stateDbPath = value;
  else throw new Error(`Unknown argument: ${flag}`);
}

function parseArgs(argv) {
  const args = argv.slice(2);
  const parsed = {
    command: 'status',
    dbPath: null,
    help: false,
    json: false,
    limit: 20,
    role: null,
    rosterPath: null,
    stateDbPath: null
  };

  if (args[0] && !args[0].startsWith('-')) {
    parsed.command = args.shift();
  }

  for (let index = 0; index < args.length; index += 1) {
    const arg = args[index];
    if (arg === '--help' || arg === '-h') {
      parsed.help = true;
    } else if (arg === '--json') {
      parsed.json = true;
    } else if (VALUE_FLAGS.has(arg)) {
      const value = args[index + 1];
      if (!value || value.startsWith('--')) {
        throw new Error(`Missing value for ${arg}`);
      }
      assignOption(parsed, arg, value);
      index += 1;
    } else {
      throw new Error(`Unknown argument: ${arg}`);
    }
  }

  const limit = Number.parseInt(String(parsed.limit), 10);
  if (!Number.isInteger(limit) || limit < 1) {
    throw new Error('--limit expects a positive integer');
  }
  parsed.limit = limit;

  if (!['status', 'roster', 'comms'].includes(parsed.command)) {
    throw new Error(`Unknown command: ${parsed.command}`);
  }

  return parsed;
}

function formatRoster(snapshot) {
  const byParent = new Map();
  for (const role of snapshot.roles) {
    const key = role.reportsTo || '';
    if (!byParent.has(key)) byParent.set(key, []);
    byParent.get(key).push(role);
  }

  const lines = [];
  const visited = new Set();
  const format = (role, depth) => {
    const badges = [role.gate ? 'gate' : null, role.saturated ? 'SATURATED' : null].filter(Boolean).join(' ');
    return `${'  '.repeat(depth)}${role.id} — ${role.title}  [${role.inFlight}/${role.maxConcurrent}]${badges ? ' ' + badges : ''}`;
  };
  const walk = (parent, depth) => {
    for (const role of byParent.get(parent) || []) {
      if (visited.has(role.id)) continue;
      visited.add(role.id);
      lines.push(format(role, depth));
      walk(role.id, depth + 1);
    }
  };
  walk('', 0);

  // A hand-edited roster can leave a role pointing at a manager that does not
  // exist, which the tree walk never reaches. List it flat rather than dropping
  // it — a role missing from the output is worse than one shown out of place.
  for (const role of snapshot.roles) {
    if (!visited.has(role.id)) lines.push(format(role, 0));
  }
  return lines.join('\n');
}

function formatComms(snapshot) {
  if (!snapshot.comms.length) return 'No agent traffic yet.';
  return snapshot.comms
    .map(message => `${String(message.timestamp).slice(0, 19)}  ${message.from} -> ${message.to}  [${message.msgType}] ${message.summary}`)
    .join('\n');
}

function formatStatus(snapshot) {
  const byStatus = Object.entries(snapshot.workItems.byStatus)
    .map(([status, count]) => `${status}: ${count}`)
    .join(', ');
  return [
    `${snapshot.company.name} (gate: ${snapshot.company.gateOwner}, orchestrator: ${snapshot.company.orchestrator})`,
    '',
    formatRoster(snapshot),
    '',
    `Work items: ${snapshot.workItems.total}${byStatus ? ` — ${byStatus}` : ''}`,
    '',
    'Comms:',
    formatComms(snapshot)
  ].join('\n');
}

function filterSnapshot(snapshot, role) {
  if (!role) return snapshot;
  const items = snapshot.workItems.items.filter(item => item.role === role);
  const byStatus = {};
  for (const item of items) byStatus[item.status] = (byStatus[item.status] || 0) + 1;
  return {
    ...snapshot,
    workItems: { total: items.length, byStatus, items },
    comms: snapshot.comms.filter(message => message.from === role || message.to === role)
  };
}

async function main(argv = process.argv) {
  let options;
  try {
    options = parseArgs(argv);
  } catch (error) {
    console.error(`Error: ${error.message}`);
    showHelp(1);
    return 1;
  }

  if (options.help) {
    showHelp(0);
    return 0;
  }

  const repoRoot = path.join(__dirname, '..');
  const config = resolveControlPaneConfig({ repoRoot });
  const snapshot = filterSnapshot(
    await buildCompanySnapshot({
      repoRoot,
      rosterPath: options.rosterPath,
      stateDbPath: options.stateDbPath || config.stateDbPath,
      dbPath: options.dbPath || config.dbPath,
      commsLimit: options.limit
    }),
    options.role
  );

  if (!snapshot.enabled) {
    const message = `Agent company not configured (${snapshot.reason}): ${snapshot.rosterPath}`;
    if (options.json) console.log(JSON.stringify(snapshot, null, 2));
    else console.error(message);
    return 1;
  }

  if (options.json) {
    console.log(JSON.stringify(snapshot, null, 2));
    return 0;
  }

  if (options.command === 'roster') console.log(formatRoster(snapshot));
  else if (options.command === 'comms') console.log(formatComms(snapshot));
  else console.log(formatStatus(snapshot));
  return 0;
}

if (require.main === module) {
  main()
    .then(code => {
      process.exitCode = code;
    })
    .catch(error => {
      console.error(`Error: ${error.message}`);
      process.exitCode = 1;
    });
}

module.exports = {
  filterSnapshot,
  formatComms,
  formatRoster,
  formatStatus,
  main,
  parseArgs
};
