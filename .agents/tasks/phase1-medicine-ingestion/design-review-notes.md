# Design review — Phase 1 medicine ingestion architecture plan (round 2)

Reviewed: `.agents/tasks/phase1-medicine-ingestion/architecture-plan.md` (§0–§25) against `.agents/skills/tasks/phase1-medicine-ingestion.md` (§1–§50), focusing on §48 (12 deliverables), §17, §21, §23, §43–44, §47. Repository code was read to check claims (migrations 001/011/017, `scripts/lib/pg.mjs`, `scripts/lib/env.mjs`, `scripts/db/migrate.mjs`, `scripts/db/verify.mjs`, `package.json`, `.gitignore`, the probe venv, `_sample_out.txt`). Nothing was built or run beyond read-only import/version checks in the existing probe venv.

The round-1 findings (30) are addressed in the plan. The plan is now detailed: §48 items 1–12 are all present (§22 mapping holds), the schema is buildable, provenance is complete, the overlap decision is pre-registered and data-driven, OCR QC is concrete, and checkpoint/resume is solid. The items below remain.

Verdict: **CHANGES_REQUESTED** — 1 HIGH, 8 MEDIUM, 12 NIT.

## Findings

### 1. HIGH — Gate 11 cannot pass: the import SQL hash includes run timestamps (§10, §13.1b, §16)
§13.1(b) compares `sha256_content` "of every processed CSV **and of the import SQL**" with `manifest.json`. §10 defines the `*_at` exclusion only for CSVs. The import SQL inserts `source_records.extracted_at` and `data_sources.ingested_at` (both `not null`, no default, and "run timestamp"), and probably `created_at`/`updated_at`. A cold rebuild produces new timestamps, so the SQL hash always differs and Gate 11 fails deterministically, or the implementer improvises an exclusion.
Fix (choose this one): the SQL builder emits every timestamp in exactly one form, `'<ISO-8601>'::timestamptz`, and only for columns ending in `_at`. Define
```python
TS_LITERAL = re.compile(r"'\d{4}-\d{2}-\d{2}T[0-9:.+\-Z]*'::timestamptz")
def sql_content_hash(text: str) -> str:
    return hashlib.sha256(TS_LITERAL.sub("'<ts>'::timestamptz", text).encode("utf-8")).hexdigest()
```
`manifest.json.outputs[]` records `sha256` (raw file, used by `import.mjs --dry-run` checksum) **and** `sha256_content` (normalized, used by Gate 11). `medicines.created_at/updated_at` are not emitted (DB defaults/trigger). Add a unit test: two exports of the same data at different times → equal `sql_content_hash`, different `sha256`.

### 2. MEDIUM — PSD role vs. disposition rules contradict each other; `source_role` can be empty or unmapped (§11, §5.1)
- `loaded_supplementary` creates current-SO `nppa_ceiling_price` rows from PSD whenever R1 passes, while R4 (when it does not fire) says "the ceiling PDF alone is primary for current data". Those two statements conflict.
- R1 assigns the role "DO NOT LOAD INTO MASTER MEDICINE TABLE", but `source_role` only allows `primary|secondary_validation|historical|provenance_only`. The mapping is not stated.
- If R1 passes but R2, R3 and R4 all fail, the fired-role set is empty. That violates `cardinality(source_role) >= 1`, and the import fails.
Fix. Add this table to §11 and use it everywhere:

| Outcome | `source_role` | `recommendation` text |
|---|---|---|
| R1 fires | `{provenance_only}` | DO NOT LOAD INTO MASTER MEDICINE TABLE |
| R1 passes, none of R2–R4 fire | `{provenance_only}` | DO NOT LOAD INTO MASTER MEDICINE TABLE (+ unmatched-ceiling list) |
| otherwise | union of fired R2→`secondary_validation`, R3→`historical`, R4→`primary` | the corresponding labels joined |

The `loaded_supplementary` disposition applies only when R4 fires. Otherwise those records become `review_only`, with reason `psd_only_current_so`, and are listed in `review_queue.csv` and `ocr_review_required.csv`. They stay visible but are not loaded as current prices. `loaded_historical` requires R3. Add a validation check: "PSD price rows exist ⇒ `source_role` ∩ {historical, primary} ≠ ∅". Add test cases for the empty-set and R1 → `provenance_only` outcomes.

### 3. MEDIUM — Stage sequencing around promote, export-sql and the manifest is inconsistent, and "promoted atomically" has no mechanism (§0, §2.3, §13, §16)
- Canonical order is `build → validate → promote → export-sql`. But §16 puts the SQL SHA-256 into `manifest.json` and writes the dry-run checks (row counts, FK closure, uniqueness) "in `validation_report.json`". Both are produced before export-sql runs. If export-sql then fails (pglast error), `processed/` is already promoted, with no SQL and a manifest that lacks it.
- The plan never says how `processed/*.csv (promoted atomically)` is achieved. A directory swap via `os.replace` on Windows fails when the target exists and is often blocked by OneDrive handles. Per-file replace is not atomic as a set.

Fix: change the order to `… build(.staging) → export-sql(.staging/import/) → validate(.staging, incl. SQL parse + dry-run checks) → promote → report → verify`. Promote copies each staged file with `atomic_write`, in a fixed order, and **writes `manifest.json` last**. `manifest.json` is the commit marker. Every consumer (`validate` standalone, `import.mjs`, `report`, `verify`, e2e tests) first checks that each listed file's `sha256` matches the manifest. On mismatch it reports `processed_incomplete` and exits 1. Before promote begins, the previous `manifest.json` is renamed to `manifest.prev.json`, which allows recovery. Update §2.3, §0 and §19 to the new order.

### 4. MEDIUM — A partial ingest exits 0, and the downstream stages can consume a stale or missing intermediate CSV (§2.3, §3.5)
`--max-seconds` exhaustion exits 0 with "partial", and assembly is skipped. `pipeline` (= ingest → normalize → build …) does not say whether it stops. If it continues, `normalize` reads whatever `intermediate/<source>_raw.csv` is on disk, which may come from a previous source hash or extractor version, or the file may be absent.
Fix:
- Use exit code **3 = partial** for `ingest` and propagate it from `run.mjs`. `pipeline` stops on any non-zero ingest code and prints "resume with the same command". Document 3 in the §14.1 exit-code list. The background-chunk instructions treat 3 as "re-issue".
- Assembly writes the sidecar `intermediate/<source>_raw.meta.json` = `{file_sha256, extractor_version, pages_ok, pages_failed, rows, csv_sha256}`. `normalize` refuses to run (exit 2, `intermediate_stale`) unless the sidecar's `file_sha256` and `extractor_version` equal the current manifest and code-derived values, and `csv_sha256` matches the CSV.
- `pipeline` accepts `--max-seconds` and forwards it to `ingest` only.

### 5. MEDIUM — PSD dosage-form and strength normalization on compact OCR text is unspecified, yet dosage_form is in every overlap block key (§3.4 step 5, §4.1, §11)
OCR drops spaces (`POWDERFORINJECTION`, `ORALLIQUID250MG/5ML`, measured). `ocr_clean` only splits letter↔digit boundaries, which gives `ORALLIQUID 250 MG/5 ML`. `normalize_dosage_form` matches an ordered pattern list on worded text, so it would return `other` for `ORALLIQUID`/`POWDERFORINJECTION`. P1–P4 and P6 block on `dosage_form`, so these rows fall to `only_in_psd`. That deflates `ceiling_coverage`, R2 may fail, and these rows can also land in `review_only` for the wrong reason.
Fix: specify in §4.1 that, for `source='pharma_sahi_daam'`, `normalize_dosage_form` first tries the normal patterns. If no form is found, it compares the de-spaced, uppercased **leading alphabetic run** of the Dosage Form & Strength cell against the de-spaced form of every `dosage_forms.csv` pattern, longest first, and accepts only an exact prefix match. It then sets the flag `dosage_form_from_compact`, which is non-blocking. The same rule is used for the units in `normalize_strength` (`MG/5ML` already splits correctly after letter↔digit spacing, so assert it). Tests: `POWDERFORINJECTION1000000` → powder_for_injection, `ORALLIQUID250MG/5ML` → oral_liquid with 250 mg / 5 ml, `MODIFIEDRELEASETABLET500MG` → tablet + modified_release.

### 6. MEDIUM — Re-import leaves stale child rows; link IDs are not deterministic (§5 ID list, §5.7, §16)
- `medicine_ingredients` ids are `ingredient|{canonical_key}|{component_order}`, and the representative record may change between pipeline versions (for example a different excipient count). Upsert-only import (§16) then leaves orphaned higher-`component_order` rows, which breaks "ingredient rows = components" in the DB.
- `source_record_links.id` is absent from the uuid5 list, so it would be random. That breaks Gate 11 content hashes and makes `on conflict (id)` insert duplicates on every import. Links that are no longer produced also persist.

Fix: add `link|{source_record_id}|{linked_source_record_id}|{link_type}` to the uuid5 list. Inside the import transaction, after the upserts, delete only **derived** child rows that this dataset no longer produces. These rows are re-derivable from raw, so deleting them is not loss of source or history data:
```sql
delete from public.medicine_ingredients mi
 where mi.medicine_id in (select id from public.medicines where last_dataset_version = '<this>')
   and mi.id <> all ('{<ids in this import>}'::uuid[]);
delete from public.source_record_links l
 where l.source_record_id in (select id from public.source_records where source_id = any('{<source ids in this import>}'::uuid[]))
   and l.id <> all ('{<link ids in this import>}'::uuid[]);
```
State explicitly in §16 that `source_records`, `medicine_products` and `medicine_prices` are never deleted (soft retirement only). Add an import-builder test with a medicine whose component count drops from 3 to 2.

### 7. MEDIUM — The §31 data-quality report has no defined schema (§13, §23)
Spec §31 requires, per source: pages/rows processed, records extracted, accepted, rejected and requiring review, duplicates, missing values, OCR / normalization / price-parsing / date-parsing / company-parsing issues. The plan spreads counts across `ingestion_report.json`, `normalization_report.json` and `validation_report.json` without naming these keys. "Rejected" has no definition at all (the reconciliation uses loaded / review-only / excluded). §23 prints `NOT MEASURED` and fails a gate when a key is missing, so leaving the keys undefined risks spurious gate failures or invented mappings.
Fix: define `normalization_report.json.sources.<source_code>` with exactly these keys and definitions:
- `pages_total`, `pages_processed`
- `rows_extracted`
- `records_accepted` = loaded without `needs_review`
- `records_review` = loaded with `needs_review` + `review_only`
- `records_rejected` = `extraction_status='failed'`
- `duplicates` = {exact, probable}
- `missing_values` = {field: count of empty required raw fields per §14.2}
- `ocr_issues` = {reason: count}
- `normalization_issues`, `price_parsing_issues`, `date_parsing_issues`, `company_parsing_issues` = {reason: count}

Invariant (validation error): `rows_extracted = records_accepted + records_review + records_rejected + duplicates.exact`. `report.py` reads only these keys for §46.

### 8. MEDIUM — Retail raw-field naming conflicts with the source columns and spec §4 (§5.5, §5.6, §5.8)
`medicine_prices.raw_formulation` is defined as "ceiling/PSD Formulation cell; **retail Medicines cell**". The retail PDF's own column named *Formulations* holds the composition, which the plan stores as `medicine_products.raw_composition`. Spec §4 asks for `raw_medicine_name`, `raw_formulation` and `raw_composition` as distinct concepts. Using `raw_formulation` for the retail Medicines cell will mislead Phase 2 and the view consumers.
Fix:
- `medicine_products.raw_product_name` stays as the JA Generic Name or the retail Medicines cell. Its column comment reads "retail: Medicines column (= spec raw_medicine_name)".
- `medicine_products.raw_composition` is the retail Formulations column verbatim, or the JA Generic Name. Comment: "retail: Formulations column (= spec raw_formulation/raw_composition; the source has a single column for both)".
- `medicine_prices.raw_formulation` is the ceiling/PSD Formulation cell and is **null for retail and JA**. Retail raw text is reached through `product_id`.

Add this mapping as a short table in §5. It goes alongside a spec-field → column mapping for JA (§2: `raw_unit_size` → `raw_pack_description`, `source_serial_number` → `source_serial`, see NIT 18).

### 9. MEDIUM — "Product" identity is undefined: every retail row is its own product, so "unique products" and §18 product history are ambiguous (§5.5, §9, §23)
Product IDs are `product|{source_record_id}`. One brand from one manufacturer, notified under three SOs, therefore becomes three `medicine_products` rows. The history group key (§9) links their prices, but no stored column identifies "the same product". Two things need that column. The first is §46 "unique products". The second is §18 "retail product A → historical price records".
Fix: add `medicine_products.product_identity_key text not null`. For retail it is the §9 history group key without the price fields: `canonical_key|manufacturer_key|marketing_company_key|brand_key|price_unit|price_unit_quantity`. For JA it is `canonical_key|normalized product_name|pack_quantity|pack_unit`. Index it, expose it in the view, and define the final report's "unique products" as `count(distinct product_identity_key)`. Report "product listings" as the row count, separately. `medicine_prices` history grouping then reuses the same key, which gives one definition instead of two.

### 10. NIT — dosage_form for non-medicine `medicines` rows is unspecified (§4.5, §5.3)
`medicines.dosage_form` is `not null` and validated against the vocabulary, but no value is defined for categorized non-medicines. Fix: `medical_device` → `device`, `surgical_consumable` → `consumable`, everything else (`other`, `unknown`) → `normalize_dosage_form` result if one is recognized, else `other`. The canonical key stays `<category>|<normalized name>`.

### 11. NIT — Validation hard-codes this version's page and serial counts (§13)
"37/595/62" and "JA 1–2439, ceiling 1–908, retail 1–3111" would break on the 2027 sources (§39). Fix: expected pages = `doc.page_count` from the manifest. Serial continuity = contiguous `1..max(serial)` with `max(serial) == record count`. Today's numbers are asserted only in the e2e tests.

### 12. NIT — `pipeline_version` depends on line endings (§10)
With `core.autocrlf=true` a checkout yields CRLF and a different `pipeline_version`, `dataset_version` and Gate 11 baseline across machines. Fix: hash `p.read_bytes().replace(b"\r\n", b"\n")`.

### 13. NIT — The Gate 12 denylist may collide with `equivalent_of` (§13, §5.4)
The check bans names like `equivalent_to`, while the schema has `medicine_ingredients.equivalent_of` (label "eq. to" text). Fix: make the check an exact column-name and vocab-value denylist (`substitute`, `substitutes`, `equivalent_to`, `therapeutic_equivalent`, `recommend*`, `safer`) with `equivalent_of` explicitly allow-listed, and document why.

### 14. NIT — `pg_trgm` may already exist in a different schema (§15)
`create extension if not exists pg_trgm with schema extensions` is a no-op if the extension is installed in `public`. `extensions.gin_trgm_ops` then fails at apply time. Fix: add a guard before the indexes:
```sql
do $$ begin
  if exists (select 1 from pg_extension e join pg_namespace n on n.oid = e.extnamespace
             where e.extname = 'pg_trgm' and n.nspname <> 'extensions') then
    raise exception 'pg_trgm is installed outside schema extensions; move it before applying 021';
  end if;
end $$;
```
A DO block creates no function, so the "no new functions" rule still holds.

### 15. NIT — The `py -3.12` launcher is assumed (§2.2, §2.3)
The probe venv was created with the full path `C:\Users\anshu\AppData\Local\Programs\Python\Python312\python.exe` (`pyvenv.cfg`). Whether `py` is on PATH was not verified. Fix: `run.mjs setup` tries, in order, `MEDICINE_PYTHON` env var → `py -3.12` → `python3.12` → `%LOCALAPPDATA%\Programs\Python\Python312\python.exe`. It requires `sys.version_info[:2] == (3, 12)` and prints the chosen interpreter.

### 16. NIT — `--pages` combined with multiple `--sources` is ambiguous (§2.3)
Fix: `--pages` is accepted only with exactly one source. Otherwise exit 2 with "use --pages with a single --sources value".

### 17. NIT — `raw/source_manifest.json` update semantics on a hash change are undefined (§2.1, §14.1)
Fix: the manifest holds `versions[]` per source (`sha256, size, first_seen_at, current: bool`). `ingest` appends a new entry on a change and flips `current`, never rewriting old entries. Validation compares against the entry that was `current` at run start, recorded in `ingestion_report.json`.

### 18. NIT — Spec §2 JA field names are not mapped explicitly (§5.5)
Fix: state `raw_unit_size` → `medicine_products.raw_pack_description`, `source_serial_number` → `source_serial`, `raw_product_name` → `raw_product_name`, `raw_group_name` → `raw_group_name`, `raw_mrp` → `raw_mrp`. Include this in the mapping table from finding 8.

### 19. NIT — `alias_formulation` on compact text needs a matching rule (§11)
Substring replacement of aliases inside a compact string can corrupt names (an alias embedded in a longer word). Fix: split the formulation on `+`/`(A)`-style separators, compact each component, and replace a component only when it **equals** the compact form of an alias in `ingredient_aliases.csv`. Then rejoin with `+`.

### 20. NIT — `import.mjs` details (§16)
- (a) `--dry-run` must not require `DATABASE_URL`. If it is unset, print `target: (not configured)` instead of failing.
- (b) The SQL file already contains `begin;`/`commit;`, so `--apply` must not wrap it in another transaction. Run it as-is and `rollback` on error.
- (c) `connect()` sets `statement_timeout: 120000` (`scripts/lib/pg.mjs`). A multi-MB multi-statement query may exceed it. `--apply` should `set statement_timeout = '15min'` in the same session first.

### 21. NIT — The §9 Adrenaline example may contradict the §9 group key (§9)
The example expects ceiling 2024 `latest` vs PSD 2020 `historical`. The ceiling row's unit is clipped (`1 M`). If no P2 match completes it, its `price_unit` stays null while the PSD unit is `ml`/pack, so the two rows fall into different history groups (both `single`). Fix: either state that the example holds only when the ceiling unit is completed, or define group-key matching with a null `price_unit` as "not groupable" and report the count `history_ungroupable_unit_unresolved`.

## Verified assumptions
- Source hashes, sizes, JA header, 2439 rows, 2432 distinct names / 5 repeats, 371 unit sizes, 68 groups, the stopcock and Abdominal Belt rows, `Amoxycillin` spelling, per-component release text (`Metformin Hydrochloride (Extended Release) 1000mg`), and the ceiling PDF producer/creationDate all match the probe output in `_sample_out.txt`.
- The probe venv (Python 3.12.0, `include-system-site-packages = false`) has `pymupdf 1.28.2`, `rapidocr-onnxruntime 1.4.4`, `onnxruntime 1.30.0`, `opencv-python 5.0.0.93`, `numpy 2.5.3`, `pytest 9.1.1`, matching the pins. `import rapidocr_onnxruntime` succeeds. The venv also contains pandas 3.0.6, pdfplumber and pypdfium2, which justifies the planned clean recreate.
- PyMuPDF APIs used by the plan exist: `Page.find_tables`, `Page.get_image_info`, `pymupdf.TOOLS.store_shrink`, `pymupdf.VersionBind` (= `1.28.2`).
- `scripts/lib/pg.mjs` exports `connect({applicationName, quiet})` (TLS-pinned, `statement_timeout: 120000`). `scripts/lib/env.mjs` exports `scrub()` and `redactDatabaseUrl()`.
- `scripts/db/migrate.mjs` applies every pending file, each in its own transaction with a SHA-256 ledger. So 021 is applied only when the user runs `db:migrate`, as the plan states.
- Migration conventions: `set local search_path = public, extensions, pg_catalog;`, extensions `with schema extensions` (001: pgcrypto, btree_gist), `public.set_updated_at()` exists (001) with triggers named `<table>_set_updated_at`, and 011 does `revoke all … from anon, authenticated` before minimal grants. 017 removed the anon default EXECUTE on functions only, and table defaults still grant to anon/authenticated, so the plan's per-table `revoke all` is required and sufficient. pg_trgm is not created by any existing migration.
- RLS design is correct for raw data. `source_records`/`source_record_links` get no grants and no policies, `anon` gets nothing, the view is `security_invoker = true` with a revoke + `grant select to authenticated` and no policy, and no new functions are added. `scripts/db/verify.mjs` checks a fixed `APP_TABLES` list, so the new tables do not break it.
- `.gitignore` already ignores `*.log` and `.env*`. `package.json` has no `medicine:*` scripts, so the additions are purely additive.
- Anti-hang measures are present: explicit timeouts, background chunks, `--max-seconds`, per-page checkpoints, an OS-held lock, `--no-input`, `pytest-timeout`, and polling of progress files.

## Unverified / wrong assumptions
- Wrong: Gate 11 can compare import-SQL content hashes. Timestamps make it impossible as specified (finding 1).
- Wrong: `source_role` is always non-empty, and R1 → "DO NOT LOAD" is representable (finding 2).
- Wrong: `normalize_dosage_form` works on PSD OCR text. The measured compact text (`POWDERFORINJECTION`) does not match worded patterns (finding 5).
- Unverified: `pglast==8.5`, `pytest-timeout==2.4.0` and `pgserver==0.1.4` resolve with Windows cp312 wheels. They are not installed in the probe venv. My `pip install --dry-run` attempt returned no capturable output in this environment, so the plan's claim stands on its own evidence. The embedded PG parser version is also unverified; the plan already handles that by recording it after install.
- Unverified: the `py -3.12` launcher is available (finding 15).
- Unverified: the remote Supabase project's pg_trgm schema (finding 14) and PostgreSQL major version ≥ 15 (needed for `nulls not distinct` and `security_invoker`). Supabase's current default is ≥ 15, but this was not checked against the live project.
- Unverified (by design, until implementation): the measured page/row counts for retail and PSD, OCR confidences, and the PSD 1213(E) rows. These come from the plan's probe; only the JA and ceiling header portions of `_sample_out.txt` were checked here.
