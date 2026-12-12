#!/usr/bin/env node
// After a Python file is edited: format it, then lint it. Exit 2 feeds errors back to the agent.
import { existsSync } from 'node:fs';
import { relative } from 'node:path';
import { input, python, root, run } from './lib.mjs';

const file = input.tool_input?.file_path;
if (!python || !file?.endsWith('.py') || !existsSync(file) || relative(root, file).startsWith('..')) process.exit(0);

run(python, ['-m', 'ruff', 'format', '-q', file]);
const problems = run(python, ['-m', 'ruff', 'check', '-q', '--fix', file]);
if (problems) {
  process.stderr.write(`Lint failed for ${relative(root, file)}:\n\n${problems}\n`);
  process.exit(2);
}
