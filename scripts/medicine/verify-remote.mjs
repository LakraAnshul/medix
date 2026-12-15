#!/usr/bin/env node
/**
 * Remote verification of the Phase 1 medicine master data (migration 021 + import).
 *
 *   node scripts/medicine/verify-remote.mjs --pre    before import: schema present, tables empty
 *   node scripts/medicine/verify-remote.mjs          after import: row counts = manifest, RLS/grants, role behaviour
 *
 * Read-only. Behavioural role checks run inside a transaction that is always rolled back,
 * using `set local role anon|authenticated` so Postgres grants and RLS are evaluated exactly
 * as they are for PostgREST requests. A REST probe with the publishable (anon) key confirms
 * the same from outside. Every line is also written to medicine-data/logs/verify_remote.log.
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import {env, projectRoot, scrub} from '../lib/env.mjs';
import {connect} from '../lib/pg.mjs';

const PRE = process.argv.includes('--pre');
const MIGRATION = '021_medicine_master_data.sql';
const CURATED = ['data_sources', 'medicines', 'medicine_ingredients', 'medicine_products', 'medicine_prices', 'ingredient_aliases'];
const PRIVATE = ['source_records', 'source_record_links'];
const TABLES = [...CURATED, ...PRIVATE];
const VIEW = 'medicine_master_view';

const logPath = path.join(projectRoot, 'medicine-data', 'logs', 'verify_remote.log');
fs.mkdirSync(path.dirname(logPath), {recursive: true});
fs.writeFileSync(logPath, '');
const out = (s = '') => {
  console.log(s);
  fs.appendFileSync(logPath, `${s}\n`);
};

let passed = 0;
const failures = [];
function check(ok, label, detail = '') {
  if (ok) passed += 1;
  else failures.push(label);
  out(`  ${ok ? 'PASS' : 'FAIL'}  ${label}${detail ? `  — ${detail}` : ''}`);
}
const section = (t) => out(`\n${t}\n${'-'.repeat(t.length)}`);

const manifest = JSON.parse(fs.readFileSync(path.join(projectRoot, 'medicine-data', 'processed', 'manifest.json'), 'utf8'));
const expected = Object.fromEntries(
  manifest.outputs.filter((o) => o.kind === 'csv').map((o) => [o.file.replace(/\.csv$/, ''), o.rows]),
);

/** Runs fn inside a savepoint; returns {ok, value} or {ok:false, code, message}. */
async function attempt(db, fn) {
  await db.query('savepoint probe');
  try {
    const value = await fn();
    await db.query('release savepoint probe');
    return {ok: true, value};
  } catch (e) {
    await db.query('rollback to savepoint probe');
    return {ok: false, code: e.code, message: e.message};
  }
}

async function counts(db) {
  const result = {};
  for (const t of [...TABLES, VIEW]) {
    const {rows} = await db.query(`select count(*)::int as n from public.${t}`);
    result[t] = rows[0].n;
  }
  return result;
}

async function main() {
  out(`medicine remote verification (${PRE ? 'pre-import' : 'post-import'})  dataset_version=${manifest.dataset_version}`);
  const db = await connect({applicationName: 'medix-medicine-verify'});
  try {
    // ------------------------------------------------------------- migration
    section('1. Migration 021 applied and unchanged');
    const disk = fs.readFileSync(path.join(projectRoot, 'supabase', 'migrations', MIGRATION), 'utf8');
    const diskSum = crypto.createHash('sha256').update(disk, 'utf8').digest('hex');
    const {rows: led} = await db.query('select filename, checksum from public.schema_migrations order by filename');
    const rec = led.find((r) => r.filename === MIGRATION);
    check(Boolean(rec), `${MIGRATION} recorded in schema_migrations`);
    check(rec?.checksum === diskSum, `${MIGRATION} ledger checksum equals file on disk`, `${diskSum.slice(0, 16)}…`);
    check(led.length === 21, `ledger holds 21 migrations (001–021)`, `found ${led.length}`);

    // ------------------------------------------------------------- structure
    section('2. Tables and view exist');
    const {rows: rels} = await db.query(
      `select c.relname, c.relkind, c.relrowsecurity, c.relforcerowsecurity, c.reloptions
         from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'public' and c.relname = any($1)`,
      [[...TABLES, VIEW]],
    );
    const rel = new Map(rels.map((r) => [r.relname, r]));
    for (const t of TABLES) check(rel.get(t)?.relkind === 'r', `public.${t} is a table`);
    check(rel.get(VIEW)?.relkind === 'v', `public.${VIEW} is a view`);
    check(
      (rel.get(VIEW)?.reloptions ?? []).some((o) => /^security_invoker=(true|on|1)$/i.test(o)),
      `${VIEW} is security_invoker`,
      JSON.stringify(rel.get(VIEW)?.reloptions),
    );

    section('3. RLS enabled on every medicine table');
    for (const t of TABLES) check(rel.get(t)?.relrowsecurity === true, `RLS enabled on ${t}`);

    section('4. Policies: one SELECT-to-authenticated policy per curated table, none on private tables');
    const {rows: pol} = await db.query(
      `select tablename, policyname, cmd, roles::text[] as roles, qual
         from pg_policies where schemaname = 'public' and tablename = any($1)`,
      [TABLES],
    );
    for (const t of CURATED) {
      const p = pol.filter((x) => x.tablename === t);
      check(
        p.length === 1 && p[0].cmd === 'SELECT' && p[0].roles.length === 1 && p[0].roles[0] === 'authenticated',
        `${t}: exactly one SELECT policy, TO authenticated`,
        JSON.stringify(p.map((x) => `${x.cmd}:${x.roles.join('|')}`)),
      );
    }
    for (const t of PRIVATE) {
      const p = pol.filter((x) => x.tablename === t);
      check(p.length === 0, `${t}: no policies (deny-all to app roles)`, `found ${p.length}`);
    }

    section('5. Grants for anon / authenticated');
    const {rows: gr} = await db.query(
      `select table_name, grantee, privilege_type from information_schema.role_table_grants
        where table_schema = 'public' and grantee in ('anon','authenticated') and table_name = any($1)`,
      [[...TABLES, VIEW]],
    );
    const privs = (role, t) => gr.filter((g) => g.grantee === role && g.table_name === t).map((g) => g.privilege_type).sort();
    for (const t of [...TABLES, VIEW]) check(privs('anon', t).length === 0, `anon has no privilege on ${t}`, privs('anon', t).join(','));
    for (const t of [...CURATED, VIEW]) {
      const p = privs('authenticated', t);
      check(p.length === 1 && p[0] === 'SELECT', `authenticated has SELECT only on ${t}`, p.join(','));
    }
    for (const t of PRIVATE) check(privs('authenticated', t).length === 0, `authenticated has no privilege on ${t}`, privs('authenticated', t).join(','));

    // ---------------------------------------------------------------- counts
    section(PRE ? '6. Medicine tables are empty (pre-import)' : '6. Row counts equal the validated manifest');
    const n = await counts(db);
    for (const t of [...TABLES, VIEW]) {
      const want = PRE ? 0 : expected[t];
      check(n[t] === want, `${t}: ${n[t]} rows`, `expected ${want}`);
    }

    if (!PRE) {
      section('7. Dataset identity');
      const {rows: dv} = await db.query(
        `select (select array_agg(distinct dataset_version) from public.data_sources) as ds,
                (select array_agg(distinct last_dataset_version) from public.medicines) as med,
                (select array_agg(distinct last_dataset_version) from public.medicine_prices) as pr,
                (select array_agg(distinct last_dataset_version) from public.medicine_products) as prod`,
      );
      for (const [k, v] of Object.entries(dv[0])) {
        check(v?.length === 1 && v[0] === manifest.dataset_version, `${k} dataset_version = ${manifest.dataset_version}`, JSON.stringify(v));
      }
      const {rows: src} = await db.query('select source_code, file_sha256, record_count, source_role from public.data_sources order by source_code');
      for (const s of manifest.sources) {
        const r = src.find((x) => x.source_code === s.source_code);
        check(r?.file_sha256 === s.sha256, `${s.source_code} file_sha256 matches manifest`, r ? `role=${r.source_role}` : 'missing');
      }
      const {rows: per} = await db.query(
        `select ds.source_code, count(*)::int as n from public.source_records sr join public.data_sources ds on ds.id = sr.source_id group by 1`,
      );
      for (const s of manifest.sources) {
        const got = per.find((x) => x.source_code === s.source_code)?.n;
        check(got === s.records, `source_records for ${s.source_code}: ${got}`, `expected ${s.records}`);
      }
      const {rows: para} = await db.query(
        `select price, price_type, price_basis, price_unit, source_order_number, source_date::text, source_page
           from public.medicine_master_view where canonical_key = 'paracetamol|650|mg|tablet' and price_type = 'nppa_ceiling_price'
            and source_code = 'nppa_ceiling'`,
      );
      check(
        para.length === 1 && Number(para[0].price) === 2.01 && para[0].source_order_number === '1547(E)' && para[0].source_date === '2024-03-26',
        '§36 spot check: Paracetamol 650 mg ceiling = 2.01 per tablet, SO 1547(E), 2024-03-26',
        JSON.stringify(para),
      );
    }

    // ------------------------------------------------------------- behaviour
    section(`${PRE ? 7 : 8}. Role behaviour inside a rolled-back transaction`);
    await db.query('begin');
    try {
      await db.query('set local role anon');
      for (const t of [...TABLES, VIEW]) {
        const r = await attempt(db, () => db.query(`select 1 from public.${t} limit 1`));
        check(!r.ok && r.code === '42501', `anon SELECT ${t} denied`, r.ok ? 'ALLOWED' : r.code);
      }
      await db.query('reset role');

      await db.query(
        `select set_config('request.jwt.claims', $1, true)`,
        [JSON.stringify({sub: '00000000-0000-4000-8000-000000000001', role: 'authenticated'})],
      );
      await db.query('set local role authenticated');
      for (const t of [...CURATED, VIEW]) {
        const r = await attempt(db, () => db.query(`select count(*)::int as n from public.${t}`));
        const want = PRE ? 0 : expected[t];
        check(r.ok && r.value.rows[0].n === want, `authenticated SELECT ${t} returns all ${want} rows`, r.ok ? String(r.value.rows[0].n) : r.code);
      }
      for (const t of PRIVATE) {
        const r = await attempt(db, () => db.query(`select 1 from public.${t} limit 1`));
        check(!r.ok && r.code === '42501', `authenticated SELECT ${t} denied`, r.ok ? 'ALLOWED' : r.code);
      }
      const writes = [
        ['INSERT medicines', `insert into public.medicines (canonical_key, representative_strict_key, canonical_name, normalized_name, dosage_form, product_category, last_dataset_version) values ('x','x','x','x','tablet','medicine','x')`],
        ['UPDATE medicine_prices', `update public.medicine_prices set price = 0`],
        ['DELETE medicine_products', `delete from public.medicine_products`],
        ['INSERT source_records', `insert into public.source_records (source_id, source_row, raw_record, record_hash, extraction_method, extraction_status, normalization_status, validation_status, extracted_at) values (gen_random_uuid(), 1, '{}', 'x', 'csv', 'extracted', 'normalized', 'valid', now())`],
        ['UPDATE data_sources', `update public.data_sources set is_current = false`],
      ];
      for (const [label, sql] of writes) {
        const r = await attempt(db, () => db.query(sql));
        check(!r.ok && r.code === '42501', `authenticated ${label} denied`, r.ok ? `ALLOWED (${r.value.rowCount} rows)` : r.code);
      }
    } finally {
      await db.query('rollback');
    }
  } finally {
    await db.end().catch(() => {});
  }

  // ------------------------------------------------------------------ REST
  section(`${PRE ? 8 : 9}. REST probe with the publishable (anon) key`);
  const url = env('SUPABASE_URL', {required: true});
  const key = env('SUPABASE_PUBLISHABLE_KEY', {required: true});
  for (const t of ['source_records', 'source_record_links', 'medicines', 'medicine_prices', VIEW]) {
    try {
      const res = await fetch(`${url}/rest/v1/${t}?select=*&limit=1`, {headers: {apikey: key, Accept: 'application/json'}});
      const body = await res.text();
      let rows = null;
      try {
        const j = JSON.parse(body);
        if (Array.isArray(j)) rows = j.length;
      } catch {
        /* non-JSON */
      }
      check(!res.ok && rows === null, `anon REST GET /${t} refused`, `HTTP ${res.status}${rows !== null ? `, ${rows} row(s) returned` : ''}`);
    } catch (e) {
      check(false, `anon REST GET /${t} refused`, `request error: ${scrub(String(e.message))}`);
    }
  }

  out(`\n${'='.repeat(60)}\n  ${passed} passed, ${failures.length} failed`);
  for (const f of failures) out(`   - ${f}`);
  out('='.repeat(60));
  if (failures.length) process.exitCode = 1;
}

main().catch((e) => {
  out(`verification aborted: ${scrub(String(e?.message ?? e))}`);
  process.exitCode = 1;
});
