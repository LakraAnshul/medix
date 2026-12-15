# Phase 1 medicine ingestion: final report

Status: **all 12 §47 quality gates PASS on measured evidence**, from a fresh end-to-end run against all four raw files on 2026-10-06 (16:05–16:50 IST, Windows, cmd, venv Python 3.12.0).

dataset_version `p1-372bb7d5e171` · pipeline_version `1.0.0+1937928a6e`.

> **REMOTE SUPABASE: NOT TOUCHED. Waiting for user confirmation.** Migration `supabase/migrations/021_medicine_master_data.sql` has **not** been pushed, and no data has been imported into the remote Supabase project. No `db:migrate` and no `import.mjs --apply` was run. Both steps need explicit user confirmation. Only `npm run medicine:import:dry-run` was run, and it opens no connection.

Sources for every number below: `validation-report.md` and `verification-note.md` in this folder, plus the pipeline-generated `medicine-data/reports/final_report.md`, `quality_gates.json`, `ingestion_report.json`, `normalization_report.json`, `pharma_sahi_daam_overlap.json` and `verify_report.json`.

---

## 1. What was implemented

- **Offline Python pipeline** (`medicine-data/`, project venv only) with these stages: `ingest` → `normalize` → `build` (resolve, overlap, tables, export-sql, validate, promote) → `report` → `verify`. Ingest is checkpointed per page and resumable. Exit code 3 means "partial, resume" and is used with `--max-seconds` budgets.
  - Jan Aushadhi CSV: parsed with `utf-8-sig` and the raw row preserved.
  - NPPA Ceiling and NPPA Retail PDFs: PyMuPDF text and table extraction, line rejoin for split company names, and repair of clipped price-unit cells. Every repair is flagged.
  - Pharma Sahi Daam: scanned PDF, OCR'd with `rapidocr-onnxruntime` 1.4.4 (onnxruntime 1.30.0, scale 2, model SHA-256 `728f6f38…a479ffbf`). OCR is deterministic: identical boxes on 62/62 pages across runs.
- **Normalization**: canonical medicine keys (ingredient|strength|unit|form), structured multi-ingredient compositions, a dosage-form vocabulary, Decimal strengths with units, release types, price type/basis/unit/tax status, SO numbers and dates, company keys, and only the 15 curated ingredient aliases. No LLM is involved and no composition is invented.
- **Duplicate, conflict and history resolution**, and **PSD ↔ Ceiling overlap analysis** with priority rules P1–P5 and recommendation rules R1–R4.
- **40 validation checks**, the 12 §47 gates computed into `reports/quality_gates.json`, and an atomic promote. Promotion does not happen if validate or export fails.
- **Supabase migration 021** with 8 tables, a view and RLS, plus a single-transaction import SQL file and a Node importer (`--dry-run` by default; `--apply` exists but was not used).
- **Tests**: 127 pytest tests and 4 node tests.

## 2. Files created and modified

Created:
- `medicine-data/run.py`, `pytest.ini`, `requirements.txt` (exact pins), `raw/source_manifest.json`
- `medicine-data/pipeline/`: `__init__.py`, `checkpoint.py`, `config.py`, `hashing.py`, `ids.py`, `io_utils.py`, `log.py`
  - `extract/`: `janaushadhi.py`, `nppa_ceiling.py`, `nppa_retail.py`, `pharma_sahi_daam.py`, `ocr.py`, `pdf_text.py`
  - `normalize/`: `canonical.py`, `category.py`, `company.py`, `dates.py`, `dosage_form.py`, `ingredients.py`, `names.py`, `ocr_checks.py`, `pack.py`, `price.py`, `release.py`, `so.py`, `strength.py`, `text.py`, `units.py`, `vocab.py`
  - `stages/`: `ingest.py`, `normalize_stage.py`, `resolve.py`, `overlap.py`, `tables.py`, `export_sql.py`, `validate.py`, `build.py`, `report.py`, `verify.py`
  - `vocab/`: `category_rules.csv`, `company_tokens.csv`, `dosage_forms.csv`, `excipients.csv`, `ingredient_aliases.csv`, `price_unit_words.csv`, `protected_names.csv`, `release_types.csv`, `salt_descriptors.csv`, `stopwords.csv`, `unit_aliases.csv`
- `medicine-data/tests/`: `conftest.py`, `test_checkpoint_cli.py`, `test_composition.py`, `test_e2e_master.py`, `test_export_and_resolve.py`, `test_io_and_versions.py`, `test_normalize_basic.py`, `test_overlap.py`, `test_promote_gate12.py`, `test_schema_sql.py`, `node/import.test.mjs`
- `scripts/medicine/run.mjs` and `scripts/medicine/import.mjs`
- `supabase/migrations/021_medicine_master_data.sql`
- Generated outputs:
  - `medicine-data/intermediate/` (per-source CSVs and checkpoints)
  - `medicine-data/processed/` (8 table CSVs, `medicine_master_view.csv`, `manifest.json`, `import/medicine_import_p1-372bb7d5e171.sql`)
  - `medicine-data/reports/` (final_report.md, quality_gates.json, ingestion/normalization/validation/verify reports, review_queue.csv, duplicate_report.csv, pharma_sahi_daam_overlap.csv/json, ocr_review_required.csv, company_variants.csv, possible_spelling_variants.csv, line_rejoin_audit.csv, pytest.xml)

Modified:
- `package.json`: 9 `medicine:*` scripts added.
- `.gitignore`: ignores the venv, OCR cache, logs, `processed/.staging`, `processed/.verify`, `__pycache__` and `.pytest_cache`.

No existing migration, RLS policy or Phase 2/3 file was changed for Phase 1. `src/lib/database.types.ts` was not regenerated. The raw files at the repo root were only read.

## 3. Source statistics (§46)

Raw files were re-hashed after the run, and every hash was unchanged:

| File | Bytes | SHA-256 |
|---|---|---|
| Jan_Aushadhi_Price.csv | 249631 | c4c437ff606c42a29cfecd1da7d5ffc75b20077879f1a3ca0c35c9f4206b8ad4 |
| NPPA_CEILING_PRICE.pdf | 1088757 | e41a251b0eab1e5d38b5ee666d73198b79d73b44eb5c91e4b683d454950820b5 |
| NPPA_RETAIL_PRICE.pdf | 1018543 | de0322f2edd5e7b52e4a2e2d33c949669cc5a17893228fc7a0c7b558e0dff5e1 |
| PHARMA_SAHI_DAAM.pdf | 4891325 | 8bae30c657380ca677bbb22a520357dc3c948e2500ecaf6de2e57f18c27addc0 |

### Source A: Jan Aushadhi (CSV)
- Rows found: 2439. Rows processed: 2439 (accepted 1632, review_loaded 797, review_only 10, rejected 0).
- Unique drug codes: 2439. Unique normalized names: 2428. Unique products (distinct product_identity_key): 2425. Product listings: 2429.
- Duplicate analysis:
  - Exact duplicates 0, probable duplicates 0.
  - Repeated Generic Names: "Elastic Net Fixator Bandage" ×4. "L-Ornithine L-Aspartate 150mg and Pancreatin 100mg Tablets", "Lactulose Solution IP 10g per 15ml", "Povidone Iodine Ointment 5% w/w" and the "Silver Sulphadiazine … Cream" ×2 each. These have distinct drug codes.
- Categories: 68 raw group names, 62 after case unification.
- Medicine / non-medicine: medicine 2070, surgical_consumable 172, medical_device 145, other 48, unknown 4.
- Prices: 344 rows have zero MRP. Their products are kept, and they get no price row. This leaves 2089 `jan_aushadhi_mrp` price rows (per_pack, tax not stated).
- Main normalization flags: strength_unparsed 149, denominator_distributed 135, implicit_quantity_1 93, pack_unparsed 40, strength_without_name 40, dosage_form_unknown 35, alias_applied 34, strength_count_mismatch 30, no_active_ingredient 10.

### Source B: NPPA Ceiling (text PDF)
- Pages processed: 37/37, 0 failed (about 20 s).
- Records extracted: 908. Records validated: 908. All are loaded except 1 exact duplicate (accepted 327, review_loaded 580, review_only 0, rejected 0). There is also 1 probable duplicate. Missing values: 0 in every column.
- Price units:
  - Basis per_unit 795, per_pack 66, unspecified 47.
  - Units: tablet 348, ml 213, capsule 86, vial 83, pack 66, g 34, dose 17, suppository 5, lozenge 4, cu_m 2, device 2, pessary 1, none 47.
  - The PDF clips the unit cell on 496 rows. Of these, 475 were completed (210 from PSD, 17 from the prefix vocabulary, 248 from both) and flagged `price_unit_completed`. 21 remain unresolved and flagged.
- SO dates: all 2024-03-26. By SO: 1547(E) 728, 1548(E) 169, 1549(E) 6, 1550(E) 3, 1551(E) 2.
- NLEM versions: 2022 731, 2015 171, 2011 6.

### Source C: NPPA Retail (text PDF; notified prices as of the SO date, not current prices)
- Pages processed: 595/595, 0 failed (about 171 s).
- Records extracted: 3111 (accepted 899, review_loaded 2199, review_only 11, exact duplicates 2).
- Manufacturers: 708 raw names, 464 keys. Marketing companies: 541 raw names, 304 keys.
- Historical dates (SO year):

  | 2013 | 2014 | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | none |
  |---|---|---|---|---|---|---|---|---|---|---|---|---|
  | 24 | 110 | 109 | 192 | 119 | 355 | 271 | 273 | 334 | 399 | 412 | 503 | 10 |

  history_status: single 3072, conflicting 20, historical 3, latest 3. 6 groups have more than one SO date, and there are 11 `historical_version` links.
- Price records: 3098 `nppa_retail_price` rows, excluding local taxes and GST. Basis per_unit 2822, per_pack 70, unspecified 219. 2 rows are withdrawn and 7 have a column shift.
- Products: 3082 unique products, 3098 listings.
- Records requiring review: 2210 (review_loaded 2199 plus review_only 11).
  - 1805 carry `company_line_rejoined`, and for 1285 it is the only reason.
  - Other flags: dosage_form_conflict 54, dosage_form_unknown 39, date_missing 10, so_date_count_mismatch 12, unparseable_date 4, pdf_text_overflow 20.

### Source D: Pharma Sahi Daam (scanned PDF, OCR)
- Pages processed: 62/62 OCR, 0 failed (17–27 s/page, about 25 min fresh).
- Records extracted: 1042, with no serial gaps.
- OCR quality:
  - Box confidence: min 0.5047, p5 0.91, median 0.9911, mean 0.9756. 107 of 9523 boxes are below 0.85.
  - Mean record confidence: 0.9168.
  - Field accuracy against the ceiling list: 0.9899 over 232 pairs. Price 232/232, SO date 232/232, strength 225/232. SO-number accuracy is 1.0 over 167 pairs.
  - OCR flags: ocr_text_reconstructed 151, dosage_form_from_compact 148, spacing_unresolved 71, low_confidence 37, suspicious_chars_blocking 14, serial_ocr_mismatch 8, serial_not_detected 6, serial_low_confidence 4.
- Overlap with the Ceiling PDF (908 records):
  - Exact (P1): 536.
  - Exact with truncated unit (P2): 212.
  - Near: 85 (P3 alias 3, P4 OCR formulation 47, P5 OCR strength 35).
- Unique records: 206 only in PSD (SO 1499(E) 101, 1213(E) 62, 1547(E) 15, others). 72 only in Ceiling (1547(E) 31, 1548(E) 41).
- Conflicts: 3 conflicting prices, 0 conflicting SO numbers.
- Final dispositions (sum 1042): validation_only 751, loaded_historical 174, review_near 82, review_only 32, conflict 3.

## 4. Combined statistics

| Item | Count |
|---|---|
| Source records | 7500 (JA 2439 · Ceiling 908 · Retail 3111 · PSD 1042) |
| Unique canonical medicines | 4110 (medicine 3743, surgical_consumable 167, medical_device 150, other 41, unknown 9) |
| Unique base ingredients | 1654 (6365 ingredient rows, 105 inactive/excipient) |
| Unique formulations (category medicine) | 3743 |
| Combination medicines | 1627 |
| Unique products | 5507 identity keys / 5527 product listings (858 with a brand) |
| Unique price records | 6268 (JA MRP 2089 · Ceiling 907 · Retail 3098 · PSD historical ceiling 174) |
| Medicines priced by 1/2/3/4 sources | 3346 / 406 / 51 / 1 |
| Source overlaps / links | 852: exact_overlap 748, near_overlap 85, historical_version 11, conflicting_price 4, exact_duplicate 3, probable_duplicate 1 |
| Master view rows | 6608 |
| Unresolved (kept only in source_records) | 138: JA 10, Retail 11, PSD 117 |

## 5. Extraction statistics

| Source | Method | Pages ok/total | Rows | Failed pages |
|---|---|---|---|---|
| Jan Aushadhi | CSV (`utf-8-sig`) | n/a | 2439 | n/a |
| NPPA Ceiling | PyMuPDF text/table | 37/37 | 908 | 0 |
| NPPA Retail | PyMuPDF text | 595/595 | 3111 | 0 |
| Pharma Sahi Daam | RapidOCR | 62/62 | 1042 | 0 |

`raw_record` was compared with the raw source:
- JA: matches on 2439/2439 rows.
- PDF intermediates: match on Ceiling 908/908, Retail 3111/3111 and PSD 1042/1042. Comparison is after reversing the documented U+2400 NUL substitution, which applies to 901 ceiling rows and 22 retail rows.

## 6. Normalization statistics

- Dosage forms: 37 distinct values, all from the vocabulary, 0 empty.
- Strengths:
  - 6154/6365 ingredient rows have a valid Decimal strength with a unit: mg 5195, percent 716, iu 159, ml 54, million_cfu 20, unit 9, au 1.
  - 211 rows have no parseable strength. They are flagged, not guessed.
- Release types: sustained 145, extended 145, prolonged 60, enteric_coated 52, …
- Combinations: active ingredient rows equal `ingredient_count` for every medicine (0 mismatches). There are 0 combinations with fewer than 2 components.
- Aliases: 15 curated aliases (e.g. amoxycillin→amoxicillin, aciclovir→acyclovir). alias_applied counts: JA 34, Ceiling 10, Retail 254, PSD 10.
- Price types are never mixed:
  - JA → `jan_aushadhi_mrp`
  - Ceiling and PSD → `nppa_ceiling_price` (excluding taxes)
  - Retail → `nppa_retail_price` (excluding local taxes/GST)
  - 0 prices are ≤ 0, and 0 per_unit rows lack a unit.

## 7. Duplicate and conflict statistics

- Exact duplicates: Ceiling 1, Retail 2, JA 0, PSD 0. Probable duplicates: Ceiling 1.
- Conflicting price links: 4. Of these, 3 are PSD↔Ceiling price conflicts.
- Price history_status:
  - Ceiling: conflicting 24, historical 8, latest 7.
  - Retail: conflicting 20, historical 3, latest 3.
  - JA: conflicting 2.
- 0 links cross source families. The only links are Ceiling↔PSD and within-source links. No clinical-equivalence or substitution data is stored anywhere.

## 8. Unresolved and review records

- 3804 of 7500 records carry review flags: JA 807, Ceiling 580, Retail 2210, PSD 207.
- 138 records are **not loaded** into curated tables (`needs_review`). They stay in `source_records` and are listed in `reports/review_queue.csv` (JA 10, Retail 11, PSD 117).
- All 892 records that produce no curated row are accounted for: 138 in review, 751 PSD link-only (748 exact + 3 near), and 3 exact duplicates.
- Other review files: `ocr_review_required.csv`, `possible_spelling_variants.csv`, `company_variants.csv`, `line_rejoin_audit.csv` and `duplicate_report.csv`.

## 9. Final database schema (migration 021, not applied)

`supabase/migrations/021_medicine_master_data.sql` is 33,664 bytes, SHA-256 `b9ce41cd…a03f5`. It contains 102 statements: CreateStmt 8, IndexStmt 21, GrantStmt 16, CreatePolicyStmt 6, AlterTableStmt 8, ViewStmt 1. All 7 drops are idempotent `drop … if exists`.

Tables (import row counts): `data_sources` 4, `source_records` 7500, `medicines` 4110, `medicine_ingredients` 6365, `medicine_products` 5527, `medicine_prices` 6268, `ingredient_aliases` 15, `source_record_links` 852. View: `medicine_master_view` (6608 rows in the CSV).

RLS is enabled. `source_records` and `source_record_links` are locked down. No existing migration was modified.

Import SQL `processed/import/medicine_import_p1-372bb7d5e171.sql`:
- 37,521,319 bytes, SHA-256 `a2c1ee7c…0a419` (matches the manifest).
- 77 statements wrapped in `BEGIN … COMMIT`.
- Insert rows equal the CSV rows for all 8 tables.

## 10. Tests performed and results

| Test | Result |
|---|---|
| pytest (127 tests, in-pipeline verify) | 127 passed, 0 failed, 0 errors, 0 skipped (68.6 s) |
| node `--test` (importer) | 4/4 pass |
| `npm run medicine:test` (separate run) | exit 0 |
| `npm run lint` (`tsc --noEmit`) | exit 0, no diagnostics |
| Pipeline validation | 40/40 checks passed, 0 errors, 0 warnings |
| Gate 11 cold rebuild (`processed/.verify`, ingest `--force`) | 10/10 outputs equal `sha256_content`, 375.8 s. OCR spot check of pages 1/31/62 identical |
| Cross-run determinism (15:40 run vs 16:36 run) | 10/10 equal `sha256_content`. OCR boxes identical on 62/62 pages |
| `npm run medicine:import:dry-run` | exit 0. Manifest and SHA-256s verified, no connection opened |
| pglast parse of 021 and the import SQL | both parse |
| `tests/security/run.mjs` | **not run**: remote-only, and it would mutate the remote Supabase project |

Gates 1–12 all pass. The per-gate evidence is in `validation-report.md` §3.

Spec §36 check, Paracetamol 650 mg (`paracetamol|650|mg|tablet`):
- **Ceiling**: ₹2.01 per tablet, SO 1547(E), 2024-03-26, NLEM 2022 (p29, SL 710).
- **JA**: drug code 511, 15's, MRP ₹15.47.
- **Retail**: ₹1.62 per tablet on pages 25 and 30. SO dates 2015-03-25 and 2015-07-13. These are historical prices.
- **PSD**: p45 row 12, S.No 759, P1 exact overlap of SL 710. It is kept as validation_only, so there is no duplicate price row.
- Paracetamol + caffeine combinations stay under their own keys.

## 11. Pharma Sahi Daam vs Ceiling recommendation

**Recommendation: HISTORICAL SOURCE** (`source_role = {historical}`).

Measured basis:
- Ceiling coverage is **0.8271** and PSD coverage is **0.7207**. Rule R3 fired. R1, R2 and R4 did not fire.
- Overlap counts:
  - Exact P1 536 plus exact-truncated P2 212, for 748 exact.
  - Near 85.
  - Conflicts 3.
  - Only-in-PSD 206, most of them older SOs: 1499(E) 101, 1213(E) 62.
  - Only-in-Ceiling 72.
- OCR field accuracy is 0.9899 (232 pairs), and SO-number accuracy is 1.0 (167 pairs).

The working hypothesis was "SECONDARY VALIDATION SOURCE + HISTORICAL SOURCE". The measured numbers **do not confirm it**, because the validation role needs ceiling coverage of at least 0.95 and the measured value is 0.8271.

What this means in practice:
- The 748 exact plus 3 near overlaps are kept as link-only corroboration (`validation_only`), with no duplicate prices.
- 174 PSD-only older-SO rows are loaded as historical `nppa_ceiling_price` rows. By SO date: 2020-03-25 61, 2022-03-30 103, others 10.
- PSD also completed 210 clipped ceiling units.
- 82 near matches and 32 PSD-only items go to review.

## 12. Commands to reproduce from the raw files (cmd, repo root)

The four raw files must stay at the repo root, unchanged (hashes in §3).

```cmd
:: 1. create medicine-data\.venv and install the pinned requirements.txt (one time)
npm run medicine:setup

:: 2. full pipeline: ingest -> normalize -> build/validate/promote -> report -> verify
::    exit 3 = partial (budget reached), so re-run the same command to resume from checkpoints
npm run medicine:pipeline -- --max-seconds 1200

:: 3. tests (pytest + node) and the TypeScript lint
npm run medicine:test
npm run lint

:: 4. verify the import package without connecting to anything
npm run medicine:import:dry-run
```

Individual stages use the same venv interpreter:

```cmd
npm run medicine:ingest -- --max-seconds 600
npm run medicine:normalize
npm run medicine:build
npm run medicine:validate
npm run medicine:verify
node scripts/medicine/run.mjs report
node scripts/medicine/run.mjs export-sql
```

Directly via the venv python: `medicine-data\.venv\Scripts\python.exe medicine-data\run.py <ingest|normalize|build|validate|export-sql|report|verify|pipeline|test> [--sources ...] [--pages ...] [--max-seconds N] [--force]`.

For a fully cold run (fresh OCR), first move or delete `medicine-data\intermediate\cache`, or pass `--force` to ingest. Fresh OCR of the 62 PSD pages takes about 25 min, and the whole pipeline about 38 min.

Remote steps are **not done and need user confirmation**:
- Push migration 021 to the remote Supabase project.
- Run `node scripts/medicine/import.mjs --apply`.

## 13. Known limitations

- Migration 021 and the import SQL were validated by parsing (pglast) and dry-run only.
  - No real-Postgres apply has been done. No local Postgres or Docker is available.
  - The `@pytest.mark.db` apply/RLS test is **not implemented**, and the `--apply` path is untested.
  - RLS lockout and view parity are therefore not verified at runtime.
- `tests/security/run.mjs` was not run, because it is remote-only.
- Gaps that are flagged, not guessed:
  - 211 ingredient rows have no parseable strength.
  - 260 price rows have basis `unspecified`.
  - 21 ceiling units are still truncated.
  - 71 PSD rows are `spacing_unresolved`. No OCR text is silently corrected.
- Retail `needs_review` is dominated by `company_line_rejoined` (1805 of 3111 records, 1285 with no other reason). Phase 2 can separate it using `review_reasons`.
- Most PSD historical prices are `history_status = single`. Phase 2 must filter current ceiling prices on `source_role`/`source_code`/`source_date`, not on `history_status`.
- Retail prices are notified prices as of the SO date (2013–2024), not current prices. Prices of different types or bases are never compared.
- `requirements.lock` (hash pins) was not generated. `requirements.txt` has exact pins.
- `src/lib/database.types.ts` has not been regenerated. Do this after 021 is applied.
- `processed/` is versioned output (spec §37 option A) and is not gitignored.
- The previous OCR cache and ad-hoc check scripts remain in `%TEMP%\medval\` (outside the repo). The cache is proven identical to the new one and can be deleted at any time.

## 14. Recommended next step

1. **User decision**: confirm whether to push migration 021 to the remote Supabase project and then run `node scripts/medicine/import.mjs --apply`.
2. Before that, ideally apply 021 plus the import SQL to a local or staging Postgres and add the real-apply RLS test.
3. After applying, regenerate `src/lib/database.types.ts` and run `tests/security/run.mjs`.
4. Then start **Phase 2: Medicine Matching & Affordable Alternative Engine** on top of `medicine_master_view`. Phase 1 gates all pass, so Phase 2 is unblocked.
