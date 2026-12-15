"""AI prioritizes approved discussion topics using synthetic aggregates only."""
from __future__ import annotations

from statistics import mean

from pydantic import BaseModel, ConfigDict, ValidationError

from .llm import LLMError, LLMExtractor

TOPICS = ("glucose_pattern", "doctor_visit", "checkup_tests", "medication_review")
PROMPT = """Rank four discussion topics for a faculty demo using synthetic glucose and blood pressure aggregates.
glucose_pattern covers meal timing and glucose context; doctor_visit covers bringing a log to a clinician;
checkup_tests covers asking if HbA1c or routine review is due; medication_review covers showing the dose log.
Return exactly a JSON object {"topics": [four topic IDs in priority order]}.
Include each allowed ID exactly once. Output no prose, severity, medical advice, urgency, or extra fields."""


class ModelRanking(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topics: list[str]


def parse_ranked_topics(content: str) -> list[str]:
    try:
        topics = ModelRanking.model_validate_json(content).topics
    except ValidationError as exc:
        raise LLMError("invalid topic ranking") from exc
    if len(topics) != len(TOPICS) or set(topics) != set(TOPICS):
        raise LLMError("invalid topic ranking")
    return topics


async def rank_demo_discussion(days: list[dict], llm: LLMExtractor) -> dict:
    if llm.configured:
        fields = ("systolic", "diastolic", "fasting_glucose", "pre_meal_glucose", "post_meal_glucose")
        averages = {field: round(mean(day[field] for day in days), 1) for field in fields}
        payload = {
            "synthetic": True, "days": len(days), "averages": averages,
            "maximum_two_hour_post_meal_glucose": max(day["post_meal_glucose"] for day in days),
            "logged_doses": sum(day["medication_entries"] for day in days), "topic_ids": TOPICS,
        }
        try:
            topics, provider, _ = await llm.complete_json(PROMPT, payload, parse_ranked_topics)
            return {"mode": "ai", "provider": provider, "topics": topics}
        except LLMError:
            pass
    return {"mode": "standard", "provider": None, "topics": list(TOPICS)}
