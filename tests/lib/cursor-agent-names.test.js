'use strict';

const assert = require('assert');
const path = require('path');
const { toCursorAgentFileName, toCursorAgentRelativePath } = require('../../scripts/lib/cursor-agent-names');

console.log('=== Testing cursor-agent-names.js ===\n');

let passed = 0;
let failed = 0;

function test(desc, fn) {
  try {
    fn();
    console.log(`  ✓ ${desc}`);
    passed++;
  } catch (e) {
    console.log(`  ✗ ${desc}: ${e.message}`);
    failed++;
  }
}

// toCursorAgentFileName
console.log('toCursorAgentFileName:');

test('returns falsy values unchanged (undefined)', () => {
  assert.strictEqual(toCursorAgentFileName(undefined), undefined);
});

test('returns falsy values unchanged (null)', () => {
  assert.strictEqual(toCursorAgentFileName(null), null);
});

test('returns falsy values unchanged (empty string)', () => {
  assert.strictEqual(toCursorAgentFileName(''), '');
});

test('returns name unchanged when already prefixed with ecc-', () => {
  assert.strictEqual(toCursorAgentFileName('ecc-my-agent.md'), 'ecc-my-agent.md');
});

test('adds ecc- prefix to a plain name', () => {
  assert.strictEqual(toCursorAgentFileName('my-agent'), 'ecc-my-agent');
});

test('adds ecc- prefix to a name with extension', () => {
  assert.strictEqual(toCursorAgentFileName('code-reviewer.md'), 'ecc-code-reviewer.md');
});

test('does not double-prefix a name already starting with ecc-', () => {
  assert.strictEqual(toCursorAgentFileName('ecc-planner.md'), 'ecc-planner.md');
});

// toCursorAgentRelativePath
console.log('\ntoCursorAgentRelativePath:');

test('returns falsy values unchanged (undefined)', () => {
  assert.strictEqual(toCursorAgentRelativePath(undefined), undefined);
});

test('returns empty string unchanged', () => {
  assert.strictEqual(toCursorAgentRelativePath(''), '');
});

test('adds ecc- prefix to a flat filename', () => {
  assert.strictEqual(toCursorAgentRelativePath('planner.md'), 'ecc-planner.md');
});

test('applies prefix to last segment of a Unix-style path', () => {
  const result = toCursorAgentRelativePath('agents/code-reviewer.md');
  assert.strictEqual(result, path.join('agents', 'ecc-code-reviewer.md'));
});

test('applies prefix to last segment of a nested path', () => {
  const result = toCursorAgentRelativePath('a/b/c/tdd-guide.md');
  assert.strictEqual(result, path.join('a', 'b', 'c', 'ecc-tdd-guide.md'));
});

test('does not prefix an already-prefixed filename in a path', () => {
  const result = toCursorAgentRelativePath('agents/ecc-planner.md');
  assert.strictEqual(result, path.join('agents', 'ecc-planner.md'));
});

test('handles Windows-style backslash separators', () => {
  const result = toCursorAgentRelativePath('agents\\code-reviewer.md');
  assert.strictEqual(result, path.join('agents', 'ecc-code-reviewer.md'));
});

test('handles consecutive separators gracefully', () => {
  const result = toCursorAgentRelativePath('agents//planner.md');
  assert.strictEqual(result, path.join('agents', 'ecc-planner.md'));
});

console.log(`\nResults: Passed: ${passed}, Failed: ${failed}`);
process.exit(failed > 0 ? 1 : 0);
