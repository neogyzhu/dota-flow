#!/usr/bin/env node
// Before the agent finishes with uncommitted changes, run the full check. On failure, exit 2 so it
// keeps working. Gives up after MAX_BLOCKS failures in a row so a stuck agent hands back to a human.
import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { input, python, root, run } from './lib.mjs';

const MAX_BLOCKS = 3;
const say = (systemMessage) => {
  console.log(JSON.stringify({ systemMessage }));
  process.exit(0);
};

if (!execFileSync('git', ['status', '--porcelain'], { cwd: root, encoding: 'utf8' }).trim()) process.exit(0);
if (!python) say('Checks were skipped: no .venv. Run ./dev setup (Mac) or setup.bat (Windows).');

const dir = join(root, '.claude', '.state');
const counter = join(dir, `stop-${String(input.session_id ?? 'unknown').replace(/[^\w-]/g, '')}.count`);
const failure = run(python, ['scripts/check.py']);
if (!failure) {
  rmSync(counter, { force: true });
  process.exit(0);
}

let blocks = 0;
try {
  blocks = Number(readFileSync(counter, 'utf8')) || 0;
} catch {
  // First failure in this session.
}
if (blocks >= MAX_BLOCKS) {
  rmSync(counter, { force: true });
  say(`./dev check still fails after ${MAX_BLOCKS} attempts; stopping so a human can look.`);
}
mkdirSync(dir, { recursive: true });
writeFileSync(counter, String(blocks + 1));
process.stderr.write(`./dev check failed. Fix this before finishing:\n\n${failure.split('\n').slice(-80).join('\n')}\n`);
process.exit(2);
