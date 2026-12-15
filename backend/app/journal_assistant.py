"""A bounded journal report. Statistics and medical wording are application-controlled."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from statistics import mean
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .llm import LLMError, LLMExtractor

HISTORY_DAYS = 90
WEEK = 7
MIN_DAYS = 4
Focus = Literal["overview", "glucose", "pressure", "medication", "tests", "doctor", "logs"]


class JournalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    time_zone: str = Field(min_length=1, max_length=80)
    focus: Focus = "overview"
    change_date: date | None = None
    use_ai: bool = False
    all_history: bool = False
    source: Literal["journal", "presentation"] = "journal"
    report_days: Literal[7, 14, 30, 90] = 14
    fasting_low: int | None = Field(default=None, ge=1, le=999)
    fasting_high: int | None = Field(default=None, ge=1, le=999)

    @model_validator(mode="after")
    def validate_target(self):
        if (self.fasting_low is None) != (self.fasting_high is None) or (
            self.fasting_low is not None and self.fasting_low >= self.fasting_high
        ):
            raise ValueError("Enter both fasting target limits in order.")
        return self


class EvidenceFocus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index: int = Field(strict=True, ge=0)


def _timestamp(value: str, zone: ZoneInfo) -> datetime:
    return datetime.fromisoformat(value).astimezone(zone)


def _daily_values(readings: list[dict], zone: ZoneInfo) -> dict:
    values = defaultdict(lambda: defaultdict(list))
    for row in readings:
        day = _timestamp(row["measured_at"], zone).date()
        context = row["measurement_context"]
        if row["metric_code"] == "blood_pressure":
            # Compare technique/activity contexts separately, as with glucose.
            for component, field in (("systolic", "value"), ("diastolic", "diastolic")):
                if row[field] is not None:
                    values[("pressure", component, context)][day].append(float(row[field]))
        elif row["metric_code"] == "blood_glucose" and row["glucose_mg_dl"] is not None:
            timing = row["minutes_after_meal"] if context == "post_meal" else None
            values[("glucose", context, timing)][day].append(float(row["glucose_mg_dl"]))
    return values


GLUCOSE_LABELS = {"fasting": "Fasting glucose", "pre_meal": "Glucose before meals", "random": "Random glucose",
                  "other": "Glucose with other context"}
PRESSURE_CONTEXTS = {"rested": "rested", "after_activity": "after activity", "other": "other context", "unspecified": "context unspecified"}


def _compare(daily: dict, before: date, after: date) -> list[dict]:
    summaries = []
    for (kind, context, timing), days in daily.items():
        windows = [[mean(samples) for day, samples in days.items() if start <= day < start + timedelta(days=WEEK)]
                   for start in (before, after)]
        older, newer = windows
        if not older and not newer:
            continue
        if kind == "pressure":
            label = f"{context.capitalize()} pressure ({PRESSURE_CONTEXTS.get(timing, 'context unspecified')})"
        else:
            label = f"Glucose {timing} min after meals" if context == "post_meal" else GLUCOSE_LABELS.get(context, "Glucose")
        summaries.append({
            "kind": kind, "label": label, "unit": "mg/dL" if kind == "glucose" else "mmHg",
            "before_days": len(older), "after_days": len(newer),
            "before_mean": round(mean(older), 1) if older else None,
            "after_mean": round(mean(newer), 1) if newer else None,
            "after_min": round(min(newer), 1) if newer else None,
            "after_max": round(max(newer), 1) if newer else None,
            "change": round(mean(newer) - mean(older), 1) if len(older) >= MIN_DAYS and len(newer) >= MIN_DAYS else None,
        })
    return sorted(summaries, key=lambda item: (item["change"] is None, -item["after_days"], item["label"]))


def generate_facts(readings: list[dict], events: list[dict], today: date, zone: ZoneInfo, change_date: date | None, all_history: bool = False) -> dict:
    daily = _daily_values(readings, zone)
    previous = today - timedelta(days=2 * WEEK)
    recent = today - timedelta(days=WEEK)
    if change_date:
        before_change = change_date - timedelta(days=WEEK)
        after_change = change_date + timedelta(days=1)
        # Never compare a partial current day or a date in the future.
        medicine = _compare({series: {day: values for day, values in windows.items() if day < today}
                             for series, windows in daily.items()}, before_change, after_change)
    else:
        medicine = None
    counts = Counter(row["adherence_status"] for row in events if row["kind"] == "medication")
    first = today - timedelta(days=HISTORY_DAYS - 1)
    if all_history:
        first = min([today, *(_timestamp(row['measured_at'], zone).date() for row in readings),
                     *(_timestamp(row['occurred_at'], zone).date() for row in events)])
    return {
        "from": first.isoformat(), "through": today.isoformat(),
        "recent_from": recent.isoformat(), "previous_from": previous.isoformat(),
        "minimum_days": MIN_DAYS, "readings": len(readings),
        "glucose_readings": sum(row['metric_code'] == 'blood_glucose' for row in readings),
        "pressure_readings": sum(row['metric_code'] == 'blood_pressure' for row in readings),
        "symptoms": sum(row["kind"] == "symptom" for row in events),
        "medication": {key: counts[key] for key in ("taken", "missed", "unsure")},
        "weekly": _compare(daily, previous, recent), "medicine": medicine,
        "change_date": change_date.isoformat() if change_date else None,
        "latest": [
            {"measured_at": row["measured_at"], "kind": row["metric_code"], "value": row["value"],
             "unit": row["unit"], "diastolic": row["diastolic"], "context": row["measurement_context"],
             "minutes_after_meal": row["minutes_after_meal"]}
            for row in sorted(readings, key=lambda row: _timestamp(row["measured_at"], zone), reverse=True)[:5]
        ],
    }


def generate_presentation_facts(days: list[dict], zone: ZoneInfo, change_date: date | None, request: JournalRequest | None = None) -> dict:
    first = min(date.fromisoformat(day["demo_date"]) for day in days)
    last = max(date.fromisoformat(day["demo_date"]) for day in days)
    if change_date and not first <= change_date <= last:
        raise ValueError("Medication date falls outside the presentation sample")
    readings, events = [], []
    for day in days:
        sample_date = date.fromisoformat(day["demo_date"])

        def at(hour: int, minute: int = 0) -> str:
            return datetime(sample_date.year, sample_date.month, sample_date.day, hour, minute, tzinfo=zone).isoformat()

        readings.append(dict(metric_code="blood_pressure", measurement_context="rested", measured_at=at(7, 30),
                             value=day["systolic"], diastolic=day["diastolic"], unit="mmHg", minutes_after_meal=None))
        for context, key, hour, minutes in (
            ("fasting", "fasting_glucose", 7, None), ("pre_meal", "pre_meal_glucose", 12, None),
            ("post_meal", "post_meal_glucose", 14, 120), ("random", "random_glucose", 17, None),
        ):
            readings.append(dict(metric_code="blood_glucose", measurement_context=context, measured_at=at(hour),
                                 value=day[key], glucose_mg_dl=day[key], diastolic=None, unit="mg/dL", minutes_after_meal=minutes))
        events.extend(dict(kind="symptom", occurred_at=at(16)) for _ in range(day["symptom_entries"]))
        events.extend(dict(kind="medication", adherence_status="taken", occurred_at=at(9)) for _ in range(day["medication_entries"]))
    # The latest seeded date is complete even if opened later or in another time zone.
    facts = generate_facts(readings, events, last + timedelta(days=1), zone, change_date, all_history=True)
    facts.update(source="presentation", through=last.isoformat(),
                 suggested_change_date=(last - timedelta(days=9)).isoformat() if last - first >= timedelta(days=16) else None)
    if request:
        facts["summary"] = plain_summary(readings, events, last + timedelta(days=1), zone, request)
    return facts


def plain_summary(readings: list[dict], events: list[dict], today: date, zone: ZoneInfo, request: JournalRequest) -> dict:
    start = today - timedelta(days=request.report_days)
    end = today - timedelta(days=1)
    daily = _daily_values(readings, zone)
    glucose = {key: {day: mean(values) for day, values in samples.items() if start <= day <= end}
               for key, samples in daily.items() if key[0] == "glucose"}
    half = request.report_days // 2
    required = min(half, MIN_DAYS)
    comparisons = []
    for (_, context, timing), days in glucose.items():
        first = [value for day, value in days.items() if day < start + timedelta(days=half)]
        last = [value for day, value in days.items() if day >= today - timedelta(days=half)]
        if len(first) >= required and len(last) >= required:
            name = f"Glucose {timing} minutes after meals" if context == "post_meal" else GLUCOSE_LABELS.get(context, "Glucose")
            comparisons.append((context, name, round(mean(first), 1), round(mean(last), 1)))
    comparisons.sort(key=lambda item: (item[0] != "fasting", item[1]))
    trends = [name + (f" averaged {before:g} mg/dL in the first {half} days and {after:g} mg/dL in the last {half}." if before == after else
                      f" was {'higher' if after > before else 'lower'} at the end: {after:g} mg/dL on average, compared with {before:g} mg/dL at the start.")
              for _, name, before, after in comparisons[:2]]
    rose = any(after > before for _, _, before, after in comparisons)
    fell = any(after < before for _, _, before, after in comparisons)
    if rose and fell:
        trends.insert(0, "Glucose moved in different directions depending on when it was measured.")
    if not trends:
        trends = (["No glucose readings were recorded in these completed days."] if not any(glucose.values()) else
                  [f"There aren’t enough readings taken under the same conditions to tell whether glucose rose or fell. This comparison needs at least {required} measured days at each end of the period."])

    fasting = [float(row['glucose_mg_dl']) for row in readings if row['metric_code'] == 'blood_glucose'
               and row['measurement_context'] == 'fasting' and row['glucose_mg_dl'] is not None
               and start <= _timestamp(row['measured_at'], zone).date() <= end]
    low = high = 0
    if request.fasting_low is None:
        target = "A rise or fall alone doesn’t show whether glucose is at a healthy level. If your care team gave you a fasting target, enter it to check the recorded readings against it."
    elif not fasting:
        target = "There are no fasting readings in this period to compare with the target you entered."
    else:
        low = sum(value < request.fasting_low for value in fasting)
        high = sum(value > request.fasting_high for value in fasting)
        result = "Some fasting readings were outside your target." if low or high else "All recorded fasting readings were within your target."
        target = (f"{result} {len(fasting) - low - high} of {len(fasting)} fasting readings were within the target you entered "
                  f"({request.fasting_low}–{request.fasting_high} mg/dL). {high} were above it and {low} were below it.")

    if not comparisons:
        takeaway = "There aren’t enough comparable readings to tell whether your glucose rose or fell."
    elif rose and fell:
        takeaway = "Some glucose averages rose and others fell, depending on when you measured."
    elif rose:
        takeaway = "Your recorded glucose averages were higher at the end of this period."
    elif fell:
        takeaway = "Your recorded glucose averages were lower at the end of this period."
    else:
        takeaway = "Your comparable glucose averages were the same at the start and end of this period."
    symptom_days = sum(row['kind'] == 'symptom' and start <= _timestamp(row['occurred_at'], zone).date() <= end for row in events)
    has_target_comparison = request.fasting_low is not None and bool(fasting)
    if has_target_comparison:
        takeaway += (" Some fasting readings were outside the target you entered." if low or high else
                     " Every recorded fasting reading was within the target you entered.")
    elif comparisons:
        takeaway += " Your personal glucose target would help put these numbers in context."

    if low + high >= 2 or symptom_days:
        takeaway += " Share the readings and any symptoms with your care team, especially if readings keep falling outside your target or symptoms are new."
    elif has_target_comparison and not (low or high) and comparisons and not rose:
        takeaway += " Follow your current care plan and bring the log to your next routine review. Contact your care team sooner if readings repeatedly fall outside your target or new symptoms appear."
    else:
        takeaway += " Keep following your care plan. If readings repeatedly fall outside your target or you develop new symptoms, contact your care team."
    takeaway += " At your next review, ask whether an A1C (HbA1c) test is due."

    follow_up = ("Contact your care team to review these readings if they are repeatedly outside your target, or if you have new symptoms."
                 if low + high >= 2 or symptom_days else
                 "If you have questions about the pattern or readings repeatedly outside your target, share the report with your care team.")
    return {
        "from": start.isoformat(), "through": end.isoformat(), "days": request.report_days,
        "takeaway": takeaway,
        "trend": " ".join(trends), "target": target, "follow_up": follow_up,
        "tests": "Ask your clinician whether an A1C (HbA1c) test or a routine review is due. Home readings alone don’t show which tests you need or how soon.",
        "next_steps": "Keep recording when you measured and any symptoms. Follow your existing care plan and check with your prescriber before changing medication. The journal describes recorded readings and cannot confirm your overall health.",
    }


GUIDES = {
    "doctor": "Contact your clinician if readings repeatedly fall outside your personal targets, symptoms develop, or the pattern changed after a prescription change. Bring the readings, meal timing and medication log. The journal cannot determine urgency from isolated readings.",
    "tests": "Ask your clinician whether HbA1c or another review is due based on your diagnosis, recent results and care plan. The journal cannot determine which test is appropriate or how urgently you need it.",
    "medication": "The before-and-after comparison shows what was recorded around the date you entered. It cannot establish whether a medicine caused the change or which medicine works better. Review the results with your prescriber before changing treatment.",
    "logs": "The counts reflect only entries you recorded. A missing entry does not show that a dose was missed or that you had no symptoms.",
    "overview": "These readings show patterns in your journal. They cannot establish your overall health or a diagnosis.",
    "glucose": "Glucose comparisons keep meal timing separate. A weekly range describes recorded values. Contact your clinician if readings repeatedly fall outside your personal targets or you have new symptoms.",
    "pressure": "Blood pressure comparisons group readings by measurement context. Check personal targets with your clinician.",
}


async def explain_journal(facts: dict, focus: Focus, use_ai: bool, llm: LLMExtractor) -> dict:
    if focus == "medication" and not facts["change_date"]:
        return {"method": "standard", "provider": None, "highlight": None,
                "guidance": "Enter the date your medicine changed. The report will compare matched readings before and after that date when both periods have enough data."}
    rows = facts["medicine"] if focus == "medication" and facts["medicine"] is not None else facts["weekly"]
    evidence = [row for row in rows if row["change"] is not None and (focus not in ("glucose", "pressure") or row["kind"] == focus)]
    method, provider, chosen = "standard", None, 0
    if evidence and use_ai and llm.configured and focus not in ("doctor", "tests", "logs"):
        safe_fields = ("kind", "label", "before_days", "after_days", "before_mean", "after_mean", "change")
        presented = evidence[:12]
        payload = {"question_category": focus, "evidence": [
            {"index": index, **{key: row[key] for key in safe_fields}} for index, row in enumerate(presented)
        ]}

        def parse(raw: str) -> int:
            try:
                index = EvidenceFocus.model_validate_json(raw).index
            except ValidationError as error:
                raise LLMError("invalid evidence selection") from error
            if index >= len(presented):
                raise LLMError("evidence index out of range")
            return index

        try:
            chosen, provider, _ = await llm.complete_json(
                'Choose the most useful journal comparison for the question category. Prefer well-sampled comparisons. Copy the chosen row’s supplied index exactly. If there is one row, use its index. Return only a JSON object with one field, "index", set to that integer. Do not assess severity, diagnose, or recommend care.', payload, parse,
            )
            method = "ai"
        except LLMError:
            pass
    highlight = evidence[chosen] if evidence and focus not in ("doctor", "tests", "logs") else None
    guidance = GUIDES[focus]
    if not evidence and focus in ("overview", "glucose", "pressure", "medication"):
        guidance = f"There aren’t enough comparable days to describe a change. {guidance}"
    return {"method": method, "provider": provider, "highlight": highlight, "guidance": guidance}
