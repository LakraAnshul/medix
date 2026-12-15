-- A dashboard fixture kept separate from journal readings, reports and sharing.
create table public.patient_dashboard_demo_days (
  patient_id uuid not null references public.patient_profiles (user_id) on delete cascade,
  demo_date date not null check (isfinite(demo_date)),
  systolic integer not null check (systolic between 1 and 999),
  diastolic integer not null check (diastolic between 1 and systolic - 1),
  fasting_glucose integer not null check (fasting_glucose between 1 and 9999),
  pre_meal_glucose integer not null check (pre_meal_glucose between 1 and 9999),
  post_meal_glucose integer not null check (post_meal_glucose between 1 and 9999),
  random_glucose integer not null check (random_glucose between 1 and 9999),
  symptom_entries smallint not null check (symptom_entries >= 0),
  medication_entries smallint not null check (medication_entries >= 0),
  primary key (patient_id, demo_date)
);

comment on table public.patient_dashboard_demo_days is
  'Synthetic fixture for the patient dashboard preview. Excluded from the health journal and appointment sharing.';

alter table public.patient_dashboard_demo_days enable row level security;
revoke all on public.patient_dashboard_demo_days from public, anon, authenticated, service_role;
grant select on public.patient_dashboard_demo_days to authenticated;

create policy patient_dashboard_demo_days_select_own on public.patient_dashboard_demo_days
  for select to authenticated using (
    patient_id = (select auth.uid()) and (select public.current_app_role()) = 'patient'
  );
