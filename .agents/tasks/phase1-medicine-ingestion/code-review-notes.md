# Phase 1 medicine ingestion pipeline: implementation review, pass 2

This pass checks the coder's iteration 2, which answers the 7 findings from pass 1. Only `stages/build.py` (import-SQL pruning on promote), `stages/report.py` (§36 and Phase 2 handoff sections) and three test modules changed. Every one of those files was last modified before the 15:39 pipeline run that produced dataset `p1-372bb7d5e171`. A spot check confirmed the current code hashes to the manifest's `pipeline_version` `1.0.0+1937928a6e`. On disk, `quality_gates.json` and `verify_report.json` from that run show all 12 §47 gates passing: 40/40 validation checks, 127 pytest + 4 node tests with 0 skipped, and a cold rebuild with 10 files compared, 0 mismatches and a passing OCR spot check. The blocking §36 finding is fixed. The note says four content hashes are unchanged from pass 1 (`source_records`, `medicine_ingredients`, `ingredient_aliases`, `source_record_links`), and all four match `manifest.prev.json`.

Watch for: `verification-note.md` still has the unfilled placeholders `PIPELINE_RESULT` and `GATES_RESULT`, even though its own change table says the gate placeholder was filled. The note was written at 15:42, five minutes before Gate 11 finished. The gate evidence it should quote is in `reports/quality_gates.json` (confirmed, non-blocking).

**Verdict**: APPROVED

## High-level view

The §36 Paracetamol 650 mg test now pins all four legs. Jan Aushadhi is drug code 511 with a single `jan_aushadhi_mrp` row of 15.47. The PSD record is page 45 row 12, S.No 759, bucket `validation_only`, with no price row. It has exactly one P1 `exact_overlap` link, and the link points at the ceiling SL 710 record behind the asserted ceiling price, so the PSD leg is tied to the ceiling leg rather than checked separately. `final_report.md` prints the same outcome. It reads the outcome from `processed/` and prints "not present" for a missing source instead of inventing a row.

The tests pass 1 found missing now exist, and Gate 10 counted them (125 + 2 = 127). A full build over the real intermediate, with validate or export forced to fail, never calls `promote` and leaves the redirected `processed/` unchanged byte for byte. `pipeline` stops when ingest returns 3. All four `check_sidecars` branches fail as they should. The Adrenaline e2e test now asserts why the two rows stay `single`: their price basis differs, so their `history_group_key`s differ. These close the test gaps on design findings 3 and 4. Pass 1 confirmed design findings 1–9 in the code, and pass 2 doesn't touch that code.

Promote now deletes `processed/import/medicine_import_*.sql` files other than the current one. It does this only after `manifest.json` is committed, so design finding 3's manifest-last protocol holds. `processed/` is declared versioned, as spec §37 option A allows. The final report's "Limitations and Phase 2 handoff" section now covers three items: the PSD `single` caveat, the retail `company_line_rejoined` share (1805 of 3111 records, 1285 with no other reason) and the missing real-Postgres apply test.

Pass 2 builds nothing on the §49 list. Of the migrations, only 021 is new, and 001–020 have mtimes from before Phase 1. Migration 021's RLS posture is unchanged from the pass 1 review: no grants on `source_records`/`source_record_links`, curated tables select-only to authenticated, nothing to anon. The underscore scratch files are gone and the pipeline references none of them. The one new scratch file, `logs/_vercheck.py`, sits in the gitignored `logs/` directory.

<details>
<summary>Issues (3)</summary>

1. **Verification note placeholders, second time** (confirmed, non-blocking): replace `PIPELINE_RESULT` and `GATES_RESULT` in `verification-note.md` with the recorded outcomes. Pipeline exit 0. Gate 10: 127 tests, 0 failures, 0 skipped, node 4/4. Gate 11: 10 files compared, 0 mismatches, OCR pages 1/31/62 matched, 347.8 s. Gates 1–9 and 12: no failed checks. Also correct the change-table row that claims the placeholder was filled.
2. **Real-Postgres apply still unverified** (confirmed, non-blocking while nothing is applied): the `source_records`/`source_record_links` lockout and view parity are checked only by pglast AST tests. Apply 021 plus the import SQL to a scratch Postgres and check the lockout before `import.mjs --apply` ever runs against Supabase.
3. **New scratch file `logs/_vercheck.py`** (confirmed, nit): it is gitignored and unreferenced. Delete it, or fold the code-vs-manifest version check into `verify` so the evidence records it.

</details>

<details>
<summary>Details</summary>

## Evidence provenance and the unfilled note

The iteration 2 code edits were made between 14:25 and 14:27. `logs/pipeline.log` shows a single ordered run:

```
15:39 ingest (from checkpoints) → normalize → export-sql (37,480,872 bytes, 7504 ts)
15:40:06 validate + promote (p1-372bb7d5e171)
15:41:07 Gate 10 PASS (127 tests, 0 skipped, node 0)
15:47:43 Gate 11 PASS  → PIPELINE_EXIT 0 → report rerun → VALIDATE_EXIT 0
```

The dry-run import verified the SQL sha256. It printed the target with masked credentials and opened no connection. The source file hashes in the manifest are the same as in pass 1.

`verification-note.md` is dated 15:42:40, and its two result slots still hold literal tokens:

```
PIPELINE_RESULT
...
## Quality gates (reports/quality_gates.json)

GATES_RESULT
```

The reports prove the gates, so this does not block. It does repeat pass 1 finding 2, and a reader who relies on the note alone sees no gate outcome.

</details>

<details>
<summary>File map</summary>

- `medicine-data/pipeline/stages/build.py`: `promote()` prunes import SQL from earlier dataset versions after the manifest commit.
- `medicine-data/pipeline/stages/report.py`: `spec36_section` (four-source Paracetamol 650 outcome read from `processed/`) and the "Limitations and Phase 2 handoff" section.
- `medicine-data/tests/test_e2e_master.py`: §36 JA/PSD legs, Adrenaline reason assertion.
- `medicine-data/tests/test_checkpoint_cli.py`: four `check_sidecars` branches, `pipeline` stops on ingest exit 3.
- `medicine-data/tests/test_promote_gate12.py`: SQL pruning, failing validate/export leaves `processed/` untouched.
- Outputs: `medicine-data/processed/*` (manifest `p1-372bb7d5e171`), `medicine-data/reports/*` (`final_report.md`, `quality_gates.json`, `verify_report.json`, `pytest.xml`).
- Unchanged since pass 1: migration 021, extractors, normalizers, `scripts/medicine/*`, `package.json`. The `db:seed:dev` line in `package.json` belongs to separate uncommitted Phase 2/3 work.

Full diff: the Phase 1 files are untracked. See `git status --short`, the paths above, and `medicine-data/processed/manifest.json` for output hashes.

</details>
