-- Run against an isolated test database with migrations 024–026 applied.
begin;
set local plpgsql.check_asserts = on;

create function pg_temp.expect_journal_error(statement text, expected text)
returns void language plpgsql as $$
begin
  execute statement;
  raise exception 'Expected SQLSTATE % but statement succeeded', expected;
exception when others then
  if sqlstate <> expected then raise; end if;
end;
$$;

insert into auth.users (id, email, raw_user_meta_data) values
  ('9dbdd290-d825-4184-b9ae-b28351590401', 'journal-a@example.invalid', '{}'),
  ('9dbdd290-d825-4184-b9ae-b28351590402', 'journal-b@example.invalid', '{}'),
  ('9dbdd290-d825-4184-b9ae-b28351590403', 'journal-doctor@example.invalid', '{"role":"doctor"}'),
  ('9dbdd290-d825-4184-b9ae-b28351590404', 'journal-admin@example.invalid', '{}');
update public.profiles set role = 'admin' where id = '9dbdd290-d825-4184-b9ae-b28351590404';

set local role authenticated;
set local request.jwt.claim.sub = '9dbdd290-d825-4184-b9ae-b28351590401';

insert into public.health_observations (
  id, metric_code, measured_at, measured_timezone, unit, value, diastolic, measurement_context
) values ('9dbdd290-d825-4184-b9ae-b28351590411', 'blood_pressure', '2026-11-02 03:00Z', 'UTC', 'mmHg', 122, 81, 'rested');
insert into public.health_observations (
  id, replaces_id, metric_code, measured_at, measured_timezone, unit, value, diastolic, measurement_context
) values ('9dbdd290-d825-4184-b9ae-b28351590412', '9dbdd290-d825-4184-b9ae-b28351590411',
  'blood_pressure', '2026-11-02 03:00Z', 'UTC', 'mmHg', 124, 81, 'rested');

select pg_temp.expect_journal_error($sql$
  insert into public.health_observation_transitions (observation_id, void_reason)
  values ('9dbdd290-d825-4184-b9ae-b28351590411', 'Superseded already')
$sql$, '23505');
select pg_temp.expect_journal_error($sql$
  insert into public.health_observation_transitions (observation_id, void_reason)
  values ('9dbdd290-d825-4184-b9ae-b28351590412', E'\n\t ')
$sql$, '23514');
select pg_temp.expect_journal_error($sql$
  insert into public.health_observation_transitions (observation_id)
  values ('9dbdd290-d825-4184-b9ae-b28351590412')
$sql$, '42501');

insert into public.health_observation_transitions (observation_id, void_reason)
values ('9dbdd290-d825-4184-b9ae-b28351590412', 'Recorded on the wrong date');
select pg_temp.expect_journal_error($sql$
  insert into public.health_observation_transitions (observation_id, void_reason)
  values ('9dbdd290-d825-4184-b9ae-b28351590412', 'Second void')
$sql$, '23505');
select pg_temp.expect_journal_error($sql$
  insert into public.health_observations (
    replaces_id, metric_code, measured_at, measured_timezone, unit, value, diastolic, measurement_context
  ) values ('9dbdd290-d825-4184-b9ae-b28351590412', 'blood_pressure', now(), 'UTC', 'mmHg', 120, 81, 'rested')
$sql$, '23505');
select pg_temp.expect_journal_error('delete from public.health_observation_transitions', '42501');

do $$ begin
  assert (select count(*) = 0 from public.current_health_observations), 'Voiding restored a superseded reading';
  assert (select count(*) = 2 from public.health_observations), 'Original or correction was lost';
  assert (select count(*) = 1 from public.health_observation_transitions where void_reason = 'Recorded on the wrong date'),
    'The void reason was lost';
  assert (select count(*) = 3 and bool_and(metadata = '{}'::jsonb) from public.audit_logs
          where resource_type = 'health_observations'), 'Audit was duplicated, lost or leaked clinical details';
  assert exists (select 1 from public.audit_logs where action = 'HEALTH_OBSERVATION_VOIDED'
                 and actor_id = '9dbdd290-d825-4184-b9ae-b28351590401'
                 and resource_id = '9dbdd290-d825-4184-b9ae-b28351590412'), 'Void attribution is incorrect';
end $$;

insert into public.health_journal_events (id, kind, name, occurred_at, time_zone, severity, notes)
values ('9dbdd290-d825-4184-b9ae-b28351590421', 'symptom', 'Headache',
  '2026-11-01 01:30-04', 'America/New_York', 'mild', 'During a walk');
insert into public.health_journal_events (kind, name, occurred_at, time_zone)
values ('symptom', 'Fatigue', '2026-11-01 01:30-05', 'America/New_York');
insert into public.health_journal_events (
  id, kind, name, occurred_at, time_zone, adherence_status, reported_dose
) values
  ('9dbdd290-d825-4184-b9ae-b28351590422', 'medication', 'Example medication', '2026-11-02 08:00+05:30', 'Asia/Kolkata', 'taken', '1 tablet'),
  ('9dbdd290-d825-4184-b9ae-b28351590423', 'medication', 'Example medication', '2026-11-03 08:00+05:30', 'Asia/Kolkata', 'missed', null),
  ('9dbdd290-d825-4184-b9ae-b28351590424', 'medication', 'Example medication', '2026-11-04 08:00+05:30', 'Asia/Kolkata', 'unsure', null);

insert into public.health_journal_events (id, kind, name, occurred_at, time_zone, adherence_status)
values ('9dbdd290-d825-4184-b9ae-b28351590424', 'medication', 'Example medication', '2026-11-04 08:00+05:30', 'Asia/Kolkata', 'unsure')
on conflict (patient_id, id) do nothing;

do $$ begin
  assert (select count(*) = 5 from public.health_journal_events), 'Retry did not preserve exactly one event';
  assert (select severity is null and adherence_status is null and occurred_at = '2026-11-01 06:30Z'
          from public.health_journal_events where name = 'Fatigue'), 'Optional fields or repeated-hour time did not survive';
  assert (select adherence_status = 'taken' and reported_dose = '1 tablet' and severity is null
          from public.health_journal_events where id = '9dbdd290-d825-4184-b9ae-b28351590422'), 'Dose or status was lost';
  assert (select count(*) = 2 from public.health_journal_events where adherence_status in ('missed', 'unsure')),
    'Missed and unknown statuses were lost';
  assert (select count(*) = 2 from public.audit_logs where action = 'HEALTH_SYMPTOM_LOGGED'), 'Symptom audit count is incorrect';
  assert (select count(*) = 3 from public.audit_logs where action = 'HEALTH_MEDICATION_LOGGED'), 'Medication audit count is incorrect';
  assert (select bool_and(metadata = '{}'::jsonb and actor_id = '9dbdd290-d825-4184-b9ae-b28351590401')
          from public.audit_logs where resource_type = 'health_journal_events'), 'Journal audit leaked details or lost attribution';
end $$;

select pg_temp.expect_journal_error($sql$
  insert into public.health_journal_events (kind, name, occurred_at, time_zone, adherence_status)
  values ('symptom', 'Fatigue', now(), 'UTC', 'taken')
$sql$, '23514');
select pg_temp.expect_journal_error($sql$
  insert into public.health_journal_events (kind, name, occurred_at, time_zone)
  values ('medication', 'Example medication', now(), 'UTC')
$sql$, '23514');
select pg_temp.expect_journal_error($sql$
  insert into public.health_journal_events (kind, name, occurred_at, time_zone)
  values ('symptom', E'\t ', now(), 'UTC')
$sql$, '23514');
select pg_temp.expect_journal_error($sql$
  insert into public.health_journal_events (kind, name, occurred_at, time_zone)
  values ('symptom', 'Fatigue', now() + interval '1 hour', 'UTC')
$sql$, '23514');
select pg_temp.expect_journal_error($sql$
  insert into public.health_journal_events (kind, name, occurred_at, time_zone)
  values ('symptom', 'Fatigue', now(), 'Invalid/Zone')
$sql$, '22023');
select pg_temp.expect_journal_error('update public.health_journal_events set name = ''Changed''', '42501');
select pg_temp.expect_journal_error('delete from public.health_journal_events', '42501');

set local request.jwt.claim.sub = '9dbdd290-d825-4184-b9ae-b28351590402';
do $$ begin
  assert (select count(*) = 0 from public.health_observation_transitions), 'Another patient sees void reasons';
  assert (select count(*) = 0 from public.health_journal_events), 'Another patient sees the journal';
end $$;
select pg_temp.expect_journal_error($sql$
  insert into public.health_observation_transitions (observation_id, void_reason)
  values ('9dbdd290-d825-4184-b9ae-b28351590412', 'Wrong patient')
$sql$, '23503');
select pg_temp.expect_journal_error($sql$
  insert into public.health_journal_events (patient_id, kind, name, occurred_at, time_zone)
  values ('9dbdd290-d825-4184-b9ae-b28351590401', 'symptom', 'Fatigue', now(), 'UTC')
$sql$, '42501');

set local request.jwt.claim.sub = '9dbdd290-d825-4184-b9ae-b28351590403';
do $$ begin
  assert (select count(*) = 0 from public.health_journal_events), 'Doctor sees the journal';
end $$;
select pg_temp.expect_journal_error($sql$
  insert into public.health_journal_events (kind, name, occurred_at, time_zone)
  values ('symptom', 'Fatigue', now(), 'UTC')
$sql$, '42501');

set local request.jwt.claim.sub = '9dbdd290-d825-4184-b9ae-b28351590404';
do $$ begin
  assert (select count(*) = 0 from public.health_journal_events), 'Admin sees the journal';
end $$;

set local role anon;
select pg_temp.expect_journal_error('select * from public.health_observation_transitions', '42501');
select pg_temp.expect_journal_error('select * from public.health_journal_events', '42501');

rollback;
