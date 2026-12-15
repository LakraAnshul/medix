-- Time-limited sharing of current readings with the doctor on an appointment.
-- The share covers readings only and never grants direct journal table access.
create table public.appointment_health_shares (
  id uuid primary key default gen_random_uuid(),
  appointment_id uuid not null references public.appointments (id) on delete restrict,
  patient_id uuid not null references public.profiles (id) on delete restrict,
  doctor_id uuid not null references public.doctor_profiles (user_id) on delete restrict,
  granted_at timestamptz not null,
  expires_at timestamptz not null check (expires_at > granted_at),
  revoked_at timestamptz check (revoked_at >= granted_at)
);

create unique index appointment_health_shares_one_open_idx
  on public.appointment_health_shares (appointment_id) where revoked_at is null;
create index appointment_health_shares_history_idx
  on public.appointment_health_shares (appointment_id, granted_at desc);

alter table public.appointment_health_shares enable row level security;
revoke all on public.appointment_health_shares from public, anon, authenticated, service_role;
grant select on public.appointment_health_shares to authenticated;

create policy appointment_health_shares_patient_history on public.appointment_health_shares
  for select to authenticated using (
    (select public.current_app_role()) = 'patient'
    and patient_id = (select auth.uid())
    and exists (
      select 1 from public.appointments as appt
      where appt.id = appointment_health_shares.appointment_id
        and appt.patient_id = appointment_health_shares.patient_id
        and appt.doctor_id = appointment_health_shares.doctor_id
    )
  );

create function public.set_appointment_health_sharing(p_appointment_id uuid, p_share boolean)
returns void language plpgsql security definer set search_path = '' as $$
declare
  appt public.appointments%rowtype;
  existing public.appointment_health_shares%rowtype;
  changed_id uuid;
  changed_at timestamptz;
begin
  if public.current_app_role() is distinct from 'patient' or p_share is null then
    raise exception 'This appointment is unavailable.' using errcode = '42501';
  end if;

  select a.* into appt from public.appointments as a
  where a.id = p_appointment_id and a.patient_id = (select auth.uid()) for update;
  if not found then raise exception 'This appointment is unavailable.' using errcode = '42501'; end if;
  changed_at := clock_timestamp();

  if not p_share then
    update public.appointment_health_shares set revoked_at = changed_at
    where appointment_id = appt.id and patient_id = appt.patient_id and revoked_at is null returning id into changed_id;
    if found then
      perform public.record_audit('APPOINTMENT_HEALTH_SHARE_REVOKED', 'appointment_health_shares', changed_id);
    end if;
    return;
  end if;

  if appt.status not in ('confirmed', 'completed') or not public.is_verified_doctor(appt.doctor_id) then
    raise exception 'This appointment is unavailable.' using errcode = '42501';
  end if;

  select s.* into existing from public.appointment_health_shares as s
  where s.appointment_id = appt.id and s.revoked_at is null;
  if found then
    if existing.expires_at > changed_at and existing.patient_id = appt.patient_id
      and existing.doctor_id = appt.doctor_id then return; end if;
    update public.appointment_health_shares set revoked_at = changed_at where id = existing.id;
  end if;

  insert into public.appointment_health_shares (appointment_id, patient_id, doctor_id, granted_at, expires_at)
  values (appt.id, appt.patient_id, appt.doctor_id, changed_at, changed_at + interval '168 hours') returning id into changed_id;
  perform public.record_audit('APPOINTMENT_HEALTH_SHARE_GRANTED', 'appointment_health_shares', changed_id);
end;
$$;

create function public.read_appointment_health_readings(p_appointment_id uuid)
returns table (
  id uuid, metric_code text, measured_at timestamptz, measured_timezone text,
  unit text, value numeric, diastolic integer, pulse integer, measurement_context text, minutes_after_meal integer
)
language plpgsql security definer set search_path = '' as $$
declare
  appt public.appointments%rowtype;
  share_id uuid;
  read_at timestamptz;
begin
  if public.current_app_role() is distinct from 'doctor' or not public.is_verified_doctor((select auth.uid())) then
    raise exception 'Readings are not shared for this appointment.' using errcode = '42501';
  end if;

  select a.* into appt from public.appointments as a
  where a.id = p_appointment_id and a.doctor_id = (select auth.uid())
    and a.status in ('confirmed', 'completed') for share;
  if not found then raise exception 'Readings are not shared for this appointment.' using errcode = '42501'; end if;

  read_at := clock_timestamp();
  select s.id into share_id from public.appointment_health_shares as s
  where s.appointment_id = appt.id and s.patient_id = appt.patient_id and s.doctor_id = appt.doctor_id
    and s.revoked_at is null and s.expires_at > read_at;
  if not found then raise exception 'Readings are not shared for this appointment.' using errcode = '42501'; end if;

  perform public.record_audit('APPOINTMENT_HEALTH_READINGS_VIEWED', 'appointment_health_shares', share_id);
  return query
    select r.id, r.metric_code, r.measured_at, r.measured_timezone, r.unit, r.value,
           r.diastolic, r.pulse, r.measurement_context, r.minutes_after_meal
    from public.current_health_observations as r
    where r.patient_id = appt.patient_id and r.measured_at >= read_at - interval '720 hours' and r.measured_at <= read_at
    order by r.measured_at desc, r.id desc limit 200;
end;
$$;

revoke all on function public.set_appointment_health_sharing(uuid, boolean), public.read_appointment_health_readings(uuid)
  from public, anon, authenticated, service_role;
grant execute on function public.set_appointment_health_sharing(uuid, boolean), public.read_appointment_health_readings(uuid)
  to authenticated;
