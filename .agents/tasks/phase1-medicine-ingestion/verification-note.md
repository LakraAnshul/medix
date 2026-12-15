# Phase 1 medicine ingestion — verification note (implementation iteration 2)

All runs used the project venv `medicine-data\.venv\Scripts\python.exe` (Python 3.12.0). The system python was never used. Long jobs ran in the background (`medicine-data/logs/job_pipeline.cmd`, log `medicine-data/logs/pipeline.log`, gitignored) and were polled through `reports/verify_progress.json`.

Final promoted dataset: `dataset_version p1-372bb7d5e171`, `pipeline_version 1.0.0+1937928a6e` (iteration 1 was `p1-38fd04b5a228` / `1.0.0+fea71695d0`; only pipeline code changed, so `dataset_version` moved with `pipeline_version`). Evidence: `medicine-data/reports/*.json|csv|md`, `medicine-data/processed/manifest.json`, `medicine-data/reports/pytest.xml`, `medicine-data/reports/verify_report.json`.

## Iteration 2 changes (code review findings)

| # | Finding | Change |
|---|---|---|
| 1 (blocking) | §36 JA/PSD legs untested and unreported | `test_paracetamol_650_end_to_end` now pins JA drug code 511 (`Paracetamol Tablets IP 650 mg`, 15's, MRP 15.47, one `jan_aushadhi_mrp` price row) under `paracetamol|650|mg|tablet`, and PSD page 45 row 12 S.No 759 (bucket `validation_only`, no price row, one `exact_overlap`/P1 link to the ceiling SL 710 record). `report.py` prints a "Spec §36" section for all four sources from processed/ (a source with no row under the key prints "not present"). |
| 2 | Gate 11 placeholder | Filled from `verify_report.json` below. |
| 3 | PSD historical rows read as `single` | Final report "Limitations and Phase 2 handoff" prints the PSD history_status / SO-date breakdown and says Phase 2 must filter on `source_role`/`source_code`/`source_date`, not `history_status`. |
| 4 | Real-apply RLS test described as "skipped" | Reworded here and in the final report: the test is **not implemented**; a real-Postgres apply of 021 + import is required before `import.mjs --apply`. |
| 5 | Missing plan tests | Added: failing validate / failing export leave `processed/` untouched and never call promote (full build over the real intermediate, redirected to tmp roots); `pipeline` stops on ingest exit 3 without running later stages; each `check_sidecars` branch (file_sha256, extractor_version, csv_sha256, pending pages); Adrenaline e2e now asserts the data-produced reason (see below). |
| 6 | Stale import SQL / `processed/` versioning / scratch files | `promote()` deletes `processed/import/medicine_import_*.sql` files other than the current one, after `manifest.json` is written (the two 37.5 MB stale files are gone; test added). Decision: `processed/` stays versioned (spec §37 option A, plan §2 layout) and is not gitignored; stated in the final report. The unreferenced `_probe.py`, `_sample.py`, `_dryrun.txt`, `_piplist.txt`, `_sample_*`, `_pandas_err.txt` scratch files were deleted. |
| 7 | `company_line_rejoined` dominates retail `needs_review` | Not changed (changing `needs_review` semantics is an output behavior change). The final report quantifies it: 1805 of 3111 retail records carry the flag, 1285 have it as their only reason; Phase 2 can separate it through the `review_reasons` arrays. |

Adrenaline (finding 5d), as produced by the data: the plain `ADRENALINE` ceiling row (1547(E), 2024-03-26, per_unit ml, ₹12.23) and the PSD 1213(E)/2020-03-25 row (per_pack, ₹15.61) share the formulation prefix `adrenaline|1|mg|injection|` but differ in price basis/unit, so their `history_group_key`s differ and both stay `single`.

## Commands run (iteration 2, in order)

| Command | Result |
|---|---|
| `python -m pytest tests -c pytest.ini -k "not failed_validate_or_export"` (against the iteration-1 processed/) | 125 passed, 2 deselected, 26.3 s |
| `logs\job_pipeline.cmd` = `npm run medicine:pipeline` → `node scripts/medicine/run.mjs report` → `npm run medicine:validate` → `npm run medicine:import:dry-run` (background) | see below |

`medicine:pipeline` (ingest from page checkpoints → normalize → build/export-sql/validate/promote → report → verify): ingest 2439 / 908 (37/37) / 3111 (595/595) / 1042 (62/62); export-sql 37,480,872 chars, 7504 timestamps; validation 40/40.

PIPELINE_RESULT

Nothing was applied to remote Supabase (no `db:migrate`, no `--apply`). The raw files at the repo root were only opened read-only; validation check `source_files_hash_unchanged` passed (sha256 equal to the manifest).

## Measured results (unchanged from iteration 1 except versions)

Content hashes (`sha256_content`) of `source_records.csv`, `medicine_ingredients.csv`, `ingredient_aliases.csv` and `source_record_links.csv` are identical to iteration 1; the other outputs differ only through the embedded `dataset_version`/`pipeline_version`. Row counts: source_records 7500, medicines 4110, ingredients 6365, products 5527 (5507 distinct identity keys), prices 6268, links 852, master view 6608.

| Source | Pages | Rows | Buckets accepted / review_loaded / review_only / validation_only / rejected / exact dup |
|---|---|---|---|
| Jan Aushadhi CSV | – | 2439 | 1632 / 797 / 10 / 0 / 0 / 0 (344 zero-MRP rows kept as priceless products or review) |
| NPPA Ceiling PDF | 37/37 | 908 | 327 / 580 / 0 / 0 / 0 / 1 |
| NPPA Retail PDF | 595/595 | 3111 | 899 / 2199 / 11 / 0 / 0 / 2 |
| Pharma Sahi Daam PDF (OCR) | 62/62 | 1042 | 84 / 90 / 117 / 751 / 0 / 0 |

PSD vs Ceiling: exact P1 536, exact-truncated-unit P2 212, near 85, conflicting price 3; only in PSD 206, only in ceiling 72; ceiling coverage 0.8271, PSD coverage 0.7207; OCR field accuracy 0.9899 (232 pairs). Rules: R1 not fired, R2 not fired, R3 fired, R4 not fired → **HISTORICAL SOURCE**, `source_role = {historical}`; 174 PSD rows loaded as historical prices (history_status single 159, historical 8, latest 3, conflicting 4).

## Spec §36 — Paracetamol 650 mg (from reports/final_report.md)

- `paracetamol|650|mg|tablet`: ingredient paracetamol, 650 mg, tablet.
- NPPA Ceiling: ₹2.01 per_unit tablet, SO 1547(E) dated 2024-03-26, NLEM 2022, page 29, SL 710.
- Jan Aushadhi: drug code 511 `Paracetamol Tablets IP 650 mg`, 15's, MRP 15.47. The JA Paracetamol 650 mg + Caffeine 50 mg product sits under its own combination key.
- NPPA Retail: 2 price rows (pages 25 and 30), SO dates 2015-03-25 and 2015-07-13.
- Pharma Sahi Daam: page 45 row 12, S.No 759, `2.01(1 Tablet)`, exact P1 overlap of ceiling SL 710 → disposition `validation_only` (not loaded as a price, kept in source_records with the link).

## Quality gates (reports/quality_gates.json)

GATES_RESULT

## Not verified / limitations

- Migration 021 and the 37 MB import SQL were verified only by pglast parsing and AST assertions (tests/test_schema_sql.py) plus the dry-run checks. A real-Postgres apply test (`@pytest.mark.db`, plan §15.1b) is **not implemented**, so the RLS lockout of `source_records`/`source_record_links` and view parity are not verified at runtime. Run 021 plus the import against a real Postgres before `import.mjs --apply` is ever used. The `--apply` path is untested.
- PSD historical prices are mostly `history_status = single` (no group partner); Phase 2 must filter on `source_role`/`source_date`.
- `company_line_rejoined` (retail) is left as a review reason (finding 7 not changed; see above).
- `requirements.lock` (hash pins) was not generated because the step reused the existing venv; `requirements.txt` holds exact pins.
- `src/lib/database.types.ts` was not touched (it carries unrelated uncommitted Phase 2/3 edits); regenerate in Phase 2 after applying 021.
- PSD compact text the segmentation cannot fully consume stays `other` + `spacing_unresolved`; no OCR text is corrected silently.
