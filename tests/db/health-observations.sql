-- Run against an isolated Supabase test database with migration 024 applied.
-- All fixtures and assertions execute in one transaction and are rolled back.
begin;
set local plpgsql.check_asserts = on;

create function pg_temp.expect_sqlstate(statement text, expected text)
returns void language plpgsql as $$
begin
  execute statement;
  raise exception 'Expected SQLSTATE % but statement succeeded', expected;
exception when others then
  if sqlstate <> expected then
    raise;
  end if;
end;
$$;

insert into auth.users (id, email, raw_user_meta_data) values
  ('6a58c14a-4edb-44ba-a590-3fcbc945e801', 'patient-a@example.invalid', '{}'),
  ('6a58c14a-4edb-44ba-a590-3fcbc945e802', 'patient-b@example.invalid', '{}'),
  ('6a58c14a-4edb-44ba-a590-3fcbc945e803', 'doctor@example.invalid', '{"role":"doctor"}'),
  ('6a58c14a-4edb-44ba-a590-3fcbc945e804', 'admin@example.invalid', '{}');
update public.profiles set role = 'admin' where id = '6a58c14a-4edb-44ba-a590-3fcbc945e804';

set local role authenticated;
set local request.jwt.claim.sub = '6a58c14a-4edb-44ba-a590-3fcbc945e801';

insert into public.health_observations (
  id, metric_code, measured_at, measured_timezone, unit, value, diastolic, measurement_context
) values (
  '6a58c14a-4edb-44ba-a590-3fcbc945e811', 'blood_pressure', '2026-11-01 01:30:00-04',
  'America/New_York', 'mmHg', 120, 80, 'rested'
);

select pg_temp.expect_sqlstate($sql$
  insert into public.health_observations (
    metric_code, measured_at, measured_timezone, unit, value, diastolic, measurement_context
  ) values ('blood_pressure', '2026-11-01 05:30:00+00', 'UTC', 'mmHg', 120, 80, 'rested')
$sql$, '23505');

insert into public.health_observations (
  metric_code, measured_at, measured_timezone, unit, value, diastolic, measurement_context
) values
  ('blood_pressure', '2026-11-01 01:30:00-05', 'America/New_York', 'mmHg', 120, 80, 'rested'),
  ('blood_pressure', '2026-11-01 01:30:00-04', 'America/New_York', 'mmHg', 121, 81, 'rested');

insert into public.health_observations (
  id, metric_code, measured_at, measured_timezone, unit, value, measurement_context, minutes_after_meal
) values
  ('6a58c14a-4edb-44ba-a590-3fcbc945e813', 'blood_glucose', '2026-11-02 07:00:00+05:30',
   'Asia/Kolkata', 'mmol/L', 5.50, 'fasting', null),
  ('6a58c14a-4edb-44ba-a590-3fcbc945e814', 'blood_glucose', '2026-11-02 09:00:00+05:30',
   'Asia/Kolkata', 'mg/dL', 130, 'post_meal', 120);

insert into public.health_observations (
  id, replaces_id, metric_code, measured_at, measured_timezone, unit, value, diastolic, measurement_context
) values (
  '6a58c14a-4edb-44ba-a590-3fcbc945e812', '6a58c14a-4edb-44ba-a590-3fcbc945e811',
  'blood_pressure', '2026-11-01 01:30:00-04', 'America/New_York', 'mmHg', 122, 82, 'rested'
);

do $$ begin
  assert (select count(*) = 6 from public.health_observations), 'Original reading was lost';
  assert (select count(*) = 5 from public.current_health_observations), 'Correction did not supersede once';
  assert (select measured_at = '2026-11-01 05:30:00+00' and value = 122
          from public.current_health_observations where id = '6a58c14a-4edb-44ba-a590-3fcbc945e812'),
    'Correction or UTC conversion is incorrect';
  assert (select value = 5.50 and unit = 'mmol/L' and glucose_mg_dl = 99.088
                 and glucose_conversion_version = 'glucose-molar-mass-v1' and recorded_at > measured_at
          from public.health_observations where id = '6a58c14a-4edb-44ba-a590-3fcbc945e813'),
    'Late glucose entry or normalization failed';
  assert (select glucose_mg_dl = 130 and glucose_conversion_version is null and minutes_after_meal = 120
          from public.health_observations where id = '6a58c14a-4edb-44ba-a590-3fcbc945e814'),
    'Original mg/dL or meal timing was changed';
  assert (select count(*) = 6 and bool_and(metadata = '{}'::jsonb) from public.audit_logs
          where resource_type = 'health_observations'), 'Each successful entry must produce one minimal audit row';
  assert exists (select 1 from public.audit_logs where action = 'HEALTH_OBSERVATION_CORRECTED'
                 and resource_id = '6a58c14a-4edb-44ba-a590-3fcbc945e812'
                 and actor_id = '6a58c14a-4edb-44ba-a590-3fcbc945e801'), 'Correction audit lost attribution';
end $$;

select pg_temp.expect_sqlstate($sql$
  insert into public.health_observations (
    replaces_id, metric_code, measured_at, measured_timezone, unit, value, diastolic, measurement_context
  ) values ('6a58c14a-4edb-44ba-a590-3fcbc945e811',
    'blood_pressure', now() - interval '1 hour', 'UTC', 'mmHg', 125, 80, 'rested')
$sql$, '23505');

do $$
declare
  invalid_reading record;
begin
  for invalid_reading in select * from (values
    ('blood_pressure', 'mmHg', 110::numeric, null::integer, 'rested', null::integer),
    ('blood_pressure', 'mmHg', 80, 110, 'rested', null),
    ('blood_glucose', 'mg/dL', 120, null, 'post_meal', null),
    ('blood_glucose', 'mg/dL', 120, null, 'fasting', 30),
    ('blood_glucose', 'mg/L', 120, null, 'random', null),
    ('blood_glucose', 'mg/dL', 'NaN'::numeric, null, 'random', null)
  ) as v(metric, unit, value, diastolic, context, minutes_after_meal) loop
    begin
      insert into public.health_observations (
        metric_code, measured_at, measured_timezone, unit, value, diastolic,
        measurement_context, minutes_after_meal
      ) values (invalid_reading.metric, now(), 'UTC', invalid_reading.unit,
        invalid_reading.value, invalid_reading.diastolic, invalid_reading.context,
        invalid_reading.minutes_after_meal);
      raise exception 'Invalid measurement was accepted';
    exception when check_violation then null;
    end;
  end loop;
end $$;

select pg_temp.expect_sqlstate($sql$
  insert into public.health_observations (metric_code, measured_at, measured_timezone, unit, value, measurement_context)
  values ('blood_glucose', now() + interval '1 hour', 'UTC', 'mg/dL', 120, 'random')
$sql$, '23514');
select pg_temp.expect_sqlstate($sql$
  insert into public.health_observations (metric_code, measured_at, measured_timezone, unit, value, measurement_context)
  values ('blood_glucose', now(), 'Invalid/Zone', 'mg/dL', 120, 'random')
$sql$, '22023');
select pg_temp.expect_sqlstate('update public.health_observations set value = 200', '42501');
select pg_temp.expect_sqlstate('delete from public.health_observations', '42501');

set local request.jwt.claim.sub = '6a58c14a-4edb-44ba-a590-3fcbc945e802';
do $$ begin
  assert (select count(*) = 0 from public.health_observations), 'Patient B sees Patient A''s revisions';
  assert (select count(*) = 0 from public.current_health_observations), 'View leaks Patient A''s data';
end $$;
select pg_temp.expect_sqlstate($sql$
  insert into public.health_observations (
    patient_id, metric_code, measured_at, measured_timezone, unit, value, measurement_context
  ) values ('6a58c14a-4edb-44ba-a590-3fcbc945e801', 'blood_glucose', now(), 'UTC', 'mg/dL', 120, 'random')
$sql$, '42501');
select pg_temp.expect_sqlstate($sql$
  insert into public.health_observations (
    replaces_id, metric_code, measured_at, measured_timezone, unit, value, diastolic, measurement_context
  ) values ('6a58c14a-4edb-44ba-a590-3fcbc945e812', 'blood_pressure', now(), 'UTC', 'mmHg', 120, 80, 'rested')
$sql$, '23503');

set local request.jwt.claim.sub = '6a58c14a-4edb-44ba-a590-3fcbc945e803';
do $$ begin
  assert (select count(*) = 0 from public.current_health_observations), 'Doctor sees clinical data';
end $$;
select pg_temp.expect_sqlstate($sql$
  insert into public.health_observations (metric_code, measured_at, measured_timezone, unit, value, measurement_context)
  values ('blood_glucose', now(), 'UTC', 'mg/dL', 120, 'random')
$sql$, '42501');

set local request.jwt.claim.sub = '6a58c14a-4edb-44ba-a590-3fcbc945e804';
do $$ begin
  assert (select count(*) = 0 from public.health_observations), 'Admin sees clinical data';
end $$;

set local role anon;
select pg_temp.expect_sqlstate('select * from public.health_observations', '42501');
select pg_temp.expect_sqlstate('select * from public.current_health_observations', '42501');

rollback;
