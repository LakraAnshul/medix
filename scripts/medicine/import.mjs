#!/usr/bin/env node
/**
 * Server-side import of the medicine master data (plan §16).
 *
 *   node scripts/medicine/import.mjs [--dry-run]          (default) verify + print counts, never connects
 *   node scripts/medicine/import.mjs --apply --confirm-remote-import=<dataset_version>
 *
 * --dry-run: checks processed/manifest.json (the commit marker), verifies the SHA-256 of every listed
 *   file including the import SQL, prints per-table row counts and the target it WOULD use. It does not
 *   require DATABASE_URL and never opens a connection.
 * --apply: runs the hash-verified SQL file statement by statement (splitImportSql) on ONE connection.
 *   The file's own `begin;` ... `commit;` wrap every statement, so the import stays a single atomic
 *   transaction; a dropped connection or any error rolls everything back. Sending the 37 MB file as one
 *   simple-query message was reset by the Supabase pooler (ECONNRESET), hence the split. The split is
 *   checked to be lossless (pieces re-join to the exact file text) before anything is sent.
 *   `set statement_timeout = '15min'` is issued first; logs go through scrub().
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');

export function sha256File(p) {
  return crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
}

/** Same consumer check as pipeline/io_utils.verify_processed (plan §2.3a). */
export function verifyProcessed(processedDir) {
  const mpath = path.join(processedDir, 'manifest.json');
  if (!fs.existsSync(mpath)) throw new Error(`processed_incomplete: ${mpath} missing`);
  let manifest;
  try {
    manifest = JSON.parse(fs.readFileSync(mpath, 'utf8'));
  } catch (e) {
    throw new Error(`processed_incomplete: manifest unreadable (${e.message})`);
  }
  const bad = [];
  for (const out of manifest.outputs ?? []) {
    const p = path.join(processedDir, out.file);
    if (!fs.existsSync(p)) bad.push(`${out.file} (missing)`);
    else if (sha256File(p) !== out.sha256) bad.push(`${out.file} (sha256 mismatch)`);
  }
  if (bad.length) throw new Error(`processed_incomplete: ${bad.join(', ')}`);
  return manifest;
}

/** A line that starts a top-level statement in the generated import SQL (export_sql.py). */
const STATEMENT_START = /^(begin;|commit;|set local |insert into public\.|delete from public\.|update public\.)/;

/**
 * Splits the generated import SQL into its top-level statements without parsing values.
 * Data rows always start with "(" and continuation lines with whitespace, so a statement can only
 * begin on a line matching STATEMENT_START, and only after the previous statement ended with ";".
 * Throws if the split is not lossless or the transaction wrapper is missing.
 */
export function splitImportSql(text) {
  const lines = text.split('\n');
  const statements = [];
  let current = [];
  const flush = () => {
    if (current.length) statements.push(current.join('\n'));
    current = [];
  };
  for (const line of lines) {
    const prev = current.length ? current[current.length - 1].trimEnd() : '';
    const isComment = current.length === 0 && line.startsWith('--');
    if (STATEMENT_START.test(line) && (current.length === 0 || prev.endsWith(';') || current.every((l) => l.startsWith('--')))) {
      flush();
    }
    current.push(line);
    if (isComment) flush();
  }
  flush();
  if (statements.join('\n') !== text) throw new Error('import SQL split is not lossless');
  const sql = statements.filter((s) => !s.startsWith('--') && s.trim() !== '');
  if (sql[0]?.trim() !== 'begin;' || sql[sql.length - 1]?.trim() !== 'commit;') {
    throw new Error('import SQL must start with begin; and end with commit;');
  }
  for (const s of sql) {
    if (!s.trimEnd().endsWith(';')) throw new Error(`unterminated statement: ${s.slice(0, 60)}`);
  }
  return sql;
}

export function parseArgs(argv) {
  const a = {apply: false, dryRun: true, confirm: null, processed: path.join(repoRoot, 'medicine-data', 'processed')};
  for (const x of argv) {
    if (x === '--apply') {
      a.apply = true;
      a.dryRun = false;
    } else if (x === '--dry-run') a.dryRun = true;
    else if (x.startsWith('--confirm-remote-import=')) a.confirm = x.split('=')[1];
    else if (x.startsWith('--processed=')) a.processed = path.resolve(x.split('=')[1]);
  }
  return a;
}

async function targetLabel() {
  const raw = process.env.DATABASE_URL;
  if (!raw) {
    try {
      const {env, redactDatabaseUrl} = await import('../lib/env.mjs');
      const v = env('DATABASE_URL');
      return v ? redactDatabaseUrl(v) : '(not configured)';
    } catch {
      return '(not configured)';
    }
  }
  const {redactDatabaseUrl} = await import('../lib/env.mjs');
  return redactDatabaseUrl(raw);
}

export async function main(argv, {connect = null, log = console.log, err = console.error} = {}) {
  const args = parseArgs(argv);
  let manifest;
  try {
    manifest = verifyProcessed(args.processed);
  } catch (e) {
    err(e.message);
    return 1;
  }
  const sqlOut = (manifest.outputs ?? []).find((o) => o.kind === 'sql');
  if (!sqlOut) {
    err('processed_incomplete: no import SQL listed in manifest');
    return 1;
  }
  log(`dataset_version : ${manifest.dataset_version}`);
  log(`pipeline_version: ${manifest.pipeline_version}`);
  for (const o of manifest.outputs) {
    if (o.kind === 'csv') log(`  ${o.file.padEnd(28)} rows=${o.rows}`);
  }
  log(`  import SQL: ${sqlOut.file} sha256=${sqlOut.sha256.slice(0, 16)}… (verified)`);
  if (!args.apply) {
    log(`target: ${await targetLabel()}`);
    log('dry-run only: no connection opened, nothing applied.');
    return 0;
  }
  if (args.confirm !== manifest.dataset_version) {
    err(`--apply requires --confirm-remote-import=${manifest.dataset_version}`);
    return 1;
  }
  const {scrub} = await import('../lib/env.mjs');
  let statements;
  try {
    statements = splitImportSql(fs.readFileSync(path.join(args.processed, sqlOut.file), 'utf8'));
  } catch (e) {
    err(`import SQL rejected: ${e.message}`);
    return 1;
  }
  log(`  import SQL split into ${statements.length} statements (lossless; begin/commit wrapper present)`);
  const doConnect = connect ?? (await import('../lib/pg.mjs')).connect;
  let client;
  try {
    client = await doConnect({applicationName: 'medix-medicine-import'});
    // A socket error must fail this run cleanly instead of crashing the process.
    client.on?.('error', (e) => err(`connection error: ${scrub(String(e?.message ?? e))}`));
    await client.query("set statement_timeout = '15min'");
    for (let i = 0; i < statements.length; i += 1) {
      const s = statements[i];
      const head = s.split('\n').find((l) => !l.startsWith('--'))?.slice(0, 60) ?? '';
      const started = Date.now();
      const res = await client.query(s);
      const rows = typeof res?.rowCount === 'number' ? ` rows=${res.rowCount}` : '';
      log(`  [${i + 1}/${statements.length}] ${head.trim()}${rows} (${Date.now() - started} ms)`);
    }
    log('import applied.');
    return 0;
  } catch (e) {
    try {
      await client?.query('rollback');
    } catch {
      /* no open transaction */
    }
    err(`import failed: ${scrub(String(e?.message ?? e))}`);
    return 1;
  } finally {
    await client?.end?.();
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).then((code) => process.exit(code));
}
