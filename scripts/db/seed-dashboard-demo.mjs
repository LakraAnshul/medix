// Run from a trusted terminal. Pass the owner email and the last synthetic date.
import process from 'node:process';
import {connect} from '../lib/pg.mjs';
import {scrub} from '../lib/env.mjs';

const [email, endDate, confirm, duration = '30'] = process.argv.slice(2);
if (!email?.includes('@') || !/^\d{4}-\d{2}-\d{2}$/.test(endDate ?? '') || confirm !== '--confirm' || !['30', '90'].includes(duration)) {
  console.error('Usage: node scripts/db/seed-dashboard-demo.mjs <patient-email> <last-date-YYYY-MM-DD> --confirm [30|90]');
  process.exit(1);
}

let db;
try {
  db = await connect({applicationName: 'medix-dashboard-demo', quiet: true});
  await db.query('begin');
  const {rows: owners} = await db.query(`
    select p.user_id from auth.users u
    join public.profiles profile on profile.id = u.id and profile.role = 'patient'
    join public.patient_profiles p on p.user_id = u.id
    where lower(u.email) = lower($1)
  `, [email]);
  if (owners.length !== 1) throw new Error('Expected exactly one matching patient account.');
  const owner = owners[0].user_id;
  const {rowCount: inserted} = await db.query(`
    insert into public.patient_dashboard_demo_days (
      patient_id, demo_date, systolic, diastolic, fasting_glucose, pre_meal_glucose,
      post_meal_glucose, random_glucose, symptom_entries, medication_entries
    )
    select $1, $2::date - ($3::int - 1 - ordinal),
           135 - day_index / 4 + (day_index * 7 % 11) - 5,
           86 - day_index / 6 + (day_index * 3 % 7) - 3,
           117 - day_index / 3 + (day_index * 7 % 13) - 6,
           119 - day_index / 3 + (day_index * 5 % 13) - 6,
           158 - day_index / 3 + (day_index * 11 % 17) - 8,
           138 - day_index / 3 + (day_index * 13 % 15) - 7,
           case when ordinal % 7 = 0 or ordinal = $3::int - 1 then 1 else 0 end,
           case when day_index % 6 = 0 then 1 else 2 end
    from generate_series(0, $3::int - 1) as days(ordinal)
    cross join lateral (select ordinal % 30) as phase(day_index)
    on conflict (patient_id, demo_date) do nothing
  `, [owner, endDate, duration]);
  const {rows: [verified]} = await db.query(`
    select count(*)::int as days, min(demo_date)::text as first_day, max(demo_date)::text as last_day
    from public.patient_dashboard_demo_days
    where patient_id = $1 and demo_date between $2::date - ($3::int - 1) and $2::date
  `, [owner, endDate, duration]);
  if (verified.days !== Number(duration)) throw new Error('The dashboard fixture is missing days.');
  await db.query('commit');
  console.log(`Synthetic preview verified for ${verified.days} days (${verified.first_day} to ${verified.last_day}), ${inserted} inserted.`);
} catch (error) {
  if (db) await db.query('rollback').catch(() => {});
  console.error(scrub(error.message));
  process.exitCode = 1;
} finally {
  if (db) await db.end();
}
