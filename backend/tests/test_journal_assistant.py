import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
import httpx

from app.journal_assistant import JournalRequest, generate_facts, generate_presentation_facts, plain_summary
from app.main import create_app
from app.repository import SupabaseRepository
from app.security import RequestContext, authenticate
from test_api_repository import SETTINGS


ZONE = ZoneInfo('Asia/Kolkata')


def reading(day, glucose, context='fasting', minutes=None):
    return {"measured_at": f"{day.isoformat()}T08:00:00+05:30", "metric_code": "blood_glucose",
            "measurement_context": context, "minutes_after_meal": minutes, "glucose_mg_dl": glucose,
            "value": glucose, "diastolic": None, "unit": "mg/dL"}


def test_equal_day_weight_and_meal_context_isolation():
    today = date(2026, 12, 14)
    rows = []
    for offset in range(1, 15):
        day = today - timedelta(days=offset)
        rows.append(reading(day, 110 if offset <= 7 else 100))
        rows.append(reading(day, 250, 'post_meal', 120))
    rows.extend([reading(today - timedelta(days=7), 250)] * 4)
    weekly = generate_facts(rows, [], today, ZONE, None)["weekly"]
    fasting = next(row for row in weekly if row["label"] == "Fasting glucose")
    assert fasting["before_mean"] == 100 and fasting["after_mean"] == 126
    post_meal = next(row for row in weekly if '120 min' in row["label"])
    assert post_meal["after_mean"] == 250 and post_meal["change"] == 0


def test_medication_comparison_excludes_change_day_and_today_and_requires_coverage():
    today = date(2026, 12, 14)
    changed = today - timedelta(days=4)
    rows = [reading(changed - timedelta(days=offset), 103) for offset in range(1, 8)]
    rows += [reading(changed + timedelta(days=offset), 140) for offset in range(5)]
    result = generate_facts(rows, [], today, ZONE, changed)["medicine"][0]
    assert result["before_days"] == 7 and result["after_days"] == 3
    assert result["change"] is None


def test_journal_report_refuses_anonymous_requests():
    with TestClient(create_app(SETTINGS)) as client:
        assert client.post('/api/health/journal-report', json={"time_zone": "Asia/Kolkata"}).status_code == 401


def test_report_reads_only_current_journal_tables_with_the_callers_token():
    visited = set()
    def respond(request):
        assert request.headers['Authorization'] == 'Bearer fixture-token'
        assert 'notes' not in request.url.params['select'] and 'patient_id' not in request.url.params['select']
        visited.add(request.url.path.split('/')[-1])
        return httpx.Response(200, json=[])

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            repo = SupabaseRepository(client, 'https://example.supabase.co', 'fixture', 'fixture-token')
            assert await repo.journal_report_records('2026-11-01', '2026-12-14') == ([], [])

    asyncio.run(exercise())
    assert visited == {'current_health_observations', 'health_journal_events'}


def test_full_history_bounds_and_latest_readings_include_today():
    today = date(2026, 12, 14)
    report = generate_facts([reading(date(2025, 8, 1), 90), reading(today, 110)], [], today, ZONE, None, True)
    assert report['from'] == '2025-08-01'
    assert report['latest'][0]['value'] == 110
    assert report['weekly'] == []


def presentation_days():
    last = date(2026, 12, 14)
    return [dict(demo_date=(last - timedelta(days=index)).isoformat(), systolic=123, diastolic=79,
                 fasting_glucose=104, pre_meal_glucose=110, post_meal_glucose=145,
                 random_glucose=122, symptom_entries=1, medication_entries=2) for index in range(90)]


def test_presentation_sample_generates_full_windows_and_a_sample_medication_date():
    facts = generate_presentation_facts(presentation_days(), ZONE, date(2026, 12, 5))
    assert facts['source'] == 'presentation' and facts['suggested_change_date'] == '2026-12-05'
    assert (facts['from'], facts['through'], facts['readings']) == ('2026-09-16', '2026-12-14', 450)
    assert len(facts['weekly']) == 6
    assert all(row['before_days'] == 7 and row['after_days'] == 7 for row in facts['medicine'])


def test_presentation_route_uses_only_sample_source():
    async def demo():
        return presentation_days()

    app = create_app(SETTINGS)
    app.dependency_overrides[authenticate] = lambda: RequestContext(SimpleNamespace(journal_presentation_days=demo), 'owner')
    with TestClient(app) as client:
        result = client.post('/api/health/journal-report', json={'source': 'presentation', 'time_zone': 'Asia/Kolkata'})
    assert result.status_code == 200
    assert result.json()['report']['source'] == 'presentation'


def test_plain_summary_reports_target_counts_and_only_completed_selected_days():
    today = date(2026, 12, 14)
    rows = [reading(today - timedelta(days=offset), 134 if offset <= 3 else 120) for offset in range(1, 8)]
    rows += [reading(today, 400), reading(today - timedelta(days=8), 400)]
    summary = plain_summary(rows, [], today, ZONE, JournalRequest(time_zone='Asia/Kolkata', report_days=7, fasting_low=90, fasting_high=130))
    assert (summary['from'], summary['through']) == ('2026-12-07', '2026-12-13')
    assert 'higher at the end: 134 mg/dL' in summary['trend']
    assert 'higher at the end' in summary['takeaway'] and 'outside the target' in summary['takeaway']
    assert '4 of 7 fasting readings' in summary['target']
    assert '3 were above it' in summary['target']


def test_plain_summary_reports_insufficient_data_without_declaring_health_status():
    today = date(2026, 12, 14)
    summary = plain_summary([reading(today - timedelta(days=1), 110)], [], today, ZONE, JournalRequest(time_zone='Asia/Kolkata'))
    assert 'aren’t enough readings' in summary['trend']
    assert 'enough comparable readings' in summary['takeaway']
    assert 'enter it' in summary['target']
    assert 'cannot confirm your overall health' in summary['next_steps']


def test_takeaway_reports_lower_readings_and_user_entered_target():
    today = date(2026, 12, 14)
    rows = [reading(today - timedelta(days=index), 104 if index <= 7 else 115) for index in range(1, 15)]
    summary = plain_summary(rows, [], today, ZONE, JournalRequest(time_zone='Asia/Kolkata', fasting_low=80, fasting_high=130))
    assert summary['takeaway'].startswith("Your recorded glucose averages were lower at the end of this period. "
                                          "Every recorded fasting reading was within the target you entered.")
    assert 'next routine review' in summary['takeaway']
    assert 'A1C (HbA1c)' in summary['takeaway']


@pytest.mark.parametrize('enable_ai', [False, True])
def test_authenticated_report_and_minimum_provider_payload(enable_ai):
    today = datetime.now(ZONE).date()
    async def fetch(start, end):
        assert datetime.fromisoformat(start).date() == (date(1900, 1, 1) if enable_ai else today - timedelta(days=90))
        assert '+05:30' in end
        observations = [reading(today - timedelta(days=i), 110 if i < 8 else 100) for i in range(1, 15)]
        return observations, [{"kind": "medication", "adherence_status": "taken", "notes": "private notes",
                               "occurred_at": observations[0]["measured_at"]}]

    async def complete(prompt, payload, parse):
        assert enable_ai
        assert set(payload) == {"question_category", "evidence"}
        assert 'private' not in str(payload) and str(today) not in str(payload)
        return parse('{"index":0}'), 'groq', 'test'

    app = create_app(SETTINGS)
    app.dependency_overrides[authenticate] = lambda: RequestContext(SimpleNamespace(journal_report_records=fetch), 'owner')
    with TestClient(app) as client:
        app.state.llm = SimpleNamespace(configured=True, complete_json=complete)
        result = client.post('/api/health/journal-report', json={"time_zone": "Asia/Kolkata", "focus": "glucose", "use_ai": enable_ai,
                                                                 "all_history": enable_ai})
        assert client.post('/api/health/journal-report', json={"time_zone": "Asia/Kolkata", "patient_id": "other"}).status_code == 422
    assert result.status_code == 200
    response = result.json()
    assert response["report"]["medication"]["taken"] == 1
    assert response["answer"]["method"] == ('ai' if enable_ai else 'standard')
    assert response["answer"]["highlight"]["change"] == 10
