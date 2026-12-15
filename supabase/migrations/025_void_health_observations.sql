-- Each observation can be superseded once, either by a correction or by a void.
-- A shared primary key arbitrates concurrent changes even across snapshots.
lock table public.health_observations in share row exclusive mode;

create table public.health_observation_transitions (
  patient_id uuid not null default auth.uid(),
  observation_id uuid not null,
  recorded_at timestamptz not null default clock_timestamp(),
  -- NULL marks a correction. Only the private correction trigger may write it.
  void_reason text check (void_reason is null or
    (char_length(void_reason) <= 500 and void_reason ~ '[^[:space:]]')),
  primary key (patient_id, observation_id),
  foreign key (patient_id, observation_id)
    references public.health_observations (patient_id, id) on delete restrict
);

insert into public.health_observation_transitions (patient_id, observation_id, recorded_at)
select patient_id, replaces_id, recorded_at from public.health_observations where replaces_id is not null;

alter table public.health_observation_transitions enable row level security;
revoke all on public.health_observation_transitions from public, anon, authenticated, service_role;
grant select on public.health_observation_transitions to authenticated;
grant insert (observation_id, void_reason) on public.health_observation_transitions to authenticated;

create policy health_observation_transitions_select_own on public.health_observation_transitions
  for select to authenticated
  using (patient_id = (select auth.uid()) and (select public.current_app_role()) = 'patient');

create policy health_observation_transitions_void_own on public.health_observation_transitions
  for insert to authenticated with check (
    patient_id = (select auth.uid()) and (select public.current_app_role()) = 'patient'
    and void_reason is not null
  );

create function health_private.record_observation_correction()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.health_observation_transitions (patient_id, observation_id, recorded_at)
  values (new.patient_id, new.replaces_id, new.recorded_at);
  return new;
end;
$$;

create function health_private.audit_observation_void()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  perform public.record_audit('HEALTH_OBSERVATION_VOIDED', 'health_observations', new.observation_id);
  return new;
end;
$$;

revoke all on function health_private.record_observation_correction(), health_private.audit_observation_void()
  from public, anon, authenticated, service_role;

create trigger health_observations_record_correction
  after insert on public.health_observations for each row
  when (new.replaces_id is not null) execute function health_private.record_observation_correction();

create trigger health_observation_transitions_audit_void
  after insert on public.health_observation_transitions for each row
  when (new.void_reason is not null) execute function health_private.audit_observation_void();

create or replace view public.current_health_observations with (security_invoker = true) as
select reading.* from public.health_observations as reading
where not exists (
  select 1 from public.health_observation_transitions as transition
  where transition.patient_id = reading.patient_id and transition.observation_id = reading.id
);
