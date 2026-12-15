from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app.health_discussion import TOPICS, parse_ranked_topics
from app.llm import LLMError
from app.main import create_app
from app.security import RequestContext, authenticate
from test_api_repository import SETTINGS


@pytest.mark.parametrize("content", [
    '{"topics":["glucose_pattern","glucose_pattern","checkup_tests","medication_review"]}',
    '{"topics":["glucose_pattern","doctor_visit","checkup_tests","medication_review"],"advice":"change medication"}',
    '{"topics":["diagnose"]}',
])
def test_ranking_refuses_extra_fields_and_unapproved_topics(content):
    with pytest.raises(LLMError):
        parse_ranked_topics(content)


def test_demo_endpoint_requires_authentication():
    with TestClient(create_app(SETTINGS)) as client:
        assert client.post("/api/health/demo-discussion").status_code == 401


@pytest.mark.parametrize("has_demo", [True, False])
def test_demo_endpoint_returns_fallback_or_refuses_missing_demo(has_demo):
    async def days():
        return [{"systolic": 120}] if has_demo else []

    app = create_app(SETTINGS)
    app.dependency_overrides[authenticate] = lambda: RequestContext(SimpleNamespace(dashboard_demo_days=days), "test")
    with TestClient(app) as client:
        result = client.post("/api/health/demo-discussion")
    assert result.status_code == (200 if has_demo else 404)
    if has_demo:
        assert result.json() == {"mode": "standard", "provider": None, "topics": list(TOPICS)}


def test_ai_gets_only_synthetic_aggregates():
    async def days():
        return [{"systolic": 124, "diastolic": 79, "fasting_glucose": 100, "pre_meal_glucose": 106,
                 "post_meal_glucose": 151, "medication_entries": 2, "patient_id": "private"}]

    async def complete(prompt, payload, parse):
        assert payload["synthetic"] is True
        assert payload["averages"]["post_meal_glucose"] == 151
        assert "private" not in str(payload) and "patient_id" not in str(payload)
        return parse('{"topics":["doctor_visit","checkup_tests","medication_review","glucose_pattern"]}'), "groq", "demo"

    app = create_app(SETTINGS)
    app.dependency_overrides[authenticate] = lambda: RequestContext(SimpleNamespace(dashboard_demo_days=days), "test")
    with TestClient(app) as client:
        app.state.llm = SimpleNamespace(configured=True, complete_json=complete)
        result = client.post("/api/health/demo-discussion", json={"patient_id": "ignored"})
    assert result.json()["mode"] == "ai"
    assert result.json()["topics"][0] == "doctor_visit"
