#!/usr/bin/env node
/**
 * Launcher for the Phase 1 medicine-data pipeline (works from cmd, PowerShell and POSIX shells).
 *
 *   node scripts/medicine/run.mjs <stage> [args...]
 *
 * Stages are forwarded to `medicine-data/run.py` using the project-local venv python
 * (never the system python). `setup` creates the venv from the pinned requirements.
 * `test` runs pytest and the node tests and fails if either fails.
 * The child's exit code is propagated unchanged (0 ok, 1 validation, 2 usage/source, 3 partial ingest).
 */
import {spawnSync} from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const dataDir = path.join(repoRoot, 'medicine-data');

export function venvPython(platform = process.platform, root = dataDir) {
  return platform === 'win32'
    ? path.join(root, '.venv', 'Scripts', 'python.exe')
    : path.join(root, '.venv', 'bin', 'python');
}

/** Interpreter candidates for `setup`, first hit wins (plan §2.2). */
export function interpreterCandidates(envVars = process.env) {
  const out = [];
  if (envVars.MEDICINE_PYTHON) out.push([envVars.MEDICINE_PYTHON, []]);
  out.push(['py', ['-3.12']]);
  out.push(['python3.12', []]);
  if (envVars.LOCALAPPDATA) {
    out.push([path.join(envVars.LOCALAPPDATA, 'Programs', 'Python', 'Python312', 'python.exe'), []]);
  }
  return out;
}

export function resolveInterpreter(spawn = spawnSync, envVars = process.env) {
  for (const [cmd, args] of interpreterCandidates(envVars)) {
    const r = spawn(cmd, [...args, '-c', 'import sys; print(sys.version_info[:2] == (3, 12)); print(sys.executable)'],
      {shell: false, timeout: 15000, encoding: 'utf8'});
    if (r.status === 0 && typeof r.stdout === 'string' && r.stdout.trim().startsWith('True')) {
      return {cmd, args, executable: r.stdout.trim().split(/\r?\n/)[1]};
    }
  }
  return null;
}

function run(cmd, args, opts = {}) {
  const r = spawnSync(cmd, args, {stdio: 'inherit', shell: false, cwd: repoRoot, ...opts});
  if (r.error) {
    console.error(`failed to start ${cmd}: ${r.error.message}`);
    return 2;
  }
  return r.status ?? 1;
}

function setup() {
  const py = venvPython();
  if (!fs.existsSync(py)) {
    const it = resolveInterpreter();
    if (!it) {
      console.error('Python 3.12 not found; set MEDICINE_PYTHON');
      return 2;
    }
    console.log(`using interpreter: ${it.executable}`);
    const c = run(it.cmd, [...it.args, '-m', 'venv', path.join(dataDir, '.venv')], {timeout: 300000});
    if (c !== 0) return c;
  }
  return run(py, ['-m', 'pip', 'install', '--no-input', '--disable-pip-version-check', '-r',
    path.join(dataDir, 'requirements.txt')], {timeout: 1800000});
}

function main(argv) {
  const [stage, ...rest] = argv;
  if (!stage) {
    console.error('usage: node scripts/medicine/run.mjs <setup|ingest|normalize|build|validate|export-sql|report|verify|pipeline|test> [args]');
    return 2;
  }
  if (stage === 'setup') return setup();
  const py = venvPython();
  if (!fs.existsSync(py)) {
    console.error('medicine-data/.venv is missing: run npm run medicine:setup');
    return 1;
  }
  if (stage === 'test') {
    const a = run(py, ['-m', 'pytest', path.join('medicine-data', 'tests'), '-q', '-c',
      path.join('medicine-data', 'pytest.ini'), ...rest], {timeout: 1800000});
    const b = run(process.execPath, ['--test', 'medicine-data/tests/node/*.test.mjs'], {timeout: 300000});
    return a !== 0 ? a : b;
  }
  return run(py, [path.join('medicine-data', 'run.py'), stage, ...rest]);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exit(main(process.argv.slice(2)));
}
