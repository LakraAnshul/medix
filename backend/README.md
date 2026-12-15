# Medicine Recommendation API (MVP)

FastAPI service behind the patient dashboard's **Medicine Recommendation** section. It reads the Phase 1
medicine master data in Supabase (Jan Aushadhi + NPPA) and answers:

> Which Jan Aushadhi product matches this medicine on **ingredient, strength and dosage form**, and how do the prices compare?

## Run it

```bash
npm run backend:setup      # once: creates backend/.venv and installs pinned requirements
npm run backend:dev        # http://172.16.115.63:3000  (docs at /docs)
npm run dev                # the Vite dev server proxies /api to it
```

Needs `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in the repository `.env`. `GROQ_API_KEY` and
`GEMINI_API_KEY` are optional (see "How text is read").

## Endpoint

`POST /api/medicine/recommend` with `Authorization: Bearer <Supabase access token>`

```json
{ "query": "Paracetamol 650 mg tablet", "medicine_id": null }
```

`medicine_id` is only set when the user clicks an option returned by an earlier response (it resolves that
exact formulation instead of re-parsing text). The response (`backend/app/schemas.py`) contains, per medicine
mentioned: `status`, `message`, `matched_medicine` (ingredients, strengths, dosage form, release type),
`jan_aushadhi`, `nppa_ceiling`, `nppa_retail` prices with their source (file, page, order number and date),
a per-unit `comparison`, `related` formulations, and `options` when the user has to choose.

### Match status

| status | meaning |
| --- | --- |
| `exact` | ingredient set, every strength, dosage form **and** release type are equal |
| `needs_confirmation` | something is missing or unverified (strength, form, release type, unit, unknown brand); pick an option |
| `ambiguous` | more than one formulation or brand fits; pick one |
| `related_only` | the ingredients exist, but not at this strength / form / release type |
| `no_match`, `invalid_input` | nothing found / not a medicine |

## Safety design

* **The LLM never decides equivalence.** It only reads the user's text. Matching is `matcher.py`: pure
  equality on normalised ingredient names, strengths (1 g == 1000 mg, 5 mg/5 ml is a concentration, percent
  carries its w/w or w/v basis), dosage form and release type. Metformin 500 mg != Metformin SR 500 mg;
  Paracetamol 650 mg != Paracetamol 650 mg + Caffeine 50 mg; a different release type is only ever listed as
  *related*.
* **Every LLM output is re-checked** (`extraction.py`): ingredient names must exist in the database
  vocabulary, strengths must also be found by the deterministic scanner in the user's own text, forms and
  release types must be mentioned in the text. A brand's "likely ingredients" are shown as an unverified
  hint and offered as a text chip; they are never used to match.
* **No invented data.** A brand is resolved only from the NPPA record that names it. Nothing is assumed:
  a bare "500" is not taken to be mg, a missing release type is not guessed (pantoprazole asks), and a missing
  dosage form is inferred only when exactly one exists for that strength (and the response says so).
* **Prices are compared only in the same unit** (per tablet, per ml ...). The reference is the brand's own
  notified retail price when known, otherwise the NPPA ceiling price. NPPA retail prices are historical
  notified prices as of their order date, never "today's price". Jan Aushadhi's tax treatment is not stated.
* **Access control.** The endpoint requires a signed-in user. The token is validated by Supabase itself and is
  used for every database read, so Row Level Security stays the boundary (this service holds no service key
  and never writes). Per-user rate limit, 300-character input cap, generic error messages, `no-store`.

## How text is read

1. Built-in rules (`rules.py`) parse structured input such as `Amoxicillin 500 mg + Clavulanic Acid 125 mg tablet`,
   with disclosed single-typo correction. If that finishes the job, no AI is called.
2. Otherwise (brand names, sentences, several medicines, "A and B") Groq (`openai/gpt-oss-20b`) is asked for
   structured JSON, with Gemini (`gemini-2.5-flash`) as fallback, then everything is validated as above.
3. If both are unavailable the rule result is used and the response says so.

Text that reaches step 2 is sent to Groq/Gemini; the UI tells the user not to include personal details.

## Tests

```bash
npm run backend:test        # 100+ offline tests (in-memory data shaped like the real tables)
npm run backend:test:live   # + real Supabase project and the real Groq/Gemini APIs
```

`test:live` creates one throw-away patient with the security suite's harness (`backend/tests/live_user.mjs`) and
removes exactly that user afterwards. Its expectations (canonical keys, drug codes, order numbers, prices) come from the Phase 1
source documents, not from this code.

## Layout

```
app/main.py        FastAPI app, CORS, error handling          app/security.py   auth + rate limit
app/service.py     end-to-end flow                            app/extraction.py rules first, LLM second, re-validated
app/matcher.py     exact formulation matching                 app/pricing.py    per-unit comparison
app/rules.py       deterministic text parser                  app/units.py      units / forms / release types
app/vocabulary.py  ingredient names, aliases, typo guard      app/llm.py        Groq + Gemini JSON extraction
app/repository.py  read-only PostgREST access as the user
```
