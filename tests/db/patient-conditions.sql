-- Run against an isolated database with migration 027 applied.
begin;
set local plpgsql.check_asserts = on;

create function pg_temp.expect_condition_error(statement text, expected text)
returns void language plpgsql as $$
begin
  execute statement;
  raise exception 'Expected SQLSTATE % but statement succeeded', expected;
exception when others then
  if sqlstate <> expected then raise; end if;
end;
$$;

insert into auth.users (id, email, raw_user_meta_data) values
  ('8dd2c363-c52f-48aa-a81f-cc5c45b8f001', 'conditions-a@example.invalid', '{}'),
  ('8dd2c363-c52f-48aa-a81f-cc5c45b8f002', 'conditions-b@example.invalid', '{}'),
  ('8dd2c363-c52f-48aa-a81f-cc5c45b8f003', 'conditions-doctor@example.invalid', '{"role":"doctor"}'),
  ('8dd2c363-c52f-48aa-a81f-cc5c45b8f004', 'conditions-admin@example.invalid', '{}');
update public.profiles set role = 'admin' where id = '8dd2c363-c52f-48aa-a81f-cc5c45b8f004';

set local role authenticated;
set local request.jwt.claim.sub = '8dd2c363-c52f-48aa-a81f-cc5c45b8f001';
insert into public.patient_conditions (condition_code, onset_date, notes)
values ('hypertension', '2025-01-02', 'Patient-entered history'), ('diabetes', null, null);

do $$
declare previous_update timestamptz;
begin
  assert (select count(*) = 2 and bool_and(tracking_active) from public.patient_conditions);
  select updated_at into previous_update from public.patient_conditions where condition_code = 'hypertension';
  update public.patient_conditions set tracking_active = false where condition_code = 'hypertension';
  assert (select not tracking_active and onset_date = '2025-01-02' and updated_at > previous_update
          from public.patient_conditions where condition_code = 'hypertension');
  update public.patient_conditions set tracking_active = true
    where condition_code = 'hypertension' and updated_at = previous_update;
  assert not found, 'A stale update overwrote the newer condition';
  update public.patient_conditions set tracking_active = false where condition_code = 'hypertension';
  update public.patient_conditions set tracking_active = true where condition_code = 'hypertension';
  assert (select tracking_active from public.patient_conditions where condition_code = 'hypertension');
  assert (select count(*) = 4 and bool_and(metadata = '{}'::jsonb)
          from public.audit_logs where resource_type = 'patient_conditions'), 'Audit must omit patient details and no-op updates';
end $$;

select pg_temp.expect_condition_error($sql$insert into public.patient_conditions (condition_code) values ('hypertension')$sql$, '23505');
select pg_temp.expect_condition_error($sql$insert into public.patient_conditions (condition_code) values ('unknown')$sql$, '23514');
select pg_temp.expect_condition_error($sql$update public.patient_conditions set onset_date = current_date + 10$sql$, '22023');
select pg_temp.expect_condition_error($sql$update public.patient_conditions set notes = E'\t '$sql$, '23514');
select pg_temp.expect_condition_error($sql$update public.patient_conditions set condition_code = 'diabetes'$sql$, '42501');
select pg_temp.expect_condition_error('delete from public.patient_conditions', '42501');

set local request.jwt.claim.sub = '8dd2c363-c52f-48aa-a81f-cc5c45b8f002';
do $$ begin
  assert (select count(*) = 0 from public.patient_conditions), 'Patients can see each other''s conditions';
  update public.patient_conditions set tracking_active = false;
  assert not found, 'Patient modified another patient''s tracking';
end $$;
select pg_temp.expect_condition_error($sql$
  insert into public.patient_conditions (patient_id, condition_code)
  values ('8dd2c363-c52f-48aa-a81f-cc5c45b8f001', 'diabetes')
$sql$, '42501');
insert into public.patient_conditions (condition_code) values ('hypertension');
do $$ begin
  assert (select count(*) = 1 from public.patient_conditions), 'Condition uniqueness must be per patient';
end $$;

set local request.jwt.claim.sub = '8dd2c363-c52f-48aa-a81f-cc5c45b8f003';
do $$ begin
  assert (select count(*) = 0 from public.patient_conditions);
end $$;
select pg_temp.expect_condition_error($sql$insert into public.patient_conditions (condition_code) values ('hypertension')$sql$, '42501');

set local request.jwt.claim.sub = '8dd2c363-c52f-48aa-a81f-cc5c45b8f004';
do $$ begin
  assert (select count(*) = 0 from public.patient_conditions);
end $$;

set local role anon;
select pg_temp.expect_condition_error('select * from public.patient_conditions', '42501');
rollback;
