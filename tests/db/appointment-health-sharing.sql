-- Isolated database fixture. No real users or appointments are used.
begin;
set local plpgsql.check_asserts = on;

create function pg_temp.expect_share_denied(statement text) returns void language plpgsql as $$
begin
  execute statement;
  raise exception 'Expected permission denied';
exception when insufficient_privilege then null;
end;
$$;

insert into auth.users (id, email, raw_user_meta_data) values
  ('66f34672-4b9a-4dd4-b73d-425621120001', 'share-patient@example.invalid', '{}'),
  ('66f34672-4b9a-4dd4-b73d-425621120002', 'other-patient@example.invalid', '{}'),
  ('66f34672-4b9a-4dd4-b73d-425621120003', 'share-doctor@example.invalid', '{"role":"doctor"}'),
  ('66f34672-4b9a-4dd4-b73d-425621120004', 'other-doctor@example.invalid', '{"role":"doctor"}');
insert into public.doctor_credentials (doctor_id, credential_type, document_path, document_name, verification_status, reviewed_at)
select id, 'medical_registration', id::text || '/fixture.pdf', 'Fixture', 'verified', now()
from auth.users where id in ('66f34672-4b9a-4dd4-b73d-425621120003', '66f34672-4b9a-4dd4-b73d-425621120004');
update public.doctor_profiles set verification_status = 'verified'
where user_id in ('66f34672-4b9a-4dd4-b73d-425621120003', '66f34672-4b9a-4dd4-b73d-425621120004');
insert into public.doctor_availability (doctor_id, start_time, end_time)
values ('66f34672-4b9a-4dd4-b73d-425621120003', now() + interval '1 day', now() + interval '1 day 3 hours');
insert into public.appointments (id, patient_id, doctor_id, scheduled_at, status)
values ('66f34672-4b9a-4dd4-b73d-425621120010', '66f34672-4b9a-4dd4-b73d-425621120001',
        '66f34672-4b9a-4dd4-b73d-425621120003', now() + interval '1 day 1 hour', 'confirmed');

set local role authenticated;
set local request.jwt.claim.sub = '66f34672-4b9a-4dd4-b73d-425621120003';
select pg_temp.expect_share_denied($sql$select * from public.read_appointment_health_readings('66f34672-4b9a-4dd4-b73d-425621120010')$sql$);

set local request.jwt.claim.sub = '66f34672-4b9a-4dd4-b73d-425621120001';
insert into public.health_observations (id, metric_code, measured_at, measured_timezone, unit, value, measurement_context, notes)
values
  ('66f34672-4b9a-4dd4-b73d-425621120021', 'blood_glucose', now() - interval '1 hour', 'UTC', 'mg/dL', 101, 'fasting', 'Private note'),
  ('66f34672-4b9a-4dd4-b73d-425621120022', 'blood_glucose', now() - interval '50 minutes', 'UTC', 'mg/dL', 102, 'fasting', null),
  ('66f34672-4b9a-4dd4-b73d-425621120023', 'blood_glucose', now() - interval '31 days', 'UTC', 'mg/dL', 103, 'fasting', null);
insert into public.health_observation_transitions (observation_id, void_reason)
values ('66f34672-4b9a-4dd4-b73d-425621120022', 'Fixture void');
select public.set_appointment_health_sharing('66f34672-4b9a-4dd4-b73d-425621120010', true);
select public.set_appointment_health_sharing('66f34672-4b9a-4dd4-b73d-425621120010', true);
do $$ begin
  assert (select count(*) = 1 and bool_and(expires_at - granted_at = interval '168 hours')
          from public.appointment_health_shares), 'Grant must be idempotent and time-limited';
end $$;
select pg_temp.expect_share_denied($sql$update public.appointment_health_shares set expires_at = now() + interval '1 year'$sql$);

set local request.jwt.claim.sub = '66f34672-4b9a-4dd4-b73d-425621120002';
select pg_temp.expect_share_denied($sql$select public.set_appointment_health_sharing('66f34672-4b9a-4dd4-b73d-425621120010', false)$sql$);
insert into public.health_observations (metric_code, measured_at, measured_timezone, unit, value, measurement_context)
values ('blood_glucose', now() - interval '1 hour', 'UTC', 'mg/dL', 900, 'fasting');

set local request.jwt.claim.sub = '66f34672-4b9a-4dd4-b73d-425621120004';
select pg_temp.expect_share_denied($sql$select * from public.read_appointment_health_readings('66f34672-4b9a-4dd4-b73d-425621120010')$sql$);

set local request.jwt.claim.sub = '66f34672-4b9a-4dd4-b73d-425621120003';
do $$
declare shared_rows jsonb;
begin
  select jsonb_agg(to_jsonb(reading)) into shared_rows
  from public.read_appointment_health_readings('66f34672-4b9a-4dd4-b73d-425621120010') as reading;
  assert jsonb_array_length(shared_rows) = 1 and shared_rows->0->>'value' = '101', 'Consent scope returned the wrong readings';
  assert not (shared_rows->0 ? 'notes') and not (shared_rows->0 ? 'patient_id'), 'Unshared fields reached the doctor';
  assert (select count(*) = 0 from public.health_observations), 'Sharing opened direct journal table access';
  assert (select count(*) = 1 and bool_and(metadata = '{}'::jsonb) from public.audit_logs
          where action = 'APPOINTMENT_HEALTH_READINGS_VIEWED'), 'Review was not minimally audited';
end $$;

set local request.jwt.claim.sub = '66f34672-4b9a-4dd4-b73d-425621120001';
select public.set_appointment_health_sharing('66f34672-4b9a-4dd4-b73d-425621120010', false);
do $$ begin
  assert (select count(*) = 1 and bool_and(revoked_at is not null) from public.appointment_health_shares), 'Revocation must retain history';
end $$;
set local request.jwt.claim.sub = '66f34672-4b9a-4dd4-b73d-425621120003';
select pg_temp.expect_share_denied($sql$select * from public.read_appointment_health_readings('66f34672-4b9a-4dd4-b73d-425621120010')$sql$);

reset role;
reset request.jwt.claim.sub;
insert into public.appointment_health_shares (appointment_id, patient_id, doctor_id, granted_at, expires_at)
values ('66f34672-4b9a-4dd4-b73d-425621120010', '66f34672-4b9a-4dd4-b73d-425621120001',
        '66f34672-4b9a-4dd4-b73d-425621120003', now() - interval '8 days', now() - interval '1 day');
set local role authenticated;
set local request.jwt.claim.sub = '66f34672-4b9a-4dd4-b73d-425621120003';
select pg_temp.expect_share_denied($sql$select * from public.read_appointment_health_readings('66f34672-4b9a-4dd4-b73d-425621120010')$sql$);
set local request.jwt.claim.sub = '66f34672-4b9a-4dd4-b73d-425621120001';
select public.set_appointment_health_sharing('66f34672-4b9a-4dd4-b73d-425621120010', true);
do $$ begin
  assert (select count(*) = 3 from public.appointment_health_shares), 'Renewal lost prior share history';
end $$;
select pg_temp.expect_share_denied($sql$select * from public.read_appointment_health_readings('66f34672-4b9a-4dd4-b73d-425621120010')$sql$);

set local request.jwt.claim.sub = '66f34672-4b9a-4dd4-b73d-425621120003';
do $$ begin
  assert (select count(*) = 1 from public.read_appointment_health_readings('66f34672-4b9a-4dd4-b73d-425621120010'));
end $$;
reset role;
reset request.jwt.claim.sub;
update public.doctor_profiles set verification_status = 'suspended'
where user_id = '66f34672-4b9a-4dd4-b73d-425621120003';
set local role authenticated;
set local request.jwt.claim.sub = '66f34672-4b9a-4dd4-b73d-425621120003';
select pg_temp.expect_share_denied($sql$select * from public.read_appointment_health_readings('66f34672-4b9a-4dd4-b73d-425621120010')$sql$);

set local role anon;
select pg_temp.expect_share_denied($sql$select * from public.read_appointment_health_readings('66f34672-4b9a-4dd4-b73d-425621120010')$sql$);
rollback;
