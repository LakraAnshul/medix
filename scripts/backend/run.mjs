#!/usr/bin/env node
/**
 * Launcher for the Medicine Recommendation API (works from cmd, PowerShell and POSIX shells).
 *
 *   node scripts/backend/run.mjs setup       create backend/.venv and install pinned requirements
 *   node scripts/backend/run.mjs dev         uvicorn with reload on http://172.16.115.63:3000
 *   node scripts/backend/run.mjs start       uvicorn without reload
 *   node scripts/backend/run.mjs test        offline pytest suite (in-memory data, no network)
 *   node scripts/backend/run.mjs test:live   also runs the tests that call the real Supabase project and LLMs
 *
 * Always uses the project-local venv, never the system Python.
 */
import {spawnSync} from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import {fileURLToPath} from 'node:url';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const backendDir = path.join(repoRoot, 'backend');
const venvPython =
  process.platform === 'win32'
    ? path.join(backendDir, '.venv', 'Scripts', 'python.exe')
    : path.join(backendDir, '.venv', 'bin', 'python');

function run(cmd, args, opts = {}) {
  const r = spawnSync(cmd, args, {stdio: 'inherit', shell: false, cwd: backendDir, ...opts});
  if (r.error) {
    console.error(`failed to start ${cmd}: ${r.error.message}`);
    return 2;
  }
  return r.status ?? 1;
}

function findPython() {
  const candidates = [];
  if (process.env.BACKEND_PYTHON) candidates.push([process.env.BACKEND_PYTHON, []]);
  candidates.push(['py', ['-3.12']], ['python3.12', []], ['python3', []], ['python', []]);
  for (const [cmd, args] of candidates) {
    const r = spawnSync(cmd, [...args, '-c', 'import sys; print(sys.version_info[:2] >= (3, 11))'], {
      encoding: 'utf8',
      timeout: 15000,
    });
    if (r.status === 0 && r.stdout.trim() === 'True') return [cmd, args];
  }
  return null;
}

function setup() {
  if (!fs.existsSync(venvPython)) {
    const found = findPython();
    if (!found) {
      console.error('Python 3.11+ not found. Install it, or set BACKEND_PYTHON to its path.');
      return 2;
    }
    const code = run(found[0], [...found[1], '-m', 'venv', path.join(backendDir, '.venv')]);
    if (code !== 0) return code;
  }
  return run(venvPython, [
    '-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '-r', 'requirements-dev.txt',
  ]);
}

function main([stage, ...rest]) {
  if (!stage) {
    console.error('usage: node scripts/backend/run.mjs <setup|dev|start|test|test:live>');
    return 2;
  }
  if (stage === 'setup') return setup();
  if (!fs.existsSync(venvPython)) {
    console.error('backend/.venv is missing: run `npm run backend:setup` first');
    return 1;
  }
  const uvicorn = ['-m', 'uvicorn', 'app.main:create_app', '--factory', '--host', '127.0.0.1', '--port', '8000'];
  switch (stage) {
    case 'dev':
      return run(venvPython, [...uvicorn, '--reload', '--reload-dir', 'app', ...rest]);
    case 'start':
      return run(venvPython, [...uvicorn, ...rest]);
    case 'test':
      return run(venvPython, ['-m', 'pytest', ...rest]);
    case 'test:live':
      return run(venvPython, ['-m', 'pytest', '--live', ...rest]);
    default:
      console.error(`unknown stage: ${stage}`);
      return 2;
  }
}

process.exit(main(process.argv.slice(2)));
