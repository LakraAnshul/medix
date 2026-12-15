/**
 * Dev-only seed data for exercising the Phase 4 booking/telemedicine flow by
 * hand without manually signing up five doctor accounts and a patient every
 * time the schema is reset.
 *
 *   npm run db:seed:dev -- --confirm
 *
 * SECURITY — WHY THIS CANNOT RUN AGAINST A REAL/PRODUCTION PROJECT
 *   Three independent gates, all of which must pass:
 *
 *   1. ALLOW_DEV_SEED=true must be set in the environment (.env or the shell).
 *      This is a dedicated flag, not an overload of an existing one, so
 *      turning it on is always a deliberate, visible choice — never an
 *      accidental side effect of some other setting.
 *   2. --confirm must be passed on the command line, mirroring
 *      scripts/admin/promote-admin.mjs's own requirement for any privileged
 *      write. Two gates that both default to "off" are harder to trip by
 *      accident than one.
 *   3. Optionally, DEV_SEED_ALLOWED_HOST_HINT can pin this script to a
 *      specific project's hostname substring (e.g. your dev project ref) as a
 *      best-effort safety net. Nothing about a Supabase URL reliably says
 *      "this is dev, not prod", so gates 1 and 2 remain the real controls —
 *      this is defence in depth, not the primary gate.
 *
 *   Accounts are created through the exact same Admin API path
 *   tests/security/lib.mjs already uses to create signed-in fixtures for the
 *   security suite (service-role `auth.admin.createUser`), so each seeded
 *   doctor/patient is a REAL, sign-in-capable account, not a hand-rolled
 *   auth.users row — the seed script does not invent a new, less-audited way
 *   to mint an account than the one already trusted elsewhere in this repo.
 *
 *   Elevating a seeded doctor to verified — approving a credential, then
 *   setting verification_status='verified' — is done over the SAME direct,
 *   no-end-user-JWT Postgres connection migrate.mjs and promote-admin.mjs
 *   already use. guard_doctor_profiles_write() recognises that connection as
 *   public.is_trusted_context() (auth.uid() IS NULL), which is the identical
 *   trusted-context path an admin's own approval already relies on — this
 *   script does not weaken or bypass RLS or the guard triggers; every write
 *   still goes through them, just from the connection they already treat as
 *   privileged.
 *
 *   Idempotent: safe to re-run. Every seeded account lives at
 *   <slug>@medix-dev-seed.invalid (a reserved, RFC 2606-style domain — never a
 *   real deliverable address), looked up by email before creating anything, so
 *   re-running finds and reuses existing rows instead of duplicating them.
 *
 * WHAT THIS SEEDS
 *   10 named, clearly-fictional verified doctors across different
 *   specializations, each with 4-5 availability windows every day for the next
 *   36 days (tomorrow onward), plus 1 synthetic "Test Patient" — enough to
 *   exercise discovery, booking, confirmation, and the consultation room end
 *   to end with a full calendar.
 */
import process from 'node:process';
import {createClient} from '@supabase/supabase-js';
import {connect} from '../lib/pg.mjs';
import {env, scrub} from '../lib/env.mjs';

const SEED_EMAIL_DOMAIN = 'medix-dev-seed.invalid';
const SEED_PASSWORD = 'DevSeed-2024-not-a-real-password!';

const DOCTORS = [
  {
    slug: 'ananya-sharma',
    fullName: 'Dr. Ananya Sharma',
    specialization: 'General Physician',
    qualification: 'MBBS, MD (General Medicine)',
    experienceYears: 9,
    consultationFee: 500,
    bio: 'General physician focused on everyday illnesses, preventive care, and chronic condition management.',
  },
  {
    slug: 'rahul-mehta',
    fullName: 'Dr. Rahul Mehta',
    specialization: 'Cardiologist',
    qualification: 'MBBS, MD, DM (Cardiology)',
    experienceYears: 14,
    consultationFee: 1200,
    bio: 'Cardiologist with an interest in preventive cardiology and long-term heart health.',
  },
  {
    slug: 'priya-nair',
    fullName: 'Dr. Priya Nair',
    specialization: 'Dermatologist',
    qualification: 'MBBS, MD (Dermatology)',
    experienceYears: 7,
    consultationFee: 800,
    bio: 'Dermatologist treating common skin, hair, and nail conditions for adults and teens.',
  },
  {
    slug: 'arjun-verma',
    fullName: 'Dr. Arjun Verma',
    specialization: 'Orthopedic Specialist',
    qualification: 'MBBS, MS (Orthopedics)',
    experienceYears: 11,
    consultationFee: 900,
    bio: 'Orthopedic specialist covering joint pain, sports injuries, and post-fracture recovery.',
  },
  {
    slug: 'neha-kapoor',
    fullName: 'Dr. Neha Kapoor',
    specialization: 'Pediatrician',
    qualification: 'MBBS, MD (Pediatrics)',
    experienceYears: 6,
    consultationFee: 600,
    bio: 'Pediatrician caring for infants through teenagers, including routine checkups and vaccinations.',
  },
  {
    slug: 'vikram-iyer',
    fullName: 'Dr. Vikram Iyer',
    specialization: 'Psychiatrist',
    qualification: 'MBBS, MD (Psychiatry)',
    experienceYears: 12,
    consultationFee: 1000,
    bio: 'Psychiatrist supporting adults with anxiety, depression, sleep problems, and stress-related conditions.',
  },
  {
    slug: 'sana-qureshi',
    fullName: 'Dr. Sana Qureshi',
    specialization: 'ENT Specialist',
    qualification: 'MBBS, MS (Otorhinolaryngology)',
    experienceYears: 8,
    consultationFee: 700,
    bio: 'ENT specialist treating ear, nose, and throat conditions including sinus trouble and hearing concerns.',
  },
  {
    slug: 'meera-deshpande',
    fullName: 'Dr. Meera Deshpande',
    specialization: 'Gynecologist',
    qualification: 'MBBS, MD (Obstetrics & Gynecology)',
    experienceYears: 13,
    consultationFee: 900,
    bio: "Gynecologist providing women's health care, pregnancy follow-ups, and preventive screening.",
  },
  {
    slug: 'karan-malhotra',
    fullName: 'Dr. Karan Malhotra',
    specialization: 'Neurologist',
    qualification: 'MBBS, MD, DM (Neurology)',
    experienceYears: 15,
    consultationFee: 1300,
    bio: 'Neurologist managing headaches, migraines, epilepsy, and other nervous system conditions.',
  },
  {
    slug: 'isha-banerjee',
    fullName: 'Dr. Isha Banerjee',
    specialization: 'Dentist',
    qualification: 'BDS, MDS (Conservative Dentistry)',
    experienceYears: 5,
    consultationFee: 400,
    bio: 'Dentist offering oral health checkups, tooth pain assessment, and preventive dental advice.',
  },
];

const PATIENT = {slug: 'test-patient', fullName: 'Test Patient'};

/**
 * How many days ahead (starting tomorrow) every doctor gets published
 * availability. The booking page only looks 30 days out, so 36 leaves a margin
 * and keeps the calendar full for the whole demo.
 */
const DAYS_AHEAD = 36;

/**
 * Each doctor's daily availability windows as [local start "HH:MM", minutes].
 * Five per doctor, varied so the booking grid differs between doctors. Windows
 * within one doctor never overlap (the table has a GiST EXCLUDE constraint) and
 * every start/length is a multiple of 30 minutes so they slice cleanly into the
 * booking page's 30-minute slots. On every third day the last window is
 * dropped, so a doctor has 4 or 5 windows on any given day.
 */
const WINDOW_TEMPLATES = {
  'ananya-sharma': [['08:30', 90], ['10:30', 60], ['13:00', 90], ['15:30', 60], ['17:30', 90]],
  'rahul-mehta': [['09:00', 60], ['11:00', 90], ['14:00', 60], ['16:00', 90], ['18:30', 60]],
  'priya-nair': [['08:00', 60], ['10:00', 60], ['12:30', 90], ['15:00', 90], ['17:30', 60]],
  'arjun-verma': [['09:30', 90], ['12:00', 60], ['14:30', 60], ['16:30', 60], ['18:30', 90]],
  'neha-kapoor': [['08:00', 90], ['10:30', 90], ['13:30', 60], ['15:30', 60], ['17:00', 90]],
  'vikram-iyer': [['10:00', 60], ['11:30', 60], ['14:00', 90], ['16:00', 60], ['19:00', 60]],
  'sana-qureshi': [['08:30', 60], ['10:00', 90], ['13:00', 60], ['15:00', 60], ['17:00', 60]],
  'meera-deshpande': [['09:00', 90], ['11:00', 60], ['14:00', 60], ['16:00', 90], ['18:00', 60]],
  'karan-malhotra': [['09:00', 60], ['10:30', 60], ['13:00', 90], ['15:30', 60], ['17:30', 60]],
  'isha-banerjee': [['09:00', 60], ['11:00', 60], ['13:00', 60], ['15:00', 90], ['17:00', 90]],
};

/** Expands a doctor's daily template into concrete [start, end] Dates for the next DAYS_AHEAD days. */
function buildWindows(slug) {
  const template = WINDOW_TEMPLATES[slug];
  if (!template) throw new Error(`No availability template for seeded doctor "${slug}"`);

  const windows = [];
  for (let day = 1; day <= DAYS_AHEAD; day += 1) {
    const todays = day % 3 === 0 ? template.slice(0, -1) : template;
    for (const [hhmm, minutes] of todays) {
      const [hour, minute] = hhmm.split(':').map(Number);
      const start = new Date();
      start.setDate(start.getDate() + day);
      start.setHours(hour, minute, 0, 0);
      windows.push({start, end: new Date(start.getTime() + minutes * 60_000)});
    }
  }
  return windows;
}

function parseArgs(argv) {
  const args = {confirm: false};
  for (const arg of argv) {
    if (arg === '--confirm') args.confirm = true;
  }
  return args;
}

function usage() {
  console.log(
    [
      '',
      'Usage:',
      '  npm run db:seed:dev -- --confirm',
      '',
      'Requires ALLOW_DEV_SEED=true in the environment. Refuses to run otherwise,',
      'and refuses to run without --confirm even when that flag is set.',
      '',
      'Creates 10 fictional verified doctors (with 36 days of availability) and 1',
      'synthetic patient, all under the',
      `@${SEED_EMAIL_DOMAIN} domain, for exercising the booking/telemedicine flow`,
      'by hand in a dev/staging project. Safe to re-run.',
      '',
    ].join('\n'),
  );
}

function seedEmail(slug) {
  return `${slug}@${SEED_EMAIL_DOMAIN}`;
}

/**
 * Finds an existing seeded auth user by email, or creates one via the Admin
 * API. This SDK version exposes no getUserByEmail, so lookup is a bounded
 * page scan — fine at this scale (a handful of seed accounts, capped at 500
 * to bound the worst case if the project already has many users).
 */
async function findOrCreateAuthUser(admin, {email, fullName, role, extraMeta = {}}) {
  const target = email.toLowerCase();
  for (let page = 1; page <= 5; page += 1) {
    const {data, error} = await admin.auth.admin.listUsers({page, perPage: 100});
    if (error) throw error;
    const match = data.users.find((u) => u.email?.toLowerCase() === target);
    if (match) return match.id;
    if (data.users.length < 100) break;
  }

  const {data: created, error: createError} = await admin.auth.admin.createUser({
    email,
    password: SEED_PASSWORD,
    email_confirm: true,
    user_metadata: {full_name: fullName, role, ...extraMeta},
  });
  if (createError) throw createError;
  return created.user.id;
}

async function seedDoctor(admin, db, spec) {
  const email = seedEmail(spec.slug);
  const userId = await findOrCreateAuthUser(admin, {
    email,
    fullName: spec.fullName,
    role: 'doctor',
    extraMeta: {
      specialization: spec.specialization,
      qualification: spec.qualification,
      registration_number: `DEVSEED-${spec.slug.toUpperCase()}`,
    },
  });

  // handle_new_user() already created profiles + doctor_profiles (pending) on
  // signup. Bring the profile the rest of the way to a bookable state over
  // the trusted direct connection — the same shape an admin's own approval
  // would produce, just scripted: an approved credential first
  // (guard_doctor_profiles_write requires one before verifying), then the
  // profile itself.
  await db.query(`update public.profiles set full_name = $2 where id = $1`, [
    userId,
    spec.fullName,
  ]);

  await db.query(
    `update public.doctor_profiles
        set specialization = $2,
            qualification = $3,
            experience_years = $4,
            consultation_fee = $5,
            bio = $6
      where user_id = $1`,
    [userId, spec.specialization, spec.qualification, spec.experienceYears, spec.consultationFee, spec.bio],
  );

  const {rows: existingCredential} = await db.query(
    `select id from public.doctor_credentials where doctor_id = $1 and credential_type = 'medical_registration'`,
    [userId],
  );
  let credentialId = existingCredential[0]?.id;
  if (!credentialId) {
    const inserted = await db.query(
      `insert into public.doctor_credentials (doctor_id, credential_type, document_path, document_name)
       values ($1, 'medical_registration', $2, 'dev-seed-registration.pdf')
       returning id`,
      [userId, `${userId}/dev-seed-registration.pdf`],
    );
    credentialId = inserted.rows[0].id;
  }
  await db.query(
    `update public.doctor_credentials
        set verification_status = 'verified', reviewed_at = now()
      where id = $1 and verification_status <> 'verified'`,
    [credentialId],
  );

  await db.query(
    `update public.doctor_profiles
        set verification_status = 'verified', verified_at = now()
      where user_id = $1 and verification_status <> 'verified'`,
    [userId],
  );

  return userId;
}

/**
 * Publishes the doctor's windows in one statement. Re-running is safe:
 * `on conflict do nothing` (no target — the only form Postgres allows for an
 * EXCLUDE constraint) silently skips any window that overlaps one already
 * published, including the identical windows from a previous run, so nothing
 * is duplicated and nothing is overwritten.
 */
async function seedAvailability(db, doctorId, windows) {
  const starts = windows.map((w) => w.start.toISOString());
  const ends = windows.map((w) => w.end.toISOString());

  const {rowCount} = await db.query(
    `insert into public.doctor_availability (doctor_id, start_time, end_time, status)
     select $1, t.s, t.e, 'available'
       from unnest($2::timestamptz[], $3::timestamptz[]) as t(s, e)
     on conflict do nothing`,
    [doctorId, starts, ends],
  );
  return {created: rowCount ?? 0, total: windows.length};
}

async function seedPatient(admin, db) {
  const email = seedEmail(PATIENT.slug);
  const userId = await findOrCreateAuthUser(admin, {
    email,
    fullName: PATIENT.fullName,
    role: 'patient',
  });
  await db.query(`update public.profiles set full_name = $2 where id = $1`, [
    userId,
    PATIENT.fullName,
  ]);
  return userId;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));

  const allowed = String(env('ALLOW_DEV_SEED') ?? '').trim().toLowerCase() === 'true';
  if (!allowed) {
    console.error(
      '\nRefusing to seed: ALLOW_DEV_SEED is not set to "true" in the environment.\n' +
        'This script must never run against a real project. Set ALLOW_DEV_SEED=true\n' +
        'in a dev-only .env if you really mean to seed this database, then re-run.\n',
    );
    process.exitCode = 1;
    return;
  }

  if (!args.confirm) {
    usage();
    console.error('Refusing to act without --confirm.\n');
    process.exitCode = 1;
    return;
  }

  const supabaseUrl = env('SUPABASE_URL', {required: true});
  const secretKey = env('SUPABASE_SECRET_KEY', {required: true});

  const hostHint = env('DEV_SEED_ALLOWED_HOST_HINT');
  if (hostHint) {
    if (!supabaseUrl.includes(hostHint)) {
      console.error(
        `\nRefusing to seed: SUPABASE_URL does not contain the configured\n` +
          `DEV_SEED_ALLOWED_HOST_HINT ("${hostHint}"). This looks like the wrong project.\n`,
      );
      process.exitCode = 1;
      return;
    }
  } else {
    console.warn(
      '\nWARNING: DEV_SEED_ALLOWED_HOST_HINT is not set, so the host-hint safety net is\n' +
        'skipped. ALLOW_DEV_SEED=true and --confirm are the only protection right now.\n',
    );
  }

  console.log('\nmedix dev seed');

  const admin = createClient(supabaseUrl, secretKey, {
    auth: {persistSession: false, autoRefreshToken: false, detectSessionInUrl: false},
  });
  const db = await connect({applicationName: 'medix-seed-dev'});

  try {
    console.log('\n  doctors:');
    const doctorIds = [];
    for (const spec of DOCTORS) {
      const userId = await seedDoctor(admin, db, spec);
      doctorIds.push({userId, spec});
      console.log(`    ok  ${spec.fullName.padEnd(20)} ${spec.specialization}`);
    }

    console.log('\n  availability:');
    for (const {userId, spec} of doctorIds) {
      const {created, total} = await seedAvailability(db, userId, buildWindows(spec.slug));
      console.log(
        `    ${spec.fullName.padEnd(22)} +${created} new window(s)` +
          (created < total ? ` (${total - created} already published)` : ''),
      );
    }

    console.log('\n  patient:');
    const patientId = await seedPatient(admin, db);
    console.log(`    ok  ${PATIENT.fullName}`);

    console.log(
      `\nDone. Every seeded account can sign in with:\n` +
        `  password: ${SEED_PASSWORD}\n` +
        `  emails  : <slug>@${SEED_EMAIL_DOMAIN} (see the list below)\n`,
    );
    for (const {userId, spec} of doctorIds) {
      console.log(`  ${spec.fullName.padEnd(20)} ${seedEmail(spec.slug).padEnd(38)} ${userId}`);
    }
    console.log(`  ${PATIENT.fullName.padEnd(20)} ${seedEmail(PATIENT.slug).padEnd(38)} ${patientId}\n`);
  } finally {
    await db.end().catch(() => {});
  }
}

main().catch((error) => {
  console.error(`\nfailed: ${scrub(String(error?.message ?? error))}\n`);
  process.exitCode = 1;
});
