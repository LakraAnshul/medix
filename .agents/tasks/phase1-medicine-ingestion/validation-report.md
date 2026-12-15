# Phase 1 medicine pipeline — end-to-end validation report

Run date: 2026-10-06, 16:05–16:50 IST, Windows, cmd. Interpreter: `medicine-data\.venv\Scripts\python.exe` (Python 3.12.0). System Python was not used.
Result: **PASS.** All 12 §47 gates pass on measured evidence. Every required run exited 0 (the two partial ingest chunks exited 3, which means "partial, resume", as designed). One optional step was not run: `tests/security/run.mjs` needs remote Supabase and does not work offline (§1, step 4).

dataset_version `p1-372bb7d5e171` · pipeline_version `1.0.0+1937928a6e` · nothing committed · nothing applied or imported to Supabase.

## 1. Commands run and measured output

Before the run, the existing checkpoint, OCR and progress cache (`medicine-data\intermediate\cache`, 764 files) was moved out of the repo to `%TEMP%\medval\cache_prev`. Every page was therefore extracted fresh from the raw files, including all 62 OCR pages. The previous `processed\manifest.json` was copied aside so it could be compared across runs.

| # | Command (from cmd, repo root) | Measured outcome |
|---|---|---|
| 0 | `certutil -hashfile <file> SHA256` ×4 (before the run) | All 4 hashes equal the plan §1 values (table in §2). |
| 1a | `npm run medicine:pipeline -- --max-seconds 300` (background, log `medicine-data\logs\val_chunk1.log`) | 16:06:19 → 16:14:52, **exit 3 (partial)**. JA 2439 rows. Ceiling 908 rows, 37/37 pages (≈20 s). Retail 3111 rows, 595/595 pages, 0 failed (16:06:42 → 16:09:33, about 171 s, 0.16–0.42 s/page). PSD OCR pages 1–15 (17–27 s/page). |
| 1b | `npm run medicine:pipeline -- --max-seconds 600` (log `val_chunk2.log`) | 16:16:28 → 16:26:44, **exit 3 (partial)**. JA, ceiling and retail resumed from checkpoints in ≈3 s. PSD OCR pages 16–41. |
| 1c | `npm run medicine:pipeline -- --max-seconds 1200` (log `val_chunk3.log`) | 16:26:55 → 16:44:31, **exit 0**. PSD OCR pages 42–62, then `Extraction complete. Records extracted: 1042 (pages ok 62/62, failed 0)` at 16:34:50. normalize took 35 s. export-sql wrote 37,521,319 bytes with 7504 timestamps. Build completed and promoted at 16:36:09 (40/40 validation checks passed, 0 errors, 0 warnings). Report 16:36:11. **Gate 10: PASS** (127 pytest tests, 0 failures, 0 errors, 0 skipped; node 4/4; 68.6 s). **Gate 11: PASS** (cold rebuild 375.8 s, 10/10 files with equal `sha256_content`, OCR spot check on pages 1/31/62 identical in 52.5 s). |
| 2 | `npm run medicine:test` | **exit 0**. pytest printed 127 dots and no F/E/s (`-q` is doubled by `pytest.ini`, so the summary line is suppressed). `node --test`: tests 4, pass 4, fail 0. |
| 3 | `npm run lint` (= `tsc --noEmit`, the repo convention) | **exit 0**, 16:18:15 → 16:19:20 (65 s), no diagnostics. |
| 4 | `tests/security/run.mjs` | **Not run, because it does not work offline.** `tests/security/lib.mjs` requires `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and `SUPABASE_SECRET_KEY`. The suite creates and deletes auth users and fixtures on the remote project through `createClient` and `connect()`. Running it would mutate remote Supabase, which this task forbids. |
| 5 | `npm run medicine:import:dry-run` | **exit 0**. It verified the manifest and the SHA-256 of every listed file. Printed per-table rows: data_sources 4, source_records 7500, medicines 4110, medicine_ingredients 6365, medicine_products 5527, medicine_prices 6268, ingredient_aliases 15, source_record_links 852, medicine_master_view 6608. Import SQL `sha256=a2c1ee7ca5c34356…` (verified). It printed `dry-run only: no connection opened, nothing applied.` The target URL was printed with credentials masked. |
| 6 | Independent read-only checks (an ad-hoc venv-Python script over `processed/`, `intermediate/`, `reports/` and the raw files, using `csv`, `json`, `hashlib`, `pymupdf` and `pglast.parser.parse_sql_json`) | The results feed the gate table in §3, the SQL check in §4 and the §36 results in §5. |
| 7 | OCR/checkpoint determinism: compared the fresh cache against the moved-aside cache from the earlier 15:39 run | OCR box JSON identical on **62/62** pages. Page-checkpoint rows (ignoring `extracted_at`) identical on ceiling 37/37, retail 595/595 and PSD 62/62 pages. |
| 8 | Cross-run manifest comparison (15:40 run vs this run) | Same dataset_version and pipeline_version. **10/10 outputs have equal `sha256_content`.** The raw `sha256` differs only for `data_sources.csv`, `source_records.csv` and the SQL, which contain run timestamps (expected under plan §10). |

Anti-hang discipline: every long job ran in the background with a log, and progress was polled (`*_progress.json`, `verify_progress.json`). Ingest ran in budgeted chunks (`--max-seconds`). verify's subprocesses have 1200/1800 s timeouts. Nothing hung. Wall time for the whole pipeline was about 38 min, of which fresh OCR took about 25 min.

## 2. Raw source immutability (re-hashed after the run)

| File | Bytes | SHA-256 (before = after = plan §1) |
|---|---|---|
| Jan_Aushadhi_Price.csv | 249631 | c4c437ff606c42a29cfecd1da7d5ffc75b20077879f1a3ca0c35c9f4206b8ad4 |
| NPPA_CEILING_PRICE.pdf | 1088757 | e41a251b0eab1e5d38b5ee666d73198b79d73b44eb5c91e4b683d454950820b5 |
| NPPA_RETAIL_PRICE.pdf | 1018543 | de0322f2edd5e7b52e4a2e2d33c949669cc5a17893228fc7a0c7b558e0dff5e1 |
| PHARMA_SAHI_DAAM.pdf | 4891325 | 8bae30c657380ca677bbb22a520357dc3c948e2500ecaf6de2e57f18c27addc0 |

`data_sources.file_sha256` equals the raw hash for all 4 sources. The pipeline's own `source_files_hash_unchanged` check passed.

## 3. §47 quality gates

"Pipeline" means `reports/quality_gates.json` from this run. Every gate is `pass` there with `failed_checks: []`. "Independent" means my own read-only measurements on the promoted files.

| Gate | Requirement | Pipeline | Independent measured evidence | Result |
|---|---|---|---|---|
| 1 | All four sources processed | pass | `source_records`: JA 2439, Ceiling 908, Retail 3111, PSD 1042 (total 7500). Each equals the intermediate CSV row count. Serials are contiguous 1..N for all 4. Pages ok/total: ceiling 37/37, retail 595/595, PSD 62/62, 0 failed. `ingestion_report.json` status `ok` for all 4. PSD `serial_gaps: []`. | **PASS** |
| 2 | Every extracted record has source provenance | pass | 0 records missing source_id, row, serial, page (for PDFs), a 64-hex `record_hash`, extraction_method or extracted_at. 0 products, prices or links with an unresolved source_record or data_source. 892 records produce no curated row, and **all 892 are accounted for**: 138 in `review_queue.csv` (JA 10, retail 11, PSD 117), 751 PSD link-only (748 `exact_overlap` + 3 `near_overlap`), and 3 `exact_duplicate` (ceiling 1, retail 2). 0 records are unaccounted. | **PASS** |
| 3 | Raw source values preserved | pass | Raw files unchanged (§2). JA `raw_record` equals the raw CSV row parsed with `utf-8-sig` on **2439/2439** rows. PDF `raw_record` equals the fresh intermediate on ceiling 908/908, retail 3111/3111 and PSD 1042/1042 rows (after reversing the documented U+2400 NUL substitution on 901 ceiling and 22 retail rows). An independent PyMuPDF `find_tables()` of ceiling page 29 gives `710 · 2022 · PARACETAMOL · TABLET 650 MG · 1547(E) · 26-Mar-2024 · ¹\0 \02\0.\00\01\0(\01\0 \0T\0a`. Every cell equals the stored raw_record byte for byte, NULs and truncation included. | **PASS** |
| 4 | Medicine names/formulations normalized | pass | 4110 medicines, 0 with empty canonical_key, canonical_name, normalized_name or search_name. canonical_key is unique. 0 unresolved medicine FKs. Medicines priced by 1/2/3/4 sources: 3346/406/51/1. 15 curated aliases (e.g. amoxycillin→amoxicillin, aciclovir→acyclovir). | **PASS** |
| 5 | Multi-ingredient medicines represented structurally | pass | 1627 combination medicines and 6365 ingredient rows (105 inactive or excipient). For category=medicine, active ingredient rows equal `ingredient_count` for every medicine (0 mismatches). 0 combinations with fewer than 2 components, and 0 non-combinations with 2 or more. Example: "Caffeine 25 mg + Paracetamol 500 mg Tablet" has components (1) paracetamol 500 mg and (2) caffeine 25 mg. | **PASS** |
| 6 | Dosage forms and strengths normalized | pass | 37 distinct dosage_form values, all in `vocab/dosage_forms.csv`, 0 empty. 6154/6365 ingredient rows carry a strength, and all of those are valid Decimals with a unit (mg 5195, percent 716, iu 159, ml 54, million_cfu 20, unit 9, au 1). The remaining 211 rows have no parseable strength and are flagged (`strength_unparsed` etc. in the review queue), not invented. Release types are normalized (sustained 145, extended 145, prolonged 60, enteric_coated 52, …). | **PASS** |
| 7 | Price types and price units distinguished | pass | 6268 price rows. Source → type is never mixed: JA→`jan_aushadhi_mrp` (per_pack, not_stated) 2089; ceiling→`nppa_ceiling_price` (excluding_taxes) per_unit 795, per_pack 66, unspecified 46; retail→`nppa_retail_price` (excluding_local_taxes_gst) per_unit 2816, per_pack 70, unspecified 212; PSD→`nppa_ceiling_price` 174. 0 prices ≤ 0 or unparsed. 0 per_unit rows lack a unit. The 344 JA zero-MRP records produce 0 price rows. 477 truncated ceiling units were completed and flagged `price_unit_completed`. | **PASS** |
| 8 | Historical records preserved | pass | Retail: 3098 price rows from 3111 records (the other 13 are 11 in review and 2 exact duplicates). SO-date years 2013–2024 (2013: 24 … 2024: 503). history_status for retail is historical 3, latest 3, conflicting 20, single 3072. 6 history groups contain more than one SO date, and there are 11 `historical_version` links. 174 PSD-only older-SO rows are loaded as historical ceiling prices (2020-03-25: 61, 2022-03-30: 103, …). No price row was dropped (pipeline `history_rules` check). | **PASS** |
| 9 | Pharma Sahi Daam overlap quantified | pass | total_psd 1042, total_ceiling 908. exact (P1) 536, exact with truncated unit (P2) 212, near 85 (P3 alias 3, P4 OCR formulation 47, P5 OCR strength 35), conflicting_price 3, only_in_psd 206, only_in_ceiling 72. Ceiling coverage 0.8271, PSD coverage 0.7207. Dispositions sum to 1042 (validation_only 751, loaded_historical 174, review_near 82, review_only 32, conflict 3). Links in processed match: exact_overlap 748 (= 536 + 212), near_overlap 85. OCR field accuracy 0.9899 over 232 pairs, SO number accuracy 1.0 over 167 pairs. Mean record confidence 0.9168. Overlap CSV has 1042 rows. Rule R3 fired, so the recommendation is **HISTORICAL SOURCE**. The working hypothesis (validation + historical) was **not** confirmed, because ceiling coverage is below 0.95. | **PASS** |
| 10 | Validation tests pass | pass | Inside the pipeline: 127 pytest tests, 0 failures, 0 errors, 0 skipped, 0 skipped e2e; node 4/4; 68.6 s. Run separately: `npm run medicine:test` exit 0. `npm run lint` (tsc) exit 0. | **PASS** |
| 11 | Reproducible from the raw files | pass | Cold rebuild into `processed/.verify` (fresh checkpoint root, ingest `--force`): 10/10 files have equal `sha256_content`, 0 mismatches, 375.8 s. OCR spot check: pages 1/31/62 re-OCR'd cold are identical. My additional checks: the fresh OCR of all 62 pages is identical to the earlier run's cache, and the content hashes of all 10 outputs are identical across two independent full runs (15:40 and 16:36). | **PASS** |
| 12 | No unsupported medical equivalence assumptions | pass | Link types are only exact_overlap 748, near_overlap 85, historical_version 11, conflicting_price 4, exact_duplicate 3 and probable_duplicate 1. **0 links cross source families**: no JA↔retail or JA/retail↔ceiling links, only ceiling↔PSD and within-source links. No CSV column matches substitut, interchangeab, therapeutic, bioequival or equivalent_to. The only "substitut" in migration 021 is the disclaimer comment "No column states or implies clinical equivalence or substitution". Brands stay separate products (5527 products, 858 with a brand). Pipeline checks `no_clinical_equivalence` and `non_medicine_test_items` passed. | **PASS** |

## 4. Import SQL and migration (dry-run only, nothing applied)

`pglast` 8.5 (embedded PostgreSQL parser 18.6), `parse_sql_json`:
- `supabase/migrations/021_medicine_master_data.sql`: 33,664 bytes, SHA-256 `b9ce41cd…a03f5`, **parses**, 102 statements (CreateStmt 8, IndexStmt 21, GrantStmt 16, CreatePolicyStmt 6, AlterTableStmt 8, ViewStmt 1, …). All 7 DropStmt are idempotent `drop trigger/policy if exists` placed before the matching create.
- `processed/import/medicine_import_p1-372bb7d5e171.sql`: 37,521,319 bytes, SHA-256 `a2c1ee7c…0a419` (equals the manifest), **parses in 10.4 s**, 77 statements. The first statement is `BEGIN` and the last is `COMMIT`. Insert rows per table equal the CSV rows for all 8 tables (4 / 7500 / 4110 / 6365 / 5527 / 6268 / 15 / 852). The pipeline's `import_sql_dry_run` check also passed (no deletes on protected tables, timestamp count matches).
- The CSVs are valid: the dry-run re-verified every manifest SHA-256, and the independent checks parsed every CSV with `csv.DictReader`.
- Not verified: applying 021 plus the import to a real Postgres. No local Postgres or Docker daemon is available. RLS behaviour is therefore checked by parsing only.

## 5. §36 Paracetamol 650 mg (queried from processed data)

The query is identified as ingredient = paracetamol, strength = 650 mg, form = tablet. It resolves to exactly one single-ingredient medicine: `paracetamol|650|mg|tablet`, "Paracetamol 650 mg Tablet", ingredient_count 1. The combination `caffeine|50|mg + paracetamol|650|mg|tablet` is a **separate** medicine and is not merged.

| Source | Result | Evidence |
|---|---|---|
| NPPA Ceiling | **Found** | Page 29, row 14, SL No 710, NLEM 2022, **SO 1547(E), SO date 2024-03-26, ₹2.01, price basis per_unit, unit tablet**, tax status excluding_taxes. Raw price text is `¹ 2.01(1 Ta` (unit clipped in the PDF). It was completed to "tablet" and flagged `price_unit_completed`. `corroborated_by_psd=true`. |
| Jan Aushadhi | **Found** (single-ingredient) | Sr No 1730, drug code 511, "Paracetamol Tablets IP 650 mg", pack 15's, MRP ₹15.47, `jan_aushadhi_mrp`, per_pack, tax not stated. Drug code 2128 "Paracetamol 650mg and Caffeine 50mg Tablets IP" (MRP 17.81) is correctly kept under the combination key, not this one. |
| NPPA Retail | **Found** (2 rows) | Page 25, S.No 146: "Paracetamol 650mg tablet", Biochem Pharmaceuticals, ₹1.62 per tablet, SO 847(E), 2015-03-25. Page 30, S.No 192: brand "Leemol – 650 tablet", All Kind Healthcare / Leeford, ₹1.62 per tablet, SO 1897(E), 2015-07-13. Both are `nppa_retail_price`, excluding local taxes/GST, and historical notified prices (2015), not current prices. Four Paracetamol 650 + Caffeine 50 combinations (pages 101, 245, 289, 350) are kept separate. |
| Pharma Sahi Daam | **Found as evidence only, no price row** | Page 45, row 12, S.No 759: OCR `PARACETAMOL · TABLET650MG · 2.01(1 Tablet) · 1547(E) · 26-Mar-2024`. This is a P1 exact overlap of ceiling SL 710, disposition `validation_only`, so by design no PSD price row exists (to avoid double counting). S.No 758 (`ORALLIQUID650MG/5 ML` → oral liquid 130 mg/ml) is a different formulation and is not counted. |

No result was fabricated. All four sources contain the normalized formulation, and the PSD hit is a corroborating link rather than a separate price.

## 6. Known limitations (none fails a gate)

- 3804 of 7500 records carry review flags. 138 are not loaded into curated tables (`normalization_status=needs_review`). They are kept in `source_records` and listed in `review_queue.csv`. 1805 retail records are flagged mainly because of `company_line_rejoined`.
- 211 ingredient rows have no parseable strength, 260 price rows have basis `unspecified`, and 21 ceiling units are still truncated. All of these are flagged, not guessed.
- PSD role is `historical` only. Ceiling coverage of 0.8271 is below the 0.95 needed for the validation role.
- Migration and import were checked by parser only. No real-Postgres apply or RLS test was run, and `tests/security` was not run (it is remote-only).
- Side effects of this run: `medicine-data/processed/`, `reports/`, `intermediate/` and `logs/val_chunk{1,2,3}.log` were regenerated, with content identical to the previous run per §1 row 8. `intermediate/cache/` was rebuilt fresh. The previous cache was moved to `%TEMP%\medval\cache_prev`, and it is still there along with the ad-hoc check scripts and logs (the delete was declined). It is proven identical to the new cache, so it can be removed at any time.
