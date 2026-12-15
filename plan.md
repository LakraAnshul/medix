# AI-Assisted Longitudinal Health Monitoring & Telemedicine Platform

## Master Development Plan

**Document purpose:** This is the implementation source of truth for
Codex. It describes the target product, implementation phases, quality
gates, safety requirements, and acceptance criteria.

**Project principle:** Extend the existing project safely. Do not
rebuild working modules, replace the stack, discard existing data, or
mark work complete without inspecting and testing the actual repository.

------------------------------------------------------------------------

## 1. Product vision

Build a secure, AI-assisted healthcare and telemedicine platform for
patients, doctors, and administrators. The project's main technical
contribution should be **longitudinal health monitoring and explainable
clinical decision support**, not merely appointment booking or a generic
chatbot.

A patient with a chronic condition such as hypertension or diabetes
should be able to record measurements over time, see meaningful trends
across days and months, receive a daily health summary grounded in their
own records, identify when readings warrant attention, and prepare
informed questions for a doctor. Doctors should be able to review
patient-authorized longitudinal records and provide monitoring targets
and follow-up instructions.

The platform must support telemedicine and personal health records while
making longitudinal health intelligence the central differentiator.

### Proposed project title

**AI-Assisted Longitudinal Health Monitoring and Telemedicine Platform**

Alternative: **An AI-Driven Personal Health Monitoring and Clinical
Decision Support System Using Longitudinal Patient Data**.

## 2. Existing project baseline --- verify before changing anything

The following is the last known implementation baseline from project
progress reported through **6 October 2026**. Codex must inspect the
current repository, database and deployment before relying on it. Treat
any item not verified in the current workspace as "reported previously;
verification required."

### 2.1 Reported completed foundation

-   React/TypeScript frontend and Supabase backend were already in use.
-   Supabase Auth, PostgreSQL, Row-Level Security (RLS), private storage
    and role-aware access were implemented.
-   Roles: patient, doctor and admin.
-   Existing database areas included profiles, patient profiles, doctor
    profiles, doctor credentials, doctor availability, appointments,
    consents and audit logs.
-   Twelve migrations had reportedly been applied at the time of the
    report.
-   Reported verification: 136/136 database checks; 183 security checks
    passed, 0 failed, 1 skipped; TypeScript/build checks passed.
-   Existing pages/modules reportedly included patient, doctor and admin
    dashboards; patient/doctor profiles; doctor credential submission;
    doctor availability; admin doctor review; doctor discovery and
    doctor details.
-   Login/signup already existed.
-   Existing security work reportedly covered role escalation,
    cross-tenant access, doctor self-verification, credential path
    traversal, booking constraints, double booking, forged
    fees/status/time ranges, revoked consent, forged actor IDs, JWT
    tampering, private buckets and self-prescription.
-   Do not assume all of these remain green; rerun relevant checks and
    record actual results.

### 2.2 Reported medicine-data engineering work

A medicine-data pipeline and dataset were reportedly deployed to remote
Supabase: - Four sources: Jan Aushadhi price CSV, NPPA Ceiling Price
PDF, NPPA Retail Price PDF and Pharma Sahi Daam PDF. - 7,500 source
records processed. - Reported curated data: 4,110 canonical medicines,
6,365 ingredient records, 5,527 product listings, 6,268 price records,
1,627 combination medicines, 1,654 unique base ingredients and 852
source-record links. - Reported dataset version: `p1-372bb7d5e171`. -
Reported migration: 021. - Nine table/view counts and source hashes
reportedly verified. - Forty validation checks and twelve quality gates
reportedly passed; 127 Python tests and 7 Node tests reportedly
passed. - RLS reportedly applied to eight medicine tables; curated data
was read-only for authenticated users; raw source data was restricted. -
Important data semantics: NPPA ceiling price is a regulatory maximum for
applicable scheduled medicines, not necessarily the pharmacy selling
price. NPPA retail prices are product/company-specific. Jan Aushadhi
data describes generic product/MRP. Pharma Sahi Daam data was treated as
historical/corroborating, not primary. - Some price records have
unspecified unit basis and some source records remain in a review queue.
Preserve provenance and uncertainty; do not silently invent unit
conversions or claim all records are fully verified. - A medicine
recommendation UI/backend MVP was **not confirmed complete** in the last
known report. Inspect before planning or implementing it.

### 2.3 Doctor verification integration

-   National Medical Register (NMR/NMC) was researched as a possible
    doctor verification source.
-   No confirmed public API access was established; direct endpoint
    probing without authorized credentials returned 401.
-   Do not scrape the register, bypass CAPTCHA/authentication, reuse
    browser API keys, or assume an undocumented endpoint is an approved
    integration.
-   Use the existing admin/manual credential-verification workflow
    unless an authorized documented integration is available.

### 2.4 Known possible gaps

Previously noted possible gaps included CSP, audit insert rate limiting,
erasure/anonymization workflows, runtime RLS verification coverage, and
the actual medicine recommendation user experience. Reassess rather than
assuming these are still missing.

------------------------------------------------------------------------

## 3. Target users and permissions

### Patient

-   Own and manage their profile, conditions, measurements, symptoms,
    medication logs, uploaded records, reports and alerts.
-   Discover doctors and book/manage appointments using existing
    supported flows.
-   View their own trends and daily summaries.
-   Grant, inspect and revoke doctor access/consent.
-   Ask an AI assistant questions grounded only in their authorized
    records and approved knowledge sources.
-   Never access another patient's data.

### Doctor

-   Manage profile, credentials and availability using existing
    workflows.
-   View only patients and records for which valid authorization/consent
    exists, subject to the platform's existing appointment and access
    rules.
-   Review trends, measurements, reports, medication adherence and
    patient-entered symptoms.
-   Set or update patient-specific monitoring goals and follow-up
    instructions with attribution and timestamps.
-   Add consultation notes and prescriptions only through validated,
    authorized server-side workflows.
-   AI outputs are decision support, not autonomous diagnosis or
    treatment.

### Admin

-   Manage users and platform operations within least-privilege
    boundaries.
-   Review doctor credentials and verification status.
-   Review operational/audit information without unnecessary exposure of
    sensitive clinical content.
-   No unrestricted clinical-record access by default. Any exceptional
    access must be explicitly authorized, justified, logged and visible
    according to policy.

------------------------------------------------------------------------

## 4. Target product experience

### 4.1 Patient home/dashboard

The dashboard should be clean, responsive, accessible and mobile-first.
It should answer: 1. What should I record today? 2. What has changed
recently? 3. Is anything outside my configured target or requiring
attention? 4. What should I discuss with my doctor?

Recommended sections: - Greeting and active condition cards. - "Log
today's health data" primary action. - Today's measurements and whether
data is missing. - Daily health summary with date/time and data
coverage. - Trend cards for BP, glucose, weight, heart rate and other
enabled metrics. - Alerts with severity, reason, measurement timestamp
and recommended next action. - Upcoming appointments and clinician
instructions. - Recent reports and medication/adherence logs. - Clear
empty states for new users and users with insufficient data.

Do not show fabricated example values as if they were real patient
measurements. Demo/sample data must be clearly labeled and isolated from
production records.

### 4.2 Daily health entry

Allow patients to enter supported measurements with: - Value, unit,
date/time and timezone. - Measurement context (e.g. blood glucose
fasting, before meal, 2-hour post-meal, random; BP seated/rested, arm if
relevant). - Source: manual entry, connected device (only if actually
integrated), or extracted from an uploaded document. - Optional notes
and symptoms. - Optional medication adherence and relevant lifestyle
context. - Validation feedback and correction flow. - Duplicate
detection without silently deleting legitimate repeated readings.

For blood pressure, systolic and diastolic must be stored together as
one reading, with pulse optional. Reject impossible values and flag
suspicious values for confirmation rather than silently correcting them.

For glucose, context and unit are mandatory. Never compare fasting,
random and post-meal values as if they were interchangeable. Support
mg/dL and mmol/L with explicit conversion and correct display; preserve
the original input and conversion provenance.

### 4.3 Longitudinal health history

Provide selectable time ranges: 24 hours, 7 days, 30 days, 90 days and
custom range where feasible. - Charts with clearly labeled axes, units,
timestamps and missing-data gaps. - Average/median, minimum, maximum,
range, count and measurement frequency where appropriate. - Trend
direction and variability only when sufficient valid observations
exist. - Compare the current period with a comparable prior period. -
Show target bands only when a clinician-configured target or a clearly
sourced reference range exists. - Let patients inspect the raw readings
behind a summary. - Explain that a trend is not a diagnosis and can be
affected by measurement technique, timing, medication and missing
readings.

### 4.4 Daily health report

Generate a date-specific report from actual structured records: - Data
available and missing for that day. - Measurements with values, units
and timestamps. - Comparison with patient-specific clinician-set goals,
if present. - Relevant symptoms and medication-adherence entries. -
Observed trend versus recent baseline, only if enough data exists. -
Alerts/rules triggered and why. - Practical next steps: continue
tracking, recheck according to clinician instructions, contact
clinician, or seek urgent care when a validated red-flag rule requires
it. - Questions/tests to discuss with a clinician only when supported by
relevant condition, history, due date and approved guidance. - Explicit
disclaimer and report-generation timestamp. - Source references for
guideline-backed content.

If no data was entered, say "insufficient data"; never generate a
reassuring "normal/stable" report from missing data. Reports must be
reproducible from stored inputs and versioned rule/model metadata.

### 4.5 Doctor dashboard

-   Patient list limited to valid, authorized relationships.
-   Patient overview: active conditions, patient-set context,
    clinician-set targets, recent readings, adherence, symptoms,
    uploaded records and alerts.
-   7/30/90-day trend charts and access to raw readings.
-   Daily/periodic AI summaries labeled as AI-generated observations.
-   Doctor can set target ranges, measurement frequency and follow-up
    plan with author, time, effective date and optional end date.
-   Doctor can correct/annotate a record without overwriting the
    original audit trail.
-   Clear indication of missing data, stale readings, data source and
    patient consent state.

### 4.6 Admin experience

Retain current admin doctor-review and account-management workflows. Add
only operational controls required for the new modules. Never expose
bulk patient clinical records as a convenience feature.

------------------------------------------------------------------------

## 5. Clinical scope and staged rollout

### Initial supported conditions (MVP)

1.  **Hypertension:** blood pressure (systolic/diastolic), optional
    pulse, symptoms, medication adherence and clinician-set targets.
2.  **Diabetes:** blood glucose with context and unit, optional weight,
    symptoms, medication adherence and clinician-set targets.

Design condition/metric metadata to be extensible. Do not claim complete
clinical coverage for conditions that have not been implemented and
validated.

### Future extensible condition profiles

Potential future profiles: cardiovascular disease, chronic kidney
disease, thyroid disorders, obesity and respiratory conditions.
Implement only after the MVP data model and rule framework are stable.
Each condition requires its own approved metric definitions, contextual
fields, rules, references and tests.

### Reference ranges and targets

Keep three concepts separate: - Patient-specific target
prescribed/configured by a clinician. - General reference/clinical
threshold from a documented, approved source. - Patient's own historical
baseline.

Never conflate them. A population reference range is not automatically
the correct target for an individual. Record source, version,
jurisdiction, age/clinical applicability where relevant, effective date
and reviewer for clinical rules. If no validated rule exists, show the
data and state that automated interpretation is unavailable.

------------------------------------------------------------------------

## 6. Analytics and clinical decision-support architecture

Implement a deterministic, testable pipeline:

**Patient input / report upload → validated structured observations →
longitudinal analytics → versioned clinical rule engine → AI
explanation/report → patient and doctor views.**

### Layer A: Data validation

-   Validate type, range, unit, timestamp, context, ownership and
    source.
-   Normalize timestamps to UTC for storage while preserving/displaying
    user timezone.
-   Preserve raw input and provenance where clinically relevant.
-   Flag outliers and implausible entries for user confirmation; do not
    silently discard.
-   Handle late entries, corrections, duplicates and deleted/voided
    readings explicitly.

### Layer B: Deterministic longitudinal analytics

Use conventional code/SQL, not an LLM, for calculations: - Time-window
aggregates. - Rolling averages/medians where meaningful. - Min/max/range
and standard deviation or other suitable variability measure. -
Period-over-period comparison. - Trend estimation only with sufficient
observations and reasonable time coverage. - Missingness and measurement
adherence. - Repeated out-of-target patterns. - Data freshness and
confidence/coverage.

Return a structured result including calculation method, observation
count, window, timestamps, units and limitations. Never infer a trend
from one reading. Define and test minimum sample requirements per
metric/rule.

### Layer C: Clinical rule engine

-   Versioned, deterministic rules maintained separately from UI and LLM
    prompts.
-   Apply only validated thresholds and clinician-set targets.
-   Distinguish informational, attention-needed and urgent alerts.
-   Avoid false precision and over-alerting.
-   Include the rule ID/version, triggering values, rationale, action
    text, source and timestamp.
-   Make rules configurable only by authorized roles.
-   Never let the LLM create or alter thresholds.
-   Escalation must be conservative and clear. If an emergency symptom
    is reported, do not delay care while requesting more data.

### Layer D: AI narrative/report generation

-   LLM explains already-computed, structured facts; it does not
    calculate medical statistics or independently diagnose.
-   Provide only the minimum authorized patient data needed.
-   Use structured output schema and validate every response.
-   Ground claims in provided observations and approved retrieved
    sources.
-   Separate "observed in your records", "possible explanation to
    discuss", and "not enough information".
-   Never prescribe, change doses, stop medicines, or tell a patient to
    ignore symptoms.
-   Do not fabricate lab values, medication history, tests, guideline
    citations or doctor instructions.
-   If the model/provider fails, return deterministic analytics and a
    clear "AI summary unavailable" state.
-   Guard against prompt injection in uploaded reports and retrieved
    documents; treat document content as untrusted data, not
    instructions.

### Clinical safety language

Use language such as "Your recorded readings were higher than your
clinician-set target on these dates" rather than "Your hypertension is
worsening." Prefer "may be worth discussing with your clinician" over
definitive medical conclusions. Do not promise prediction or early
diagnosis unless a separately validated model and evaluation exist.

------------------------------------------------------------------------

## 7. Tests and follow-up discussion support

Provide "Discuss with your doctor" suggestions, not automatic test
orders. - Suggestions must be condition- and history-aware, date-aware,
sourced and phrased as discussion prompts. - Examples that may be
relevant for a clinician to consider depending on history and guideline
schedule: HbA1c, kidney function/electrolytes, urine
albumin-to-creatinine ratio, lipid profile, or thyroid tests when
clinically indicated. - Do not imply every patient needs every test or
that a test is overdue unless a validated schedule and patient-specific
context support that conclusion. - Show why a suggestion appeared, its
source, and "confirm with your clinician". - Never order tests, book
procedures or alter treatment automatically.

------------------------------------------------------------------------

## 8. Medicine information and alternatives

Preserve the existing medicine dataset and its source lineage. If a
medicine search/alternative feature is incomplete, implement a cautious
information lookup: - Search by medicine/brand/ingredient/strength/form
where supported. - Match generic alternatives by active ingredient(s),
strength, dosage form and combination composition; do not treat similar
names as equivalent. - Show source, price type, unit basis, date and
limitations. - Clearly distinguish Jan Aushadhi MRP, NPPA ceiling price
and product-specific retail price. - Do not calculate savings where unit
basis, pack size, strength or price comparability is unknown. - Do not
recommend starting, stopping, substituting or changing prescription
medicines. - Display "ask your doctor/pharmacist before substituting". -
Avoid claiming availability at a nearby store unless a live inventory
source is integrated. - Keep medicine data read-only to normal users and
retain source provenance. - Add search tests for salts, spelling
variants, combination products, missing strengths, dosage forms, units,
duplicate brands and ambiguous matches.

------------------------------------------------------------------------

## 9. Personal health records and document handling

-   Allow authorized upload of lab reports and relevant medical
    documents to private storage.
-   Validate MIME type, extension, size and actual file signature;
    reject executable/unsafe files.
-   Use private buckets and short-lived signed access only after
    authorization.
-   OCR/extraction must produce a reviewable draft, not silently write
    unverified values into the patient's timeline.
-   Preserve document source, upload time, uploader, extracted
    text/fields, confidence and patient/clinician confirmation status.
-   Support poor-quality scans, rotated pages, multiple pages,
    Hindi/English text if the existing stack supports it, missing units,
    reference ranges, decimal confusion and OCR uncertainty.
-   Never infer missing units or reference ranges. Ask for confirmation
    or mark unknown.
-   Keep original document immutable; corrections create a new version
    or annotation and audit event.

------------------------------------------------------------------------

## 10. AI health assistant / RAG

-   The assistant must answer from approved medical knowledge sources
    and the current user's authorized records only.
-   Cite source title/date/section or document identifier in answers.
-   Clearly separate general education from patient-specific
    observations.
-   If evidence is missing, say so.
-   Do not diagnose, prescribe, change doses or provide a false sense of
    certainty.
-   Detect emergency/red-flag language and show the configured
    urgent-care guidance immediately.
-   Do not expose another user's records, system prompts, secrets or
    internal retrieval content.
-   Treat uploaded documents, user text and retrieved passages as
    untrusted; defend against prompt injection.
-   Keep conversation history scoped to the authenticated patient and
    apply retention/privacy policy.
-   If retrieval fails, do not invent citations.

------------------------------------------------------------------------

## 11. Telemedicine and existing platform capabilities

Retain and regression-test existing: - Authentication and role-based
dashboards. - Doctor profile, credentials and admin verification. -
Doctor availability and discovery. - Appointment booking and conflict
prevention. - Consent and audit workflows. - Existing video consultation
functionality if present.

If a capability is not currently implemented, do not fake a successful
integration. Add a clear "not configured" state and document required
provider credentials/approval. Appointment status transitions, time
zones, cancellation, rescheduling, double booking, doctor availability
changes and expired consent must be handled server-side.

------------------------------------------------------------------------

## 12. Suggested data model --- adapt to existing schema

Do not blindly create duplicate tables. Inspect current migrations and
naming conventions, then design additive migrations. Suggested logical
entities:

-   `patient_conditions`: patient, condition code/name, status, onset
    date, notes, created/updated metadata.
-   `metric_definitions`: metric code, label, unit, allowed units, data
    type, context requirements, validation metadata.
-   `health_metrics` / `health_observations`: patient, metric, value,
    unit, measured_at, recorded_at, context, source, status, notes,
    created_by.
-   `health_goals`: patient, metric/condition, target bounds, unit,
    authoring clinician, effective dates, rationale, status.
-   `medication_logs`: medication reference/text, dose as recorded,
    taken/missed status, timestamp, source; do not prescribe through
    this table.
-   `symptom_logs`: symptom, severity as patient-reported, onset/time,
    notes, red-flag review status.
-   `patient_baselines`: derived metric/window, sample count, method,
    calculated_at, version; recomputable.
-   `health_reports`: patient, date/window, structured findings,
    narrative, rule/model/prompt version, status, created_at.
-   `health_alerts`: patient, rule/version, severity, trigger facts,
    message, status, acknowledged_at, resolved_at.
-   `clinical_recommendations`: patient, suggestion type, rationale,
    source, due/validity context, clinician review state.
-   Optional `report_extractions`: document ID, extracted fields,
    confidence, review status, extraction version.

Every clinical record needs ownership, timestamps, source/provenance and
auditability. Prefer soft-void/correction events over destructive
mutation for clinical observations. Define foreign keys, constraints,
indexes and retention rules. Use migration rollback/forward strategy
consistent with the existing project.

------------------------------------------------------------------------

## 13. Security, privacy and compliance engineering

Security is a release gate, not a later polish task. - Enforce least
privilege and server-side authorization on every read/write. - RLS must
prevent cross-patient reads/writes, including nested relations, RPCs,
views and storage objects. - Never trust client-supplied `patient_id`,
role, actor ID, fee, doctor verification state, consent state or
appointment status. Derive identity from authenticated server context
and validate all transitions. - Doctors can access patient health
records only under a valid authorization/consent policy. Test consent
revocation and expiry immediately. - Admin access must be narrow,
auditable and justified. - Keep service-role keys and AI provider keys
server-side only; never expose them in browser bundles, logs or Git. -
Validate and sanitize inputs; rate-limit sensitive endpoints; protect
against IDOR, SQL injection, XSS, CSRF where applicable, SSRF, prompt
injection, file upload attacks and abuse. - Avoid logging full medical
records, access tokens, passwords or API keys. - Add audit events for
access, creation, update, correction, export, consent changes and
privileged actions, while minimizing sensitive payloads. - Add
CSP/security headers and rate limiting if absent and appropriate for the
existing deployment. - Provide data export/deletion/anonymization
workflows only after assessing legal/academic requirements and
preserving required audit integrity. - Do not claim legal/medical
regulatory compliance unless it has been assessed and evidenced.
Document privacy assumptions and limitations.

------------------------------------------------------------------------

## 14. Edge-case catalogue --- implement and test

### Identity, authorization and consent

-   Unauthenticated requests; expired/revoked JWT; forged role; patient
    ID tampering.
-   Patient A attempts to read/write Patient B's data through UI, API,
    RPC, search, chart, report, export or storage URL.
-   Doctor attempts access without relationship/consent; consent revoked
    during an open session; expired consent; access to only some
    categories.
-   Doctor account pending, rejected, suspended or verification expired.
-   Admin tries to access clinical details outside permitted workflow.
-   Concurrent consent changes and data requests.

### Measurements and time

-   Empty, null, non-numeric, negative, zero, extreme, malformed and
    out-of-range values.
-   Systolic lower than diastolic; only one BP component; duplicate
    submission; same timestamp with multiple legitimate readings.
-   Wrong unit; unit conversion; missing glucose context;
    fasting/post-meal/random misclassification.
-   Future timestamp; very old timestamp; timezone/DST boundary;
    midnight; late-entered measurement; device clock drift.
-   Rapid repeated readings; measurement taken during exercise/illness;
    suspicious outlier; corrected reading; voided reading.
-   Sparse data, no data, one reading, irregular sampling, long gaps,
    inconsistent frequency.
-   Data from different sources and conflicting values.
-   Missing symptoms/medication data must not be interpreted as "no
    symptoms" or "adherent".

### Analytics and reports

-   One reading cannot establish a trend.
-   Insufficient sample count/time coverage; missing days; duplicate
    observations; outlier sensitivity.
-   Period comparison with unequal data coverage.
-   Metric/unit mismatch; context mismatch; stale baseline; clinician
    target changes mid-window.
-   Patient changes timezone; report regenerated after correction;
    rule/model version changes.
-   AI provider timeout, malformed JSON, hallucinated value, unsupported
    citation, empty response or unsafe output.
-   AI summary must not contradict deterministic rule result; on
    conflict, suppress narrative and show deterministic result plus an
    error.
-   No data must produce an insufficient-data report, not a normal
    report.

### Alerts and clinical safety

-   Repeated alerts should be deduplicated/escalated sensibly, not
    spammed.
-   Alert acknowledgement is not resolution.
-   Critical symptom text should trigger urgent guidance without waiting
    for trend calculations.
-   Do not provide false reassurance or delay emergency care.
-   Avoid applying adult thresholds to children or populations outside
    validated rule scope.
-   Pregnancy, significant comorbidities, medication changes and other
    special contexts may invalidate generic interpretations; show
    limitation and clinician review requirement.
-   If no approved rule applies, do not improvise one.

### Documents and medicine data

-   Empty, huge, corrupt, password-protected, malicious, unsupported or
    mislabeled files.
-   Multi-page, rotated, blurry, handwritten, mixed-language reports;
    OCR decimal/unit errors.
-   Duplicate documents, same report uploaded twice, partial extraction,
    conflicting extracted values.
-   Unclear medicine identity, salt/strength/form mismatch, combination
    medicines, pack-size mismatch, unknown price unit, stale price and
    unsupported source.
-   Never infer that two medicines are interchangeable based on
    brand/name similarity.

### Appointments and operations

-   Concurrent booking/double booking; timezone boundaries; daylight
    saving where relevant; doctor slot removed after booking;
    cancellation/reschedule races; payment/provider timeout if payment
    exists.
-   Network disconnect during save; retry/idempotency; partial
    transaction; database migration interruption.
-   Empty dashboard, slow query, pagination, large history, chart
    loading/error states and mobile screen sizes.
-   Model/API outage and rate limit; no secret configured; fallback
    behavior.
-   Audit failure must not silently bypass authorization or create
    inconsistent clinical writes.

------------------------------------------------------------------------

## 15. Technical implementation rules

1.  **Inspect first.** Read repository structure, `AGENTS.md`, README,
    package manifests, migrations, API routes, existing tests and
    current git status.
2.  Establish a baseline: run existing tests/typecheck/lint/build and
    record failures before changes.
3.  Preserve established architecture and coding style. Do not migrate
    framework or replace Supabase.
4.  Prefer small additive migrations and backward-compatible API
    changes.
5.  Put clinical calculations and rule logic in deterministic,
    independently tested modules.
6.  Keep provider calls server-side; use environment variables and
    update `.env.example` with placeholders only.
7.  Avoid adding unnecessary dependencies, paid services, vector
    databases or external integrations.
8.  Use existing charts/UI components if suitable. Keep the UI
    accessible and responsive.
9.  Use database transactions and idempotency for multi-step writes.
10. Add tests with each feature. Include unit, integration, RLS/security
    and end-to-end tests where practical.
11. Run focused tests after each change; run full regression suite at
    phase gates.
12. Never claim tests passed unless they were actually run and output
    checked.
13. Never fabricate screenshots, data, test results, source references
    or completed features.
14. Keep changes scoped; do not reformat or rewrite unrelated files.
15. Do not commit, push, deploy, delete data, reset the database or run
    destructive commands without explicit user approval.

------------------------------------------------------------------------

## 16. Development phases and acceptance gates

### 5–6 hour MVP scope

The near-term demo focuses on two journeys. A patient logs and corrects blood
pressure and glucose, reviews 7- and 30-day measurements and data gaps, and
opens a factual daily summary. The patient can then share recent readings with
the verified doctor on an existing appointment and revoke that access. Reuse the
current journal, appointments and medicine lookup. Verify the demo against local
fixtures, including empty history and an unauthorized doctor.

For the timebox, prioritize the patient journey, then appointment-based doctor
review, then regression checks. A factual report needs no AI provider. General
clinical alerts, clinician-set targets, OCR, the conversational assistant and
broader release hardening remain subsequent milestones. The original plan below
continues to define the full product scope.

Codex must execute these phases in order, adapting only when repository
evidence requires it. Update `progress.md` after every meaningful task
and before stopping.

### Phase 0 --- Repository audit and recovery

-   Inspect codebase, environment, existing docs, migrations and
    deployment configuration.
-   Verify the reported baseline; map each existing feature to actual
    files/routes/tables/tests.
-   Run baseline checks and record failures.
-   Identify missing secrets/services without printing secrets.
-   Produce a concise architecture map and gap list. **Gate:** No
    implementation changes until audit is complete and a safe
    implementation sequence is recorded.

### Phase 1 --- Product architecture and data model

-   Map current schema and avoid duplicate entities.
-   Design additive migrations for conditions, metric definitions,
    observations, goals, symptoms, medication logs, reports and alerts
    as needed.
-   Define data ownership, consent, RLS, indexes, constraints and audit
    events.
-   Write migration and rollback notes. **Gate:** Schema review and RLS
    test plan complete before applying migration to any remote database.

### Phase 2 --- Secure health-data foundation

-   Implement condition management and metric metadata.
-   Implement validated measurement CRUD, correction/void workflow and
    provenance.
-   Implement symptoms and medication-adherence logs.
-   Implement authorization, RLS and audit coverage. **Gate:**
    Cross-patient and unauthorized doctor access tests pass; malformed
    measurement tests pass.

### Phase 3 --- Patient daily logging and history UI

-   Build responsive patient forms for hypertension and diabetes.
-   Add validation, context, units, edit/correction and duplicate
    handling.
-   Add history list, filters, charts and empty/error/loading states.
    **Gate:** UI and API integration tests pass; chart values match raw
    records.

### Phase 4 --- Longitudinal analytics engine

-   Implement deterministic time-window calculations, baseline,
    variability, trend sufficiency and data coverage.
-   Implement comparison windows and stale/missing data handling.
-   Return structured, explainable analytics. **Gate:** Unit tests cover
    boundaries, missingness, units, timezones, duplicates, sparse data
    and minimum-sample logic.

### Phase 5 --- Versioned clinical rule engine and alerts

-   Add approved, documented rule definitions for the MVP scope only.
-   Support patient-specific clinician targets and rule provenance.
-   Implement alert severity, deduplication, acknowledgement and
    escalation.
-   Include emergency symptom safety path. **Gate:** Clinical rules
    reviewed against authoritative sources by qualified
    supervisor/clinician before production claims. If review is
    unavailable, label as prototype and disable unsupported rules.

### Phase 6 --- Daily report and AI explanation

-   Generate deterministic report payloads from stored data and
    analytics.
-   Add optional LLM narrative with strict schema, grounding, citations
    and safety guardrails.
-   Add provider-failure fallback and AI-generated labeling. **Gate:**
    AI cannot change numeric results/rules; malformed/hallucinated
    output is rejected; no-data report is safe.

### Phase 7 --- Doctor longitudinal dashboard

-   Add consent-gated patient timeline, trends, raw readings, adherence
    and alerts.
-   Add clinician-set goals and follow-up instructions with audit
    history.
-   Add patient-visible explanation of access and consent. **Gate:** RLS
    and consent revocation tests pass for every new doctor-facing query.

### Phase 8 --- Test discussion support, reports and RAG

-   Add source-backed "discuss with your doctor" suggestions with
    applicability and due-date logic only where supported.
-   Add secure report upload and reviewed OCR extraction if practical.
-   Add patient-history-aware RAG assistant with citations and
    prompt-injection defenses. **Gate:** No autonomous test ordering,
    diagnosis or prescribing; document extraction requires confirmation.

### Phase 9 --- Medicine information integration

-   Audit existing deployed dataset and any existing search UI/API.
-   Build or complete safe search and product/price provenance display.
-   Match by ingredients, strength, dosage form and combination; show
    uncertainty. **Gate:** No unsupported substitution claims or invalid
    savings calculations.

### Phase 10 --- Telemedicine integration and regression

-   Verify and improve existing doctor discovery, booking, consent and
    video workflows.
-   Add integration only where authorized credentials/provider exist.
-   Run end-to-end role workflows and regression tests. **Gate:** No
    regressions in existing auth, dashboards, booking, admin review or
    medicine data.

### Phase 11 --- Final hardening and demonstration readiness

-   Security review, accessibility/mobile review, performance checks,
    migration review, error handling and documentation.
-   Add seeded demo scenario clearly marked as synthetic and isolated
    from real data.
-   Create demo walkthrough and limitations/ethics section.
-   Verify production build and all available tests. **Gate:** Release
    checklist complete; unresolved issues explicitly documented.

------------------------------------------------------------------------

## 17. Final demonstration scenario

Use synthetic, clearly labeled data only: 1. Create a demo patient with
hypertension and diabetes. 2. Set example clinician targets through a
demo doctor account. 3. Enter a realistic sequence of timestamped BP and
glucose observations over several weeks, including fasting/post-meal
contexts and a few missing days. 4. Show 7-day and 30-day charts, raw
values, averages, trend sufficiency and data coverage. 5. Show a daily
report that cites the readings it summarizes. 6. Demonstrate one
informational/attention alert from an approved test rule and how the
patient can acknowledge it. 7. Demonstrate a doctor reviewing the
authorized timeline and updating a monitoring goal. 8. Revoke consent
and prove the doctor can no longer access the patient's data. 9.
Demonstrate insufficient-data behavior and AI-provider outage fallback.
10. Demonstrate medicine lookup with price provenance if that feature is
implemented.

Do not use fabricated patient data in production or label synthetic demo
data as real clinical evidence.

------------------------------------------------------------------------

## 18. Definition of done

A feature is complete only when: - It is implemented in the correct
layer and integrated into the real application. - Database/API
authorization and validation are enforced server-side. - Relevant tests
exist and pass. - UI has loading, empty, error, success and mobile
states. - Audit/provenance is preserved where required. - Documentation
and environment examples are updated. - `progress.md` records exact
files, migration IDs, tests and remaining issues. - No unsupported
clinical claims are made.

The overall project is ready for academic demonstration when the
two-condition longitudinal monitoring MVP, doctor review, consent
controls, daily reports, safety rules, and core existing platform
workflows work end-to-end with repeatable tests and a documented
limitations section.
