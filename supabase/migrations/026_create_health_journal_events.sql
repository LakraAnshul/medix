-- Patient-reported symptom and medication events share ownership and timing.
create table public.health_journal_events (
  patient_id uuid not null default auth.uid()
    references public.patient_profiles (user_id) on delete restrict,
  id uuid not null default gen_random_uuid(),
  kind text not null check (kind in ('symptom', 'medication')),
  name text not null check (char_length(name) <= 160 and name ~ '[^[:space:]]'),
  occurred_at timestamptz not null check (isfinite(occurred_at)),
  time_zone text not null,
  recorded_at timestamptz not null default clock_timestamp(),
  severity text check (severity in ('mild', 'moderate', 'severe')),
  adherence_status text check (adherence_status in ('taken', 'missed', 'unsure')),
  reported_dose text check (char_length(reported_dose) <= 120 and reported_dose ~ '[^[:space:]]'),
  notes text check (char_length(notes) <= 1000 and notes ~ '[^[:space:]]'),
  primary key (patient_id, id),
  constraint health_journal_events_time_order check (occurred_at <= recorded_at),
  constraint health_journal_events_kind_fields check (
    (kind = 'symptom' and adherence_status is null and reported_dose is null)
    or (kind = 'medication' and severity is null and adherence_status is not null)
  )
);

create index health_journal_events_timeline_idx
  on public.health_journal_events (patient_id, kind, occurred_at desc, id desc);

alter table public.health_journal_events enable row level security;
revoke all on public.health_journal_events from public, anon, authenticated, service_role;
grant select on public.health_journal_events to authenticated;
grant insert (id, kind, name, occurred_at, time_zone, severity, adherence_status, reported_dose, notes)
  on public.health_journal_events to authenticated;

create policy health_journal_events_select_own on public.health_journal_events
  for select to authenticated
  using (patient_id = (select auth.uid()) and (select public.current_app_role()) = 'patient');

create policy health_journal_events_insert_own on public.health_journal_events
  for insert to authenticated
  with check (patient_id = (select auth.uid()) and (select public.current_app_role()) = 'patient');

create function health_private.audit_journal_event()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if not exists (
    select 1 from pg_catalog.pg_timezone_names as zone where zone.name = new.time_zone
  ) then
    raise exception 'Choose a recognized time zone.' using errcode = '22023';
  end if;
  perform public.record_audit(
    case new.kind when 'symptom' then 'HEALTH_SYMPTOM_LOGGED' else 'HEALTH_MEDICATION_LOGGED' end,
    'health_journal_events', new.id
  );
  return new;
end;
$$;

revoke all on function health_private.audit_journal_event() from public, anon, authenticated, service_role;

create trigger health_journal_events_audit
  after insert on public.health_journal_events for each row
  execute function health_private.audit_journal_event();
