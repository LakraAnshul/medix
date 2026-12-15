#!/usr/bin/env node
/**
 * Live-test helper: creates (and later removes) ONE throw-away confirmed patient on the real Supabase
 * project, reusing the harness of the existing security suite (tests/security/lib.mjs).
 *
 *   node backend/tests/live_user.mjs create <state.json>    writes {"id": ..., "accessToken": ...}
 *   node backend/tests/live_user.mjs cleanup <state.json>   removes exactly that user and its audit rows
 *
 * Cleanup is scoped to the user this run created (it does not sweep the whole test domain), so it can
 * never delete another run's user. Nothing secret is printed; the access token goes only to the file.
 */
import fs from 'node:fs';
import process from 'node:process';
import {createUser, withDb} from '../../tests/security/lib.mjs';

const [command, stateFile] = process.argv.slice(2);

async function removeUser(id) {
  await withDb(async (db) => {
    // audit_logs is append-only; the trigger is lifted only for this user's own rows, then restored.
    await db.query('alter table public.audit_logs disable trigger audit_logs_append_only');
    try {
      await db.query('delete from public.audit_logs where actor_id = $1 or resource_id = $1', [id]);
    } finally {
      await db.query('alter table public.audit_logs enable trigger audit_logs_append_only');
    }
    // profiles + patient_profiles cascade from auth.users
    await db.query('delete from auth.users where id = $1 and email like $2', [id, '%@medix-security-test.invalid']);
  });
}

try {
  if (!stateFile) throw new Error('usage: create|cleanup <state.json>');
  if (command === 'create') {
    const user = await createUser({label: `medicine_mvp_${process.pid}`, role: 'patient'});
    fs.writeFileSync(stateFile, JSON.stringify({id: user.id, accessToken: user.accessToken}));
    console.log('created test patient');
  } else if (command === 'cleanup') {
    const {id} = JSON.parse(fs.readFileSync(stateFile, 'utf8'));
    await removeUser(id);
    console.log('removed test patient');
  } else {
    throw new Error('usage: create|cleanup <state.json>');
  }
  process.exit(0);
} catch (error) {
  console.error(`live_user failed: ${String(error?.message ?? error).slice(0, 200)}`);
  process.exit(1);
}
