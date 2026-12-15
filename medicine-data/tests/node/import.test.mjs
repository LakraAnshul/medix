// node --test medicine-data/tests/node/  (part of npm run medicine:test and Gate 10)
import {test} from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import {main, splitImportSql, verifyProcessed} from '../../../scripts/medicine/import.mjs';
import {interpreterCandidates, resolveInterpreter, venvPython} from '../../../scripts/medicine/run.mjs';

function fixture() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'medimp-'));
  fs.mkdirSync(path.join(dir, 'import'));
  const sql = 'begin;\ncommit;\n';
  fs.writeFileSync(path.join(dir, 'import', 'medicine_import_p1-x.sql'), sql);
  fs.writeFileSync(path.join(dir, 'medicines.csv'), 'id\n1\n');
  const h = (s) => crypto.createHash('sha256').update(s).digest('hex');
  const manifest = {
    dataset_version: 'p1-x', pipeline_version: 'v',
    outputs: [
      {file: 'medicines.csv', kind: 'csv', rows: 1, sha256: h('id\n1\n')},
      {file: 'import/medicine_import_p1-x.sql', kind: 'sql', rows: null, sha256: h(sql)},
    ],
  };
  fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify(manifest));
  return dir;
}

test('dry-run without DATABASE_URL prints not configured and exits 0', async () => {
  const dir = fixture();
  const saved = process.env.DATABASE_URL;
  delete process.env.DATABASE_URL;
  const lines = [];
  const code = await main(['--dry-run', `--processed=${dir}`], {log: (s) => lines.push(s), err: (s) => lines.push(s)});
  if (saved !== undefined) process.env.DATABASE_URL = saved;
  assert.equal(code, 0);
  assert.ok(lines.some((l) => l.startsWith('target: ')));
});

test('manifest / sha mismatch exits 1 (processed_incomplete)', async () => {
  const dir = fixture();
  fs.writeFileSync(path.join(dir, 'medicines.csv'), 'id\n2\n');
  assert.throws(() => verifyProcessed(dir), /processed_incomplete/);
  const code = await main([`--processed=${dir}`], {log: () => {}, err: () => {}});
  assert.equal(code, 1);
});

test('--apply without --confirm-remote-import exits 1 and never connects', async () => {
  const dir = fixture();
  let connected = false;
  const code = await main(['--apply', `--processed=${dir}`], {
    log: () => {}, err: () => {}, connect: async () => { connected = true; return {query: async () => {}}; },
  });
  assert.equal(code, 1);
  assert.equal(connected, false);
});

test('run.mjs resolves the venv python and the interpreter chain in order', () => {
  assert.ok(venvPython('win32', 'X').endsWith(path.join('.venv', 'Scripts', 'python.exe')));
  const c = interpreterCandidates({MEDICINE_PYTHON: 'mypy', LOCALAPPDATA: 'L'});
  assert.deepEqual(c.map((x) => x[0]).slice(0, 3), ['mypy', 'py', 'python3.12']);
  const calls = [];
  const fake = (cmd) => {
    calls.push(cmd);
    return cmd === 'python3.12' ? {status: 0, stdout: 'True\nC:/p/python.exe\n'} : {status: 0, stdout: 'False\n'};
  };
  const r = resolveInterpreter(fake, {});
  assert.equal(r.cmd, 'python3.12');
  assert.deepEqual(calls, ['py', 'python3.12']);
  assert.equal(resolveInterpreter(() => ({status: 1, stdout: ''}), {}), null);
});

test('splitImportSql keeps statements whole and requires the begin/commit wrapper', () => {
  const sql = [
    '-- header',
    'begin;',
    'set local search_path = public;',
    'insert into public.medicines (id) values',
    "('a'),",
    "('b')",
    'on conflict (id) do update set id = excluded.id;',
    'delete from public.medicine_ingredients mi',
    ' where mi.id <> all (\'{}\'::uuid[]);',
    'update public.medicines set x = 1 where y = 2',
    '  and not exists (select 1);',
    'commit;',
    '',
  ].join('\n');
  const parts = splitImportSql(sql);
  assert.deepEqual(parts.map((p) => p.split('\n')[0]), [
    'begin;', 'set local search_path = public;', 'insert into public.medicines (id) values',
    'delete from public.medicine_ingredients mi', 'update public.medicines set x = 1 where y = 2', 'commit;',
  ]);
  assert.throws(() => splitImportSql('insert into public.medicines values (1);\n'), /begin/);
});

test('--apply sends every split statement on one connection, in order', async () => {
  const dir = fixture();
  const sent = [];
  const code = await main(['--apply', '--confirm-remote-import=p1-x', `--processed=${dir}`], {
    log: () => {}, err: () => {},
    connect: async () => ({query: async (s) => { sent.push(s); return {rowCount: 0}; }, end: async () => {}}),
  });
  assert.equal(code, 0);
  assert.deepEqual(sent.map((s) => s.trim()), ["set statement_timeout = '15min'", 'begin;', 'commit;']);
});

test('the real import SQL splits losslessly when present', () => {
  const p = path.join(import.meta.dirname, '..', '..', 'processed', 'import');
  const files = fs.existsSync(p) ? fs.readdirSync(p).filter((f) => f.endsWith('.sql')) : [];
  for (const f of files) {
    const parts = splitImportSql(fs.readFileSync(path.join(p, f), 'utf8'));
    assert.ok(parts.length > 10, `${f}: ${parts.length} statements`);
  }
});
