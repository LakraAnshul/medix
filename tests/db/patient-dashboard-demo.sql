-- Isolated RLS fixture for synthetic dashboard data.
begin;
set local plpgsql.check_asserts = on;

insert into auth.users (id, email, raw_user_meta_data) values
  ('c7061de3-3ef9-4ee3-ab6f-0193429af001', 'dashboard-demo@example.invalid', '{}'),
  ('c7061de3-3ef9-4ee3-ab6f-0193429af002', 'dashboard-other@example.invalid', '{}'),
  ('c7061de3-3ef9-4ee3-ab6f-0193429af003', 'dashboard-doctor@example.invalid', '{"role":"doctor"}');

insert into public.patient_dashboard_demo_days (
  patient_id, demo_date, systolic, diastolic, fasting_glucose, pre_meal_glucose,
  post_meal_glucose, random_glucose, symptom_entries, medication_entries
)
select 'c7061de3-3ef9-4ee3-ab6f-0193429af001', date '2026-12-10' - i,
       120 + i % 8, 80, 105, 110, 145, 125, i % 2, 2
from generate_series(0,29) as i;

set local role authenticated;
set local request.jwt.claim.sub = 'c7061de3-3ef9-4ee3-ab6f-0193429af001';
do $$ begin
  assert (select count(*) = 30 from public.patient_dashboard_demo_days), 'Owner cannot see the preview';
  assert (select count(*) = 0 from public.current_health_observations), 'Demo was mixed with recorded readings';
  assert (select count(*) = 0 from public.health_journal_events), 'Demo was mixed with journal events';
  assert not has_table_privilege(current_user, 'public.patient_dashboard_demo_days', 'INSERT,UPDATE,DELETE'),
    'Dashboard fixture must be read-only';
end $$;

set local request.jwt.claim.sub = 'c7061de3-3ef9-4ee3-ab6f-0193429af002';
do $$ begin
  assert (select count(*) = 0 from public.patient_dashboard_demo_days), 'Another patient can see the preview';
end $$;

set local request.jwt.claim.sub = 'c7061de3-3ef9-4ee3-ab6f-0193429af003';
do $$ begin
  assert (select count(*) = 0 from public.patient_dashboard_demo_days), 'A doctor can see the preview';
end $$;

set local role anon;
do $$ begin
  assert not has_table_privilege(current_user, 'public.patient_dashboard_demo_days', 'SELECT');
end $$;
rollback;
