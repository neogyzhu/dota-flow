import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

export const root = process.env.CLAUDE_PROJECT_DIR ?? process.cwd();
export const input = JSON.parse(readFileSync(0, 'utf8'));

// The virtual environment lives in a different place on Windows.
export const python = [join(root, '.venv/bin/python'), join(root, '.venv/Scripts/python.exe')].find(existsSync);

export function run(cmd, args) {
  try {
    execFileSync(cmd, args, { cwd: root, stdio: 'pipe', encoding: 'utf8' });
    return null;
  } catch (err) {
    return `${err.stdout ?? ''}${err.stderr ?? ''}`.trim() || String(err);
  }
}
