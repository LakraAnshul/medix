-- Patient-entered observations. Clinical rules, goals and doctor access use
-- separate authorization and are outside this migration.

create schema if not exists health_private;
revoke all on schema health_private from public, anon, authenticated, service_role;

create table public.health_observations (
  id uuid not null default gen_random_uuid(),
  patient_id uuid not null default auth.uid()
    references public.patient_profiles (user_id) on delete restrict,
  metric_code text not null check (metric_code in ('blood_pressure', 'blood_glucose')),
  source text not null default 'manual' check (source = 'manual'),
  measured_at timestamptz not null check (isfinite(measured_at)),
  measured_timezone text not null,
  recorded_at timestamptz not null default clock_timestamp(),
  replaces_id uuid,
  unit text not null,
  value numeric not null,
  diastolic integer,
  pulse integer check (pulse between 1 and 999),
  measurement_context text not null,
  minutes_after_meal integer,
  notes text check (char_length(btrim(notes)) between 1 and 1000),
  -- Keep the original value. Normalization is a separate, versioned calculation.
  glucose_mg_dl numeric generated always as (
    case when metric_code = 'blood_glucose'
      then value * case when unit = 'mmol/L' then 18.016 else 1 end
    end
  ) stored,
  glucose_conversion_version text generated always as (
    case when metric_code = 'blood_glucose' and unit = 'mmol/L' then 'glucose-molar-mass-v1' end
  ) stored,
  primary key (patient_id, id),
  constraint health_observations_patient_metric_id unique (patient_id, metric_code, id),
  constraint health_observations_replacement_owner foreign key (patient_id, metric_code, replaces_id)
    references public.health_observations (patient_id, metric_code, id),
  constraint health_observations_one_replacement unique (patient_id, replaces_id),
  constraint health_observations_distinct_replacement check (replaces_id is distinct from id),
  constraint health_observations_time_order check (measured_at <= recorded_at),
  -- These bounds specify what the entry format can represent. They are used
  -- for input validation only and are separate from clinical interpretation.
  constraint health_observations_reading_shape check (
    (metric_code = 'blood_pressure'
      and unit = 'mmHg'
      and value between 1 and 999 and value = trunc(value)
      and diastolic is not null and diastolic > 0 and diastolic < value
      and measurement_context in ('rested', 'after_activity', 'other', 'unspecified')
      and minutes_after_meal is null)
    or
    (metric_code = 'blood_glucose'
      and unit in ('mg/dL', 'mmol/L')
      and value > 0 and value <= 9999 and scale(value) <= 3
      and diastolic is null and pulse is null
      and measurement_context in ('fasting', 'pre_meal', 'post_meal', 'random', 'other')
      and ((measurement_context = 'post_meal' and minutes_after_meal is not null
            and minutes_after_meal between 1 and 1440)
           or (measurement_context <> 'post_meal' and minutes_after_meal is null)))
  )
);

comment on table public.health_observations is
  'Append-only manual observations. A correction adds a revision with replaces_id pointing to the prior entry.';
comment on column public.health_observations.glucose_conversion_version is
  'glucose-molar-mass-v1: multiply mmol/L by 18.016 using the molecular mass of glucose (180.16 g/mol).';

create index health_observations_timeline_idx
  on public.health_observations (patient_id, measured_at desc, id desc);

-- Repeated measurements with different values or contexts at the same time
-- remain distinct. Exact duplicate original submissions fail explicitly.
create unique index health_observations_duplicate_reading_idx
  on public.health_observations (
    patient_id, metric_code, measured_at, unit, value, diastolic, pulse,
    measurement_context, minutes_after_meal
  ) nulls not distinct where replaces_id is null;

alter table public.health_observations enable row level security;
revoke all on public.health_observations from public, anon, authenticated, service_role;
grant select on public.health_observations to authenticated;
grant insert (
  id, metric_code, measured_at, measured_timezone, replaces_id, unit, value,
  diastolic, pulse, measurement_context, minutes_after_meal, notes
) on public.health_observations to authenticated;

create policy health_observations_select_own on public.health_observations
  for select to authenticated
  using (patient_id = (select auth.uid()) and (select public.current_app_role()) = 'patient');

create policy health_observations_insert_own on public.health_observations
  for insert to authenticated
  with check (patient_id = (select auth.uid()) and (select public.current_app_role()) = 'patient');

create function health_private.validate_observation()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if not exists (
    select 1 from pg_catalog.pg_timezone_names as zone where zone.name = new.measured_timezone
  ) then
    raise exception 'Choose a recognized time zone.' using errcode = '22023';
  end if;

  -- Validate against a previously written row, which also prevents cycles
  -- when several revisions are submitted together in a single statement.
  if new.replaces_id is not null and not exists (
    select 1 from public.health_observations as prior
    where prior.id = new.replaces_id and prior.patient_id = new.patient_id
      and prior.metric_code = new.metric_code
  ) then
    raise exception 'The previous reading is unavailable.' using errcode = '23503';
  end if;
  return new;
end;
$$;

create function health_private.audit_observation()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  perform public.record_audit(
    case when new.replaces_id is null then 'HEALTH_OBSERVATION_RECORDED'
         else 'HEALTH_OBSERVATION_CORRECTED' end,
    'health_observations', new.id
  );
  return new;
end;
$$;

revoke all on function health_private.validate_observation(), health_private.audit_observation()
  from public, anon, authenticated, service_role;

create trigger health_observations_validate
  before insert on public.health_observations
  for each row execute function health_private.validate_observation();

create trigger health_observations_audit
  after insert on public.health_observations
  for each row execute function health_private.audit_observation();

create view public.current_health_observations with (security_invoker = true) as
select reading.*
from public.health_observations as reading
where not exists (
  select 1 from public.health_observations as correction
  where correction.replaces_id = reading.id and correction.patient_id = reading.patient_id
);

revoke all on public.current_health_observations from public, anon, authenticated, service_role;
grant select on public.current_health_observations to authenticated;
