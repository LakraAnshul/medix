-- Patient-reported monitoring preferences. Tracking status does not describe
-- whether a condition has been diagnosed or resolved.
create table public.patient_conditions (
  id uuid not null default gen_random_uuid(),
  patient_id uuid not null default auth.uid()
    references public.patient_profiles (user_id) on delete restrict,
  condition_code text not null check (condition_code in ('hypertension', 'diabetes')),
  tracking_active boolean not null default true,
  onset_date date check (isfinite(onset_date)),
  notes text check (char_length(notes) <= 1000 and notes ~ '[^[:space:]]'),
  created_at timestamptz not null default clock_timestamp(),
  updated_at timestamptz not null default clock_timestamp(),
  primary key (patient_id, condition_code),
  unique (id)
);

alter table public.patient_conditions enable row level security;
revoke all on public.patient_conditions from public, anon, authenticated, service_role;
grant select on public.patient_conditions to authenticated;
grant insert (condition_code, tracking_active, onset_date, notes) on public.patient_conditions to authenticated;
grant update (tracking_active, onset_date, notes) on public.patient_conditions to authenticated;

create policy patient_conditions_select_own on public.patient_conditions
  for select to authenticated
  using (patient_id = (select auth.uid()) and (select public.current_app_role()) = 'patient');

create policy patient_conditions_insert_own on public.patient_conditions
  for insert to authenticated with check (
    patient_id = (select auth.uid()) and (select public.current_app_role()) = 'patient'
  );

create policy patient_conditions_update_own on public.patient_conditions
  for update to authenticated
  using (patient_id = (select auth.uid()) and (select public.current_app_role()) = 'patient')
  with check (patient_id = (select auth.uid()) and (select public.current_app_role()) = 'patient');

create function health_private.validate_patient_condition()
returns trigger language plpgsql set search_path = '' as $$
begin
  -- A date-only value may already be tomorrow in the patient's time zone.
  if new.onset_date > (current_timestamp at time zone 'Pacific/Kiritimati')::date then
    raise exception 'Onset date must not be in the future.' using errcode = '22023';
  end if;
  if tg_op = 'UPDATE' then
    if new is not distinct from old then return null; end if;
    new.updated_at := clock_timestamp();
  end if;
  return new;
end;
$$;

create function health_private.audit_patient_condition()
returns trigger language plpgsql security definer set search_path = '' as $$
begin
  perform public.record_audit(
    case tg_op when 'INSERT' then 'PATIENT_CONDITION_ADDED' else 'PATIENT_CONDITION_UPDATED' end,
    'patient_conditions', new.id
  );
  return new;
end;
$$;

revoke all on function health_private.validate_patient_condition(), health_private.audit_patient_condition()
  from public, anon, authenticated, service_role;

create trigger patient_conditions_validate before insert or update on public.patient_conditions
  for each row execute function health_private.validate_patient_condition();
create trigger patient_conditions_audit after insert or update on public.patient_conditions
  for each row execute function health_private.audit_patient_condition();
