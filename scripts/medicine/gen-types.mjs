#!/usr/bin/env node
/**
 * Generates src/lib/medicine.types.ts from the LIVE database schema (read-only introspection).
 *
 *   node scripts/medicine/gen-types.mjs            write the file
 *   node scripts/medicine/gen-types.mjs --check    exit 1 if the file differs from the live schema
 *
 * The rest of src/lib/database.types.ts is hand-maintained (see its header); only the Phase 1
 * medicine tables are generated, because they are wide and owned by migration 021. Only objects
 * that app roles can read are emitted: source_records / source_record_links are private
 * (no grants to anon/authenticated) and are deliberately absent from the client types.
 * Output is deterministic (ordinal column order, no timestamps) so --check is meaningful.
 */
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import {projectRoot, scrub} from '../lib/env.mjs';
import {connect} from '../lib/pg.mjs';

const TABLES = [
  ['data_sources', 'DataSource'],
  ['medicines', 'Medicine'],
  ['medicine_ingredients', 'MedicineIngredient'],
  ['medicine_products', 'MedicineProduct'],
  ['medicine_prices', 'MedicinePrice'],
  ['ingredient_aliases', 'IngredientAlias'],
];
const VIEWS = [['medicine_master_view', 'MedicineMasterView']];
const OUT = path.join(projectRoot, 'src', 'lib', 'medicine.types.ts');

function tsType(udt, dataType) {
  const base = udt.replace(/^_/, '');
  const scalar = {
    uuid: 'string', text: 'string', varchar: 'string', bpchar: 'string', date: 'string',
    timestamptz: 'string', timestamp: 'string', int2: 'number', int4: 'number', int8: 'number',
    numeric: 'number', float4: 'number', float8: 'number', bool: 'boolean', jsonb: 'Json', json: 'Json',
  }[base];
  if (!scalar) throw new Error(`unmapped column type ${udt}`);
  return dataType === 'ARRAY' ? `${scalar}[]` : scalar;
}

async function main() {
  const check = process.argv.includes('--check');
  const db = await connect({applicationName: 'medix-medicine-gen-types', quiet: true});
  let cols;
  try {
    ({rows: cols} = await db.query(
      `select table_name, column_name, ordinal_position, is_nullable, data_type, udt_name
         from information_schema.columns
        where table_schema = 'public' and table_name = any($1)
        order by table_name, ordinal_position`,
      [[...TABLES, ...VIEWS].map(([t]) => t)],
    ));
  } finally {
    await db.end().catch(() => {});
  }

  const lines = [
    '/**',
    ' * Phase 1 medicine master data types (migration 021).',
    ' *',
    ' * GENERATED from the live database by scripts/medicine/gen-types.mjs. Do not edit by hand;',
    ' * re-run `npm run medicine:types` after a schema change, `npm run medicine:types:check` to verify.',
    ' *',
    ' * These tables are read-only to signed-in users (SELECT only, no anon access) and are loaded',
    ' * only by the server-side import, so every Insert/Update shape is `Record<string, never>`.',
    ' * source_records and source_record_links are private and intentionally not typed here.',
    ' * NPPA retail prices are notified prices as of source_date, not current market prices.',
    ' */',
    '',
    "import type {Json} from './database.types';",
    '',
  ];
  for (const [name, typeName] of [...TABLES, ...VIEWS]) {
    const c = cols.filter((x) => x.table_name === name);
    if (!c.length) throw new Error(`public.${name} not found in the live schema`);
    lines.push(`/** public.${name} */`, `export type ${typeName}Row = {`);
    for (const col of c) {
      const t = tsType(col.udt_name, col.data_type);
      lines.push(`  ${col.column_name}: ${t}${col.is_nullable === 'YES' ? ' | null' : ''};`);
    }
    lines.push('};', '');
  }
  lines.push(
    '/** Entries merged into Database["public"] in database.types.ts. */',
    'export type MedicineTables = {',
    ...TABLES.flatMap(([name, typeName]) => [
      `  ${name}: {`,
      `    Row: ${typeName}Row;`,
      '    Insert: Record<string, never>;',
      '    Update: Record<string, never>;',
      '    Relationships: [];',
      '  };',
    ]),
    '};',
    '',
    'export type MedicineViews = {',
    ...VIEWS.flatMap(([name, typeName]) => [`  ${name}: {`, `    Row: ${typeName}Row;`, '    Relationships: [];', '  };']),
    '};',
    '',
  );
  const text = lines.join('\n');

  if (check) {
    const current = fs.existsSync(OUT) ? fs.readFileSync(OUT, 'utf8') : '';
    if (current !== text) {
      console.error(`${path.relative(projectRoot, OUT)} is out of date with the live schema`);
      process.exitCode = 1;
      return;
    }
    console.log(`${path.relative(projectRoot, OUT)} matches the live schema (${cols.length} columns)`);
    return;
  }
  fs.writeFileSync(OUT, text);
  console.log(`wrote ${path.relative(projectRoot, OUT)}: ${TABLES.length} tables, ${VIEWS.length} view, ${cols.length} columns`);
}

main().catch((e) => {
  console.error(`type generation failed: ${scrub(String(e?.message ?? e))}`);
  process.exitCode = 1;
});
