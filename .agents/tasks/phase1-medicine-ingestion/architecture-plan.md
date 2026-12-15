# Phase 1 — Medicine Data Ingestion: Architecture Plan

> **STATUS: FINAL** — design closed after review round 3 (`design-review.json`: 1 HIGH, 8 MEDIUM, 12 NIT, all resolved in the plan body; responses in §26). There is no further design re-review; the implementation reviewer checks the code against the §26 "implementation must" column. Do not re-architect during implementation.

Authoritative spec: `.agents/skills/tasks/phase1-medicine-ingestion.md` (§1–§50). Where this plan and the spec disagree, the spec wins. Every design decision below cites the measured fact it rests on (section 1). Numbers in section 1 were measured in this step from the real files; numbers that can only be known after the full pipeline runs are explicitly marked "to be measured".

Paths are relative to the repo root `c:\Users\anshu\OneDrive\Documents\GitHub\medix-healthcare` unless absolute.

## 0. Overview

The pipeline is a Python 3.12 package under `medicine-data/` run from a project-local venv (`medicine-data/.venv`), driven by additive npm scripts through a small Node launcher. It reads the four immutable sources in place at the repo root, verifies their SHA-256 hashes, extracts every row with full provenance into per-source intermediate files (page-checkpointed for the PDFs, page-cached for OCR), normalizes them with small deterministic, unit-tested `normalize_*`/`parse_*` functions, resolves duplicates/history/conflicts, runs the Pharma Sahi Daam (PSD) vs NPPA Ceiling overlap analysis, builds the master dataset and the import SQL into a staging directory, validates the staged set, and only then promotes it (normalized CSVs + a denormalized `medicine_master_view.csv` + import SQL, with `manifest.json` written last as the commit marker, §2.3a) and writes reports. A new migration `supabase/migrations/021_medicine_master_data.sql` defines the same model in Postgres with RLS; the import SQL is a deterministic load file syntax-checked with `pglast` — nothing is applied to the remote Supabase project in Phase 1.

```
RAW (repo root, read-only, hashed)
  → EXTRACTION      intermediate/<source>_raw.csv  (+ cache/ page checkpoints, OCR cache)
  → CLEANING        text repair: line re-join, \x00 fragments, OCR artefacts (raw kept)
  → NORMALIZATION   names, ingredients, strengths, forms, release, packs, companies, prices, SO/dates
  → OVERLAP         PSD vs NPPA Ceiling one-to-one passes, dispositions, role rules
  → DUPLICATE / CONFLICT RESOLUTION  unit completion, exact / probable / historical / latest / conflicting
  → BUILD           processed/.staging/*.csv + .staging/import/medicine_import_<dataset_version>.sql
  → VALIDATION      .staging (incl. SQL parse + dry-run checks) → validation_report.json, quality_gates.json
  → PROMOTE         per-file atomic_write into processed/, manifest.json written LAST (commit marker)
  → REPORT / VERIFY reports/ (final_report.md) · Gates 10/11
```

Technology stack (locked once approved):

| Concern | Choice | Why |
|---|---|---|
| Runtime | CPython 3.12 (system install), venv `medicine-data/.venv` | System pandas 2.2.3 is broken; global site-packages must not be touched. |
| Text PDFs (Ceiling, Retail) | PyMuPDF `pymupdf==1.28.2`, `Page.find_tables()` | Measured: ceiling 908/908 rows, retail 3111/3111 rows recovered with correct 9/7 logical columns; ~0.25 s/page; lazy per-page loading. One engine for both text PDFs keeps behaviour consistent. |
| OCR (PSD) | `rapidocr-onnxruntime==1.4.4` (PP-OCR ONNX models bundled, pure pip) on the page's native embedded JPEG upscaled 2× (INTER_CUBIC) with OpenCV | No Tesseract binary. Probe on pages 1/30/62: mean box confidence 0.968/0.974/0.969 at 2× vs 0.957/0.969/0.960 at 1×; ≈16 s/page. |
| Image ops | `opencv-python==5.0.0.93`, `numpy==2.5.3` | rapidocr dependency; reused for grid-line row segmentation. |
| Tabular I/O | Python stdlib `csv`, `json`, `decimal`, `dataclasses` | Deterministic, no dtype surprises (pandas 3.x changed string/copy semantics). Spec §22 allows "pandas or equivalent". pandas is NOT a dependency. |
| Money/strength arithmetic | `decimal.Decimal`, ROUND_HALF_EVEN | No float drift; reproducible hashes. |
| Tests | `pytest==9.1.1` | Standard for Python. |
| SQL validation (dry-run) | `pglast==8.5` (PG 17 parser, Windows wheel confirmed resolvable) | Docker is installed but the daemon is not running and no `psql`/`supabase` CLI exists, so a local Postgres is unavailable; pglast parses the migration and the import SQL without a server. |
| DB apply (future, guarded) | Node, reusing `scripts/lib/pg.mjs` `connect()` | Existing TLS-pinned connection helper; secrets never logged (`scrub`). Not executed in Phase 1. |
| Launcher | Node `scripts/medicine/run.mjs` | Cross-platform venv-python resolution, works from cmd, no shell string interpolation. |

`pdfplumber`, `pandas`, `pytesseract` are explicitly not used (removed from the earlier probe list).

## 1. Source characteristics (measured)

SHA-256 / size (measured with `hashlib`, read-only):

| File | Bytes | SHA-256 |
|---|---|---|
| Jan_Aushadhi_Price.csv | 249631 | c4c437ff606c42a29cfecd1da7d5ffc75b20077879f1a3ca0c35c9f4206b8ad4 |
| NPPA_CEILING_PRICE.pdf | 1088757 | e41a251b0eab1e5d38b5ee666d73198b79d73b44eb5c91e4b683d454950820b5 |
| NPPA_RETAIL_PRICE.pdf | 1018543 | de0322f2edd5e7b52e4a2e2d33c949669cc5a17893228fc7a0c7b558e0dff5e1 |
| PHARMA_SAHI_DAAM.pdf | 4891325 | 8bae30c657380ca677bbb22a520357dc3c948e2500ecaf6de2e57f18c27addc0 |

### 1.1 Source A — Jan Aushadhi CSV
- UTF-8 with BOM (`EF BB BF`), header `Sr No, Drug Code, Generic Name, Unit Size, MRP, Group Name`, 2439 data rows.
- `Sr No` contiguous 1–2439; `Drug Code` all digits, 2439 distinct (natural key).
- `Generic Name` 2432 distinct; 5 names repeat, all with distinct drug codes: Elastic Net Fixator Bandage ×4 (size only in Unit Size), L-Ornithine L-Aspartate 150mg and Pancreatin 100mg Tablets ×2 (same `10's`, MRP 30.94 vs 18.75 → genuine within-source conflict), Lactulose ×2, Povidone Iodine Ointment ×2, Silver Sulphadiazine cream ×2 (different packs).
- `MRP` all numeric, range 0.00–14062.50, **344 rows have MRP = 0** (e.g. "Cetirizine Tablets IP 5mg | 10's | 0", "Insulin Pen | 1's | 0").
- `Unit Size`: 371 distinct values (`10's` 1174, `1's` 214, `15's` 74, `Vial & Wfi` 31, `100 ml` 29, … `200 MDI`, `Pair in Mono-Pack`, `5 cm X 3 m in Monopack`, `Pack of 4 Sanitary Napkins`).
- `Group Name`: 68 values incl. case/spelling variants (`Anti-fungal`/`Anti-Fungal`, `Anti-retroviral`/`Anti-Retroviral`, `STOMATOLOGICALS`/`Stomatologicals`, `Hemorrhoids & Anal fissures`/`…Fissures`).
- Non-medicines: `Surgical & Medical Consumables` 314 rows (stopcock, belts, cotton, sutures, catheters, diapers, test kits); `Nutraceuticals` 36 (protein powders, energy drink); `Ayurvedic` 5; cosmetics in `Derma Care` (face wash, moisturising cream); `Mosquito Repellent`; hand sanitizers. Keyword false positives exist: "Abdominal Belt Velcro, **Cream** color" matches a dosage-form word.
- Composition grammar: ` and ` in 647 names, `,` 317, `+` 70, ` with ` 43; patterns `A 600mg and B 300mg Tablets`, `A, B and C`, `Caffeine (30mg) + Diphenhydramine (25mg) + …`, `Gliclazide + Pioglitazone + Metformin Tablet (30/15/500 Mg)`, form between name and strength (`Azithromycin Tablets IP 500 mg`), concentrations (`per 5ml` 58, `per ml` 44, `/ml` 11…), ranges (`Diphenhydramine 13-15mg`), spores (`60 Million Spore`, `2.5 billion`).
- Release wording: sustained release 56, extended release 50, prolonged release 35, dispersible 24, gastro-resistant 15+5, delayed 9, controlled 8, enteric coated 7, SR 7, ER 4, MR/CR/XR 1 each; per-component release occurs (`Pantoprazole 40mg (Gastro-resistant) and Domperidone 30mg (Prolonged Release)`).
- Typos observed: Hydrchloride, Glimipride, sustained-relase, Tabelts, Capulses, Inection, Flurouracil, Carboxymethlycellulose. Spelling variants: Amoxycillin (JA) vs Amoxicillin (Ceiling).
- Non-ASCII: NBSP ×35, `’` ×4, `±` ×3, `½` ×2, `α`, `β`.
- Paracetamol: JA has `Paracetamol 650mg and Caffeine 50mg Tablets IP` (a combination — must NOT match single Paracetamol 650 mg); whether a single-ingredient Paracetamol 650 mg tablet exists in JA is to be measured by the pipeline (not assumed).

### 1.2 Source B — NPPA Ceiling PDF
- 37 pages, text layer on every page, producer jsPDF 1.2.61, created 2025-02-11, footer `Print Date :-11/2/2025 14:08:24` (d/m/yyyy).
- `find_tables()` → one table per page, 908 data rows, 7 logical columns, SL No contiguous 1–908.
- NLEM version: 2022 = 731, 2015 = 171, 2011 = 6. SO: 1547(E) 727, 1548(E) 169, 1549(E) 6, 1550(E) 3, 1551(E) 2, plus 1 garbled `1547(E)\nGÿý`. **SO date is 26-Mar-2024 for all 908 rows.**
- Price cell: rupee glyph extracted as `¹`, text is UTF-16 with interleaved `\x00` (`'\x00 \x000\x00.\x002\x008\x00(\x001\x00 \x00T\x00a\x00b'`). **The first line of the price cell is physically clipped at x≈598 pt, beyond the 595.28 pt page edge**; extraction with `TEXT_MEDIABOX_CLIP` disabled returns the same truncated span, so the missing characters are not in the content stream. Measured unit tails: `1 Ta` 229, `1 M` 202, `1 G` 34, `E Vial` 38, `Ea Vial` 24, `1` 20, `` 5, `0.` 2, no `(` 2; complete ones: `1 Tablet)` 117, `1 Capsule)` 84, `Per Metered Dose)` 7, `Each Pack (0.5ml))`, `Cu Meter)`, `IUD)` … Wrapped second lines survive (`(Ea\nPack (3 ml))`). Numeric price prefix parses for 906/908.
- 20 (formulation, dosage&strength) pairs repeat: pack variants (Paracetamol Injection 150 mg ×6 with `Each Pack (3/7/5/4/1/0.5 ml)`), and items listed under both NLEM 2015 (1548) and 2022 (1547) on the same date.
- Strength grammar: `Tablet 300 mg`, `TABLET 600 (A) + 300 MG (B)`, `Tablet 25 mg(A) + 1 Tablet (250 mg+ 12.5 mg) (B)` (combi pack), `INJECTION 2000 IU/ML`, `ORAL LIQUID 250 MG/ 5 ML`, `Cream 2.50%`, `Injection 1% (A) + 1:200000 (5 mcg/ml) (B)`, `DEVICE --`, `Powder For Injection 1000000` (no unit).
- Forms: tablet 338, injection 220(+8), capsule 87, powder for injection 44, oral liquid 29, cream, drops, inhaler, suspension, modified release tablet 8, lozenges, pastilles, gum, pessary, kit, vaccine, device, condom, liquid medical oxygen.
- Paracetamol 650 mg: page 29, NLEM 2022, `PARACETAMOL | TABLET 650 MG | 1547(E) | 26-Mar-2024 | ¹ 2.01(1 Ta` → ₹2.01 per 1 tablet once the truncated unit is completed.

### 1.3 Source C — NPPA Retail PDF
- 595 pages, text layer, producer iLovePDF, created 2025-02-11. `find_tables()` returned exactly one table on all 595 pages; ≈0.24–0.28 s/page (300 pages in 84 s).
- 3111 data rows, S.No contiguous 1–3111, no duplicates, **no row continues across a page break** (zero rows with empty S.No).
- 9 logical columns. Page 1 table is detected with 11 physical columns (merged header cells → `None`); 10 rows elsewhere carry an extra empty cell, producing **column shifts** (Units cell holding a price, Price cell holding an SO like `3242(E)`, SO cell holding a date). Index-based column mapping is therefore wrong for those rows; mapping must use cell geometry.
- Units: 167 distinct (`1 Tablet` 1902, `Tablet` 225, `1 Capsule` 185, `1 ml` 96, `Capsule` 86, `1 ML` 84, `Injection` 45, `Suspension` 36, `Each Pack` 25, `Per ml` 9, `28's Tablet` 9, `10 Tablet(s)`, `Per GM for 25gm Pack`, `200 metred dose`, `Per Pack having 2 prefilled syringe of 1 ML Each` …).
- Prices: plain decimals except 9 (`2.14 WITHD\nRAWAL` ×2, `76.19/200\nml pack`, 6 column-shifted). Up to 3 decimals (`8.007`, `10.596`).
- SO shapes: `9999(E)` dominant, `9999 (E)`, `999E)` (missing paren), `X(E) & Y(E)`, `X(E) and Y(E)`, `X(E) Y(E)`. Date shapes: `dd-Mon-yy` 2259, `dd/mm/yyyy` 555, `yyyy-mm-dd` 271, multi-date `a & b` 12, empty 6, malformed `dd/mm/yyy` 4 (e.g. `23/01/208`), `dd-mm-yyyy` 1. Years 2013–2024 (2024 = 503 rows) — **these are historical notifications, not current prices.**
- Composition (Formulations column): `Each … contains:` 2928 rows, `eq. to`/`equivalent` 1687, release wording 1171; excipients appear (`Praservative: Chlorocresol IP 0.1% w/w`, `Titanium Dioxide IP`); combikits (`Each Combikit contains:- (A) 1 Fluconazole Tablet …`).
- Mid-word line wraps: 2154 continuation lines in the Medicines column start lowercase (`Paracetamo\nl`, `Glibenclami\nde`); companies wrap mid-word (`Akums\nDrugs & Ph\narmaceutica\nls Limited`, `Glenmark P\nharamceutic\nals ltd.`).
- 22 rows contain `\x00`-interleaved UTF-16 fragments + `ÿý` markers — composition text that overflowed into the manufacturer/marketing cells (`'M/s Hetero\nLabs Ltd\n0\x00.\x002\x00m\x00gÿý'`).
- Companies: 704 distinct raw manufacturer strings, 536 marketing; `M/s` prefix on 3013; trailing `/` on 71; legal-form variants (`Windlas Biotech Limited` / `Ltd.` / `Pvt. Ltd.`), `&` vs `and` (`Pure and Cure` / `Pure & Cure`).
- Non-ASCII: `–` 131, `’` 37, `ÿ`/`ý` 32 each, `…` 19.
- Exact duplicate rows (all fields except S.No equal): 2.
- Paracetamol 650 mg single-ingredient tablets: page 25 `Paracetamol 650mg tablet | Paracetamol 650mg | 1 Tablet | 1.62`, page 30 `Leemol – 650 tablet | … Paracetamol 650mg | 1 Tablet | 1.62`; combinations with Caffeine 50 mg on pages 101/245/289/350 (must not match single 650 mg). Paracetamol 100 mg drops (page 2, S.No 13, 3389(E), 05-Nov-13) present as in spec §16.

### 1.4 Source D — Pharma Sahi Daam PDF
- 62 pages, **no text layer**; each page is exactly one embedded JPEG 794×1123 px placed full-page (≈96 dpi on A4). It is a screenshot of the NPPA "Pharma Sahi Daam" web table.
- Columns: S.No., Formulation, Dosage Form & Strength, Ceiling Price (Excluding Taxes) (₹)(Unit), SO Number, SO Date. Page 1 has a title + 16 rows; page 62 ends at S.No 1042 (7 rows). Rows are alphabetical across NLEM lists; light-grey grid lines separate rows; dates wrap over three lines (`26-`/`Mar-`/`2024`).
- **Contains SO 1213(E) dated 25-Mar-2020** (e.g. Adrenaline Injection 1 MG ₹15.61 `(1 ML)( Pack)`, Zolpidem 10 mg ₹8.42) — an SO absent from the ceiling PDF (which is 100% 26-Mar-2024).
- OCR probe (rapidocr, 2×): spaces dropped (`TABLET300MG`, `ACETAZOLAMIDESYSTEMIC`, `POWDERFORINJECTION`), `₹` misread as `&` or dropped, full-width `（`, serial `9` read as `6` (conf 0.699), some serials not detected at all (rows 1 and 7 on page 1), header `SO` at 0.56–0.58.
- Sample overlap (pages 1 and 62, 23 rows): all 19 rows with 1547(E)/1548(E) match a ceiling row exactly on formulation, strength, price, SO and date; all 4 rows with 1213(E)/2020 are absent from the ceiling PDF. PSD carries complete units where ceiling is truncated (`ACETYLCYSTEINE INJECTION 200 MG`: ceiling `1 M`, PSD `1 ML`). Spelling variants appear as separate rows in both (`ACICLOVIR` / `ACYCLOVIR`). 1042 − 908 = 134 extra PSD rows is the working hypothesis to be measured, not a conclusion.

## 2. Repository integration & layout

Existing: Vite + React + TS app (`src/`), Node scripts (`scripts/{admin,db,lib,security}`), security tests (`tests/security/run.mjs`), Supabase migrations 001–020 applied via `scripts/db/migrate.mjs` (ledger with SHA-256, one transaction per file), helpers `public.set_updated_at()`, `public.is_admin()`; conventions: header comment block, `set local search_path = public, extensions, pg_catalog;`, `if not exists`, `revoke all … from anon, authenticated` then minimal grants, extensions created `with schema extensions`, migration 017 revoked default anon EXECUTE on functions. No Python environment and no data directories existed.

```
medicine-data/
  requirements.txt            fully pinned (see §2.2)
  run.py                      CLI entry: python medicine-data/run.py <stage> [options]
  pipeline/
    __init__.py  config.py  log.py  io_utils.py (atomic writes, csv/json)  ids.py (uuid5)
    hashing.py               manifest + SHA-256 verification
    checkpoint.py            per-page checkpoint/resume (shared by all PDFs)
    extract/  janaushadhi.py  nppa_ceiling.py  nppa_retail.py  pharma_sahi_daam.py  ocr.py  pdf_text.py
    normalize/ text.py names.py ingredients.py strength.py units.py dosage_form.py release.py
               pack.py company.py price.py so.py dates.py category.py canonical.py ocr_checks.py
    vocab/   dosage_forms.csv  release_types.csv  unit_aliases.csv  ingredient_aliases.csv
             salt_descriptors.csv  protected_names.csv  excipients.csv  category_rules.csv
             company_tokens.csv  price_unit_words.csv  stopwords.csv
    stages/  ingest.py  normalize_stage.py  overlap.py  resolve.py  build.py  validate.py  export_sql.py  report.py  verify.py
  tests/     conftest.py  test_normalize_*.py  test_parse_*.py  test_extract_*.py  test_overlap.py
             test_e2e_master.py  test_schema_sql.py  fixtures/ (short verbatim strings from the sources)
  raw/       source_manifest.json   (paths, sizes, SHA-256, verified_at) — no copies, see §2.1
  intermediate/  jan_aushadhi_raw.csv  nppa_ceiling_raw.csv  nppa_retail_raw.csv  pharma_sahi_daam_raw.csv
                 <source>_raw.meta.json (assembly sidecar, §3.5)
                 normalized/*.jsonl    cache/{ceiling_pages,retail_pages,psd_ocr}/…   (cache/ gitignored)
  processed/ data_sources.csv source_records.csv medicines.csv medicine_ingredients.csv medicine_products.csv
             medicine_prices.csv ingredient_aliases.csv source_record_links.csv medicine_master_view.csv
             import/medicine_import_<dataset_version>.sql
             manifest.json (commit marker, written last)  manifest.prev.json   (.staging/ during a run)
  reports/   ingestion_report.json normalization_report.json validation_report.json quality_gates.json
             duplicate_report.csv ocr_review_required.csv review_queue.csv pharma_sahi_daam_overlap.json
             pharma_sahi_daam_overlap.csv line_rejoin_audit.csv possible_spelling_variants.csv
             company_variants.csv final_report.md
  logs/      (gitignored)
scripts/medicine/run.mjs      venv launcher used by npm scripts
scripts/medicine/import.mjs   dry-run (default) / guarded apply of the import SQL
supabase/migrations/021_medicine_master_data.sql
```

### 2.1 Raw files: read in place, do not copy
The spec's `raw/` copies are adapted: sources stay at the repo root (untracked, immutable) and are opened read-only (`open(path, 'rb')`, `pymupdf.open` read-only). `raw/source_manifest.json` records path, size and SHA-256; every stage re-verifies the hash before reading, and validation re-hashes after the run to prove immutability (Gate 3/11). Copying would duplicate ~7 MB inside OneDrive and add a second mutable copy without improving provenance. If a hash differs from the manifest, that is a new source version (new `dataset_version`, old checkpoints invalidated), logged at WARNING — never an overwrite.

Manifest shape and update semantics (append-only): `{sources: {<source_code>: {path, versions: [{sha256, size, page_count, first_seen_at, current: bool}]}}}`. `page_count` = `doc.page_count` for PDFs, null for the CSV. `ingest` hashes each file at start. If the hash equals the `current` entry, nothing is written. If it differs, a new entry is appended with `current=true` and the previous entry's `current` is set false. Old entries are never edited or removed otherwise. The `current` entry observed at run start (sha256 + page_count) is copied into `ingestion_report.json.sources.<code>.manifest_entry`. Validation compares the before/after re-hash against that recorded entry. It does not compare against whatever the manifest says later.

### 2.2 Environment
- Interpreter resolution (`run.mjs setup`, first hit wins): `MEDICINE_PYTHON` env var → `py -3.12` → `python3.12` → `%LOCALAPPDATA%\Programs\Python\Python312\python.exe` (the path the probe venv was created from, per its `pyvenv.cfg`). Each candidate is probed with `spawnSync(candidate, [...args, '-c', 'import sys; print(sys.version_info[:2] == (3, 12)); print(sys.executable)'], {shell:false, timeout:15000})`. A candidate is accepted only if it prints `True`. The chosen executable is printed. If none qualifies → exit 2 "Python 3.12 not found; set MEDICINE_PYTHON".
- Recreate the venv cleanly from requirements (the probe venv created in this step contains extra probe packages): `rmdir /s /q medicine-data\.venv` then `<resolved python> -m venv medicine-data\.venv` and `medicine-data\.venv\Scripts\python.exe -m pip install --no-input --disable-pip-version-check -r medicine-data\requirements.txt` (run in background with a log; ~3 min measured).
- `requirements.txt` exact pins (versions observed resolving/installing in this step): `pymupdf==1.28.2`, `rapidocr-onnxruntime==1.4.4`, `onnxruntime==1.30.0`, `opencv-python==5.0.0.93`, `numpy==2.5.3`, `Pillow==12.3.0`, `PyYAML==6.0.3`, `Shapely==2.1.2`, `pyclipper==1.4.0`, `six==1.17.0`, `tqdm==4.70.1`, `flatbuffers==25.12.19`, `protobuf==7.36.2`, `packaging==26.3`, `pytest==9.1.1`, `iniconfig==2.3.0`, `pluggy==1.6.0`, `pygments==2.21.0`, `colorama==0.4.6`, `pglast==8.5`, `pytest-timeout==2.4.0` (resolution verified by `pip install --dry-run` in this revision).
- `pglast` is not yet installed in the probe venv, so its embedded PostgreSQL parser version is unverified. After setup the implementer records `pglast.parser.get_postgresql_version()` in `ingestion_report.json.environment` and the final report; the design relies only on it parsing Supabase-compatible DDL (PG ≥ 15 syntax: `nulls not distinct`, `security_invoker`), and `test_schema_sql.py` fails if those statements do not parse.
- Hash pinning: after the first clean install, `setup` writes `medicine-data/requirements.lock` (`pip freeze --all` plus `pip hash` per downloaded wheel from `pip download --no-deps -d <tmp>`); later setups install with `--require-hashes -r requirements.lock` when the lock exists. Generated once, committed by the user, never hand-edited.
- `medicine-data/pytest.ini`: `[pytest]` `testpaths = tests`, `timeout = 300`, `markers = slow, e2e, db`, `addopts = -q -p no:cacheprovider`.
- `.gitignore` additions (append only): `medicine-data/.venv/`, `medicine-data/intermediate/cache/`, `medicine-data/logs/`, `medicine-data/processed/.staging/`, `medicine-data/processed/.verify/`, `medicine-data/**/__pycache__/`, `medicine-data/.pytest_cache/`.

### 2.3 npm scripts (strictly additive to `package.json`)
```json
"medicine:setup":     "node scripts/medicine/run.mjs setup",
"medicine:ingest":    "node scripts/medicine/run.mjs ingest",
"medicine:normalize": "node scripts/medicine/run.mjs normalize",
"medicine:validate":  "node scripts/medicine/run.mjs validate",
"medicine:build":     "node scripts/medicine/run.mjs build",
"medicine:test":      "node scripts/medicine/run.mjs test",
"medicine:pipeline":  "node scripts/medicine/run.mjs pipeline",
"medicine:verify":    "node scripts/medicine/run.mjs verify",
"medicine:import:dry-run": "node scripts/medicine/import.mjs --dry-run"
```
`run.mjs`: resolves `medicine-data/.venv/Scripts/python.exe` (win32) or `.venv/bin/python`; if missing prints "run npm run medicine:setup" and exits 1; `spawnSync(python, ['medicine-data/run.py', stage, ...process.argv.slice(2)], {stdio:'inherit', shell:false, cwd: repoRoot})`; propagates the child's exit code unchanged (including 3 = partial, §14.1). `setup` is the only stage it handles itself (resolves the interpreter per §2.2, creates the venv, pip-installs pinned requirements with `--no-input`). `test` maps to `python -m pytest medicine-data/tests -q` followed by `node --test medicine-data/tests/node/`, and it exits non-zero if either fails (`pytest.ini` `testpaths = tests` is not affected by the `.mjs` files).

Canonical stage order (the only order used anywhere in this plan): `ingest → normalize → overlap → resolve (ceiling unit completion, duplicates L1–L4, history) → build (.staging) → export-sql (.staging/import/) → validate (.staging, incl. SQL parse + dry-run checks) → promote → report → verify`. Overlap precedes resolve because resolve consumes P1/P2 pairs (unit completion, §4.4) and PSD `loaded_*` dispositions (history, §9). export-sql precedes validate so the SQL parse, the dry-run checks (§16) and the SQL hash all exist before anything is promoted. If export-sql or validate fails, nothing in `processed/` changes.

Stages of `run.py`:
- `ingest [--sources a,b] [--pages N-M] [--max-seconds S] [--force]`. `--pages` is accepted only with exactly one `--sources` value. Otherwise exit 2 with "use --pages with a single --sources value". Exit 3 if any requested source still has `pending` pages when the budget runs out (§3.5).
- `normalize`. It refuses stale or partial intermediates (§3.5 sidecar check).
- `build` (= overlap + resolve + build-to-staging + export-sql + validate + promote).
- `validate` (standalone re-validation of the promoted data; it first runs the manifest check of §2.3a).
- `export-sql` (debug/re-run only). It regenerates `.staging/import/` from the current staging CSVs and parses it, and it never promotes. The normal path runs it inside `build`.
- `report`.
- `verify` (Gate 10 + Gate 11, §13.1).
- `pipeline [--max-seconds S]` (= ingest → normalize → build → report → verify). `--max-seconds` is forwarded to `ingest` only, and `--pages` is rejected. If `ingest` exits non-zero (3 = partial, 2 = failure), `pipeline` stops immediately with that code and prints "ingest incomplete (exit N); resume with the same command". Later stages stop the pipeline on their first non-zero exit too.

All stages are non-interactive, idempotent and resumable. `pipeline` never deletes processed outputs before a successful validation (non-destructive, §45).

### 2.3a Promote and the manifest commit marker
Windows/OneDrive gives no atomic directory swap (`os.replace` onto an existing directory fails, and OneDrive holds handles). Promotion is therefore per-file, and a manifest written last commits the set:
1. If `processed/manifest.json` exists, it is renamed to `processed/manifest.prev.json` with `os.replace` (same retry policy as `atomic_write`). From this moment `processed/` has no manifest, so every consumer treats it as incomplete.
2. Each staged file is copied with `io_utils.atomic_write` (temp + fsync + `os.replace` + retries) in a fixed order: `data_sources, source_records, medicines, medicine_ingredients, medicine_products, medicine_prices, ingredient_aliases, source_record_links, medicine_master_view` CSVs, then `import/medicine_import_<dataset_version>.sql`.
3. `manifest.json` (§10) is written with `atomic_write` last. It lists every promoted file with `rows`, raw `sha256` and its content hash.
4. Only after step 3 succeeds is `processed/.staging/` removed. Import SQL files from older dataset versions are not deleted. They stay in `processed/import/` but are not listed in the manifest, so no consumer uses them.

Consumer check (`io_utils.verify_processed(root) -> Manifest`, also implemented in `import.mjs`): `manifest.json` must exist and parse, and each listed file must exist with a raw `sha256` equal to the manifest's. Otherwise the consumer fails with `processed_incomplete` (exit 1, ERROR, listing the missing or mismatching files). Consumers are standalone `validate`, `report`, `verify`, `import.mjs`, the e2e tests (which fail rather than skip on `processed_incomplete`; they skip only when `processed/` has never been built) and the `@pytest.mark.db` test. Recovery from an interrupted promote is to re-run `build`, because staging is kept until step 3 completes. `manifest.prev.json` is only an audit record of the previous set; nothing reads it automatically.

### 2.4 `src/lib/database.types.ts`
Skipped in Phase 1 and noted in the final report: the file sits among uncommitted Phase 2/3 edits, and the frontend does not read medicine tables yet. Phase 2 regenerates types after the migration is applied.

## 3. Extraction strategy per source (§22, §43, §44)

Every extractor emits one intermediate row per source record with: `source_code`, `dataset_version`, `source_file`, `file_sha256`, `source_page` (null for CSV), `source_row` (1-based row within the page's table, or CSV data-row index), `source_serial` (printed Sr No / SL No / S.No as text), `raw_record` (JSON object: column header → cell text exactly as extracted, newlines kept), `raw_text` (OCR only: joined cell text), `extraction_method` (`csv` | `pdf_table` | `ocr`), `ocr_confidence`, `extraction_status` (`extracted` | `partial` | `failed`), `extraction_warnings`, `extracted_at` (run timestamp, excluded from content hashes).

### 3.1 Jan Aushadhi
`csv.reader` with `encoding='utf-8-sig'`, `newline=''`. Header must equal the six expected names exactly (fatal otherwise). Each row: verify 6 cells; keep raw strings verbatim (NBSP etc. untouched in `raw_record`). `source_row` = data-row index; `source_serial` = `Sr No`.

### 3.1a Shared header detection and column mapping (`pdf_text.py`, both text PDFs)
`Table.header` is **never used**: on page 1 of both PDFs it is the title row (`'All Drugs Ceiling Prices'` / `'Retail Price Information'`, one merged 49–555 pt cell), and the real column header is `rows[1]`. On pages ≥ 2 the column header is `rows[0]`. Header text also contains in-cell wraps that whitespace collapse alone does not normalize (`'Ceiling Price (\nExcluding\nTaxes)\n(Rs.)(Per Unit)'` → `Ceiling Price ( Excluding Taxes)…`). One routine handles both:

```python
def _key(s): return re.sub(r"\s+", "", s or "").lower()   # de-spaced, lowercased

def find_header_row(table, expected: list[str]) -> int:
    """Index of the first row whose non-empty cells, de-spaced+lowercased, equal `expected` (same transform)."""
    want = [_key(e) for e in expected]
    for i, row in enumerate(table.extract()):
        if [_key(c) for c in row if c not in (None, "")] == want:
            return i
    raise HeaderNotFound          # -> checkpoint status 'header_mismatch'

def column_ranges(table, h: int) -> list[tuple[float, float]]:
    """x0/x1 of the non-None cells of table.rows[h]; one range per logical column, in order."""
```
Rows `< h` (title) are skipped; rows `> h` are mapped cell-by-cell to the logical column with the **largest horizontal overlap** between the cell bbox and the header-cell range; `None`/empty cells are dropped. Expected lists:
- ceiling: `["SL No","NLEM Version","Formulation","Dosage & Strength","SO Number","SO Date","Ceiling Price (Excluding Taxes) (Rs.)(Per Unit)"]`
- retail: `["S.No","Medicines","Formulations","Manufacturer Name","Marketing Company","Units","Retail Prices (Rs.) (Exclusive Local Taxes/GST)","SO NO","SO Date"]`
Tests (`test_extract_text_pdf.py`, real files): page 1 of each PDF → `find_header_row == 1` and 7 / 9 logical columns; page 2 → index 0; a synthetic table whose header differs by one word → `HeaderNotFound`.

### 3.2 NPPA Ceiling
Per page (checkpointed like retail, §3.5): `page.find_tables()`; require exactly one table; header row located with `find_header_row` (§3.1a) using the ceiling list. Data row = first mapped cell all digits. Columns mapped by `column_ranges` + largest overlap (§3.1a). Price cell: raw kept verbatim (including `\x00` and `¹`); a cleaned copy (`\x00` removed, `¹`→`₹`) goes into `parsed` later. A per-row flag `price_cell_clipped=true` is set when the first line of the price cell has no closing `)` (the measured page-edge clipping). Footer `Print Date :-d/m/yyyy hh:mm:ss` parsed into `data_sources.document_date`.

### 3.3 NPPA Retail (595 pages)
Same page loop. Header row located with `find_header_row` (§3.1a) using the retail list (de-spaced comparison also absorbs in-word wraps like `Manufactu rer`). Columns mapped by geometry via `column_ranges` from that row (never `Table.header`); each row's `Table.rows[i].cells` bboxes are assigned to the logical column with the largest horizontal overlap; empty/`None` cells are dropped. This fixes the 11-column page-1 table and the 10 shifted rows. If a row still has a value that fails its column's shape check (Units cell matching a price regex, Price cell matching an SO regex, SO cell matching a date regex), extraction marks `extraction_status='partial'`, reason `column_shift_suspected`, keeps the raw cells, and the record goes to the review queue (no automatic re-shuffling). Since no row spans pages (measured), there is no cross-page stitching; the code still asserts it (a data row with empty S.No → `continuation_row_unexpected` page warning).

### 3.4 Pharma Sahi Daam (OCR)
1. Per page: `page.get_image_info(xrefs=True)` must return exactly one full-page image; `doc.extract_image(xref)` gives the native JPEG bytes; SHA-256 of those bytes is the cache key component. No re-rendering (re-rasterising adds no information beyond the 794×1123 native image).
2. Decode with OpenCV, upscale 2× (INTER_CUBIC), run `RapidOCR()` once per page; store boxes `{quad, text, conf}` (coordinates divided back to native scale) in `intermediate/cache/psd_ocr/p{NN}.json` together with `{image_sha256, engine:'rapidocr-onnxruntime', engine_version, scale:2, model_files_sha256}`. A cache file is reused only if all keys match.
3. Column bands: locate header boxes (`S.No.`, `Formulation`, `Dosage Form`, `Ceiling Price`, `SO`/`Number`, `SO`/`Date`) on each page; column boundaries = midpoints between header left edges (page 1 has the title above; measured left edges ≈ 58/111/404/547/650/722 px native). Header words are matched case-insensitively on compact text (`SO` was read at 0.56–0.58 confidence, so header matching ignores confidence). If fewer than 4 of the 6 header anchors are found on a page, the boundaries of the nearest previous page with a detected header are reused (all pages share one layout), page warning `header_not_detected`; if no page has yet produced boundaries, the measured defaults above are used and the warning is `header_defaults_used`.
4. Row segmentation: detect horizontal grid lines (grayscale → adaptive threshold → morphological open with a wide 1-px-high kernel → rows of long horizontal runs) inside the table region; row bands = consecutive line pairs. Cross-check: one SO-Number box (regex `\d{2,5}\s*\(?E\)?`) per band. If line detection disagrees with the SO-anchor count, fall back to bands centred on SO-number box y-centres (midpoints between consecutive anchors) and add page warning `row_segmentation_fallback`.
5. Cell text = boxes in band ∩ column (box assigned by its x-centre), ordered by y then x, joined with a single space. `raw_text` and per-cell raw OCR text are preserved verbatim in `raw_record`; `ocr_confidence` = minimum box confidence over the record's data cells; per-cell confidences kept in `raw_record`. A derived `ocr_clean` copy per cell (never replacing raw) applies only deterministic, information-preserving transforms: NFKC (full-width `（` → `(`), whitespace collapse, and a space inserted at every letter↔digit boundary (`TABLET300MG` → `TABLET 300 MG`). Word-run splitting (`ACETAZOLAMIDESYSTEMIC`, `POWDERFORINJECTION`) is NOT done here. Display text is restored only by lexicon reconstruction (§12), and that is flagged. Dosage form and release are recognized from the compact leading run by the PSD compact-segmentation rule in `normalize_dosage_form` (§4.1), so `dosage_form` in the overlap block keys does not depend on spacing.
6. Serial assignment (the expected sequence is continuous across pages, `expected` starts at 1). For each row band, let `s_ocr` be the parsed serial and `c` its box confidence:
   - `s_ocr` missing / non-numeric, or `c < 0.85` → use `expected`, `serial_inferred=true`, queue `serial_not_detected` / `serial_low_confidence`.
   - `s_ocr == expected` → accept.
   - `s_ocr > expected`, `c ≥ 0.85`, and the next band's OCR serial (if readable with `c ≥ 0.85`) equals `s_ocr + 1`, or this is the last band of the page and the next page's first readable serial is greater than `s_ocr` → accept `s_ocr`; record a `serial_gap` covering `expected … s_ocr−1` (**blocking validation error**, Gate 1) and write one `ocr_review_required.csv` row per missing serial with `reason=row_missing`.
   - any other case (`s_ocr < expected`, or an unconfirmed jump) → use `expected`, `serial_inferred=true`, queue `serial_ocr_mismatch`.
   - In all cases `expected` = assigned serial + 1.
   Validation (not circular): (a) zero `serial_gap` entries; (b) the **last row on page 62 must be OCR-read** (`serial_inferred=false`, `c ≥ 0.85`) and equal the record count, else error `last_serial_unverified`; (c) per page, the first and last OCR-read serials `f`, `l` (at positions `i_f`, `i_l` in the page's row list) satisfy `l − f == i_l − i_f`, else error `page_serial_inconsistent`; (d) `serial_inferred` count is reported. A dropped row therefore surfaces as a gap instead of renumbering every later row.

### 3.5 Page-aware checkpoint/resume (shared by all PDFs, mandatory for retail and PSD)
- `checkpoint.py` writes one JSON file per page: `intermediate/cache/<source>_pages/p{NNN}.json` = `{file_sha256, extractor_version, page, status: ok|failed|no_table|header_mismatch, rows:[…], warnings, error, elapsed_ms}`, written atomically (temp file + `os.replace`).
- `extractor_version` is computed, not hand-maintained: `f"{EXTRACTOR_SEMVER}+{sha256(source bytes, CRLF→LF, of pipeline/extract/<source>.py, pdf_text.py, ocr.py, checkpoint.py)[:10]}+pymupdf{pymupdf.VersionBind}"` (OCR pages add `+rapidocr{ver}+scale2`). Any change to extractor code or engine version therefore invalidates that source's checkpoints automatically. Normalizer changes do not, because normalization reads the intermediate CSV and is cheap to re-run.
- Resume: a page is skipped if its checkpoint exists with matching `file_sha256` + `extractor_version` and `status == ok`. A checkpoint that fails to parse as JSON or lacks required keys is treated as absent (WARNING `checkpoint_corrupt`, page re-extracted). Failed pages are retried once per run; still-failing pages stay `failed`, the run continues, and the page is listed in `ingestion_report.json`. `--force` ignores checkpoints (it never deletes them; they are overwritten page by page).
- Single-writer lock (OS-held, no PID liveness check — `os.kill(pid, 0)` calls `TerminateProcess` on Windows and PIDs are reused): on start the extractor opens `intermediate/cache/<source>.lock` (`os.open(O_RDWR|O_CREAT)`, never deleted) and takes a non-blocking exclusive lock on byte 0: `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)` on Windows, `fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)` on POSIX. If acquisition fails (`OSError`), the stage exits 2 with "another run is extracting <source>" (ERROR). The OS releases the lock when the holder exits or crashes, so no stale-lock handling exists. After acquiring, `{pid, started_at}` is written into the file for diagnostics only. Released (`LK_UNLCK` / `LOCK_UN`) and closed in `finally`. This prevents two background chunks from racing on the same checkpoints.
- Atomic writes on OneDrive: `io_utils.atomic_write(path, bytes)` writes `path.tmp-<pid>`, `fsync`s, then `os.replace` with up to 5 retries on `PermissionError` (backoff 0.1·2ⁿ s, n = 0..4; OneDrive/AV transiently hold handles). Exhausted retries: checkpoint/output writes → fatal (exit 1, temp removed); progress-file writes → WARNING only, never fatal.
- Progress file: after each page, `intermediate/cache/<source>_progress.json` = `{source, total_pages, ok, failed, pending, last_page, elapsed_s, eta_s, updated_at}` is written atomically, so the agent can poll a small file instead of tailing logs.
- Memory: the PDF is opened once per run and pages are loaded one at a time (`page = doc.load_page(i)`, dropped after use). `pymupdf.TOOLS.store_shrink(100)` runs every 25 pages to empty MuPDF's object cache. Nothing is materialised for the whole document; rows go to the per-page checkpoint, not to an in-memory list.
- `--pages N-M` limits work to a chunk (single source only, §2.3). `--max-seconds S` stops starting new pages once the budget is spent; the page in progress finishes. If any page of a requested source is still `pending` at that point, `ingest` logs "partial; resume with the same command" (INFO) and exits **3**. A `--pages` chunk that completes its range, but leaves pages outside the range pending, also exits 3, because the source is not assembled. Assembly then writes `intermediate/<source>_raw.csv` in page/row order from every `ok` checkpoint. It runs only when no page of the source is `pending`, even if some are `failed`. Missing pages are listed in `ingestion_report.json` → `pages_failed`, and normalize/build still run so every report is produced. Validation check `all_pages_processed` is an error, though, so nothing is promoted to `processed/` and Gate 1 fails until those pages succeed. If pages are still `pending`, assembly is skipped. The previous CSV and sidecar are left untouched.
- Assembly sidecar: assembly writes the CSV, then `intermediate/<source>_raw.meta.json` = `{source_code, file_sha256, extractor_version, pages_total, pages_ok, pages_failed:[…], rows, csv_sha256, assembled_at}` (both via `atomic_write`, sidecar second, so a sidecar always describes a complete CSV). The JA CSV gets the same sidecar (`pages_total=null`). `normalize` checks each source before reading it:
  - the sidecar exists;
  - `file_sha256` equals the current raw-manifest entry recorded at run start (§2.1);
  - `extractor_version` equals the value computed from the current code;
  - `csv_sha256` equals the SHA-256 of the CSV on disk;
  - `<source>_progress.json` has `pending == 0`.
  If any check fails, `normalize` exits 2 with `intermediate_stale` (ERROR, naming the source and the failing field) and reads nothing.
- Background invocation (Windows/cmd, agent tool with `run_in_background=true`): `npm run medicine:ingest -- --sources nppa_retail --max-seconds 540 > medicine-data\logs\ingest_retail.log 2>&1`, then poll `nppa_retail_progress.json` with a short `type` command (15 s timeout) until `pending == 0`. Exit 3 (or `pending > 0` in the progress file, which is the signal the agent reads instead of `%ERRORLEVEL%`) means "re-issue the same command". It resumes from checkpoints. PSD: `--sources pharma_sahi_daam --pages 1-10 --max-seconds 300`, then 11-20 … 61-62. The chunks before the last exit 3 by design.
- Logs: `[k/595] Processing NPPA retail page k … rows=6 (0.25s)` at INFO for every page (spec §44 format), failures at ERROR with page number, periodic `[k/595] elapsed=…s eta=…s`. End-of-run summary (§44) ownership: `ingest` prints per source `Extraction complete` / `Records extracted: X`; `build` prints the full three-line block per source and in total — `Records extracted: X` / `Records requiring review: Y` / `Duplicates: Z` — because Y and Z exist only after resolve/validate. Normal records are never logged individually.
- Expected cost (measured): retail ≈2.5 min, ceiling ≈10 s, PSD OCR ≈16–17 min (62 × ~16 s) — OCR is therefore run in background chunks of ~10 pages (`--sources pharma_sahi_daam --pages 1-10 --max-seconds 300`), polling the log; reruns are cache hits (seconds).

## 4. Cleaning & normalization strategy (§8–§14, §24–§28)

Raw values are never overwritten: `source_records.raw_record` keeps extracted text verbatim; every curated table carries `raw_*` companions; per-record normalization output is stored in `source_records.parsed_record` (JSON) so each record's own raw→normalized mapping stays auditable even when several records share one canonical medicine.

### 4.1 Function inventory (all pure, deterministic, unit-tested; module in brackets)
| Function | Input → output | Notes from sampled data |
|---|---|---|
| `clean_cell_text(s)` [text] | raw cell → cleaned text + flags | NFC; NBSP→space; `’`→`'`; `–`→`-`; `…`→`...`; strips `\x00`-interleaved UTF-16 fragments and `ÿý`/`þÿ` markers into `overflow_fragments` (flag `pdf_text_overflow`); collapses whitespace; keeps original separately. |
| `rejoin_wrapped_lines(lines, lexicon)` [text] | cell lines → single string | Tokens per line boundary: `a` = trailing alphabetic run of line i (`re.search(r"[A-Za-z]+$", line_i)`, may be None if the line ends in a digit/punctuation), `b` = leading alphabetic run of line i+1 (`re.match(r"[A-Za-z]+", line_j)`); lexicon lookups are lowercased. Rules, first match wins: (1) line i ends with `-` → join without space, keep hyphen (`Bis-\nglycinate`); (2) `a` or `b` is None → join with a space; (3) `a` in lexicon **and** `b` in lexicon → join with a space (`as sustained`+`release)mg` → `as sustained release)mg`; `Cream`+`base`); (4) `b` starts lowercase and (`a+b` in lexicon or `b` not in lexicon) → join without space (`Paracetamo`+`l`, `Glenmark P`+`haramceutic`+`als ltd.`, `Metformin H`+`ydrochloride`); (5) `a+b` in lexicon → join without space; (6) else join with a space. Lexicon = Jan Aushadhi name tokens (clean CSV text) + ceiling tokens that do not touch a line edge + curated `company_tokens.csv` + `stopwords.csv` + release/dosage-form vocab words. Every no-space join recorded in `line_rejoin_audit.csv` (source, page, row, column, a, b, rule). Tests: `['as sustained','release)mg']` → `as sustained release)mg`; `['Paracetamo','l']` → `Paracetamol`; `['Glenmark P','haramceutic','als ltd.']` → `Glenmark Pharamceuticals ltd.`; `['Cream','base']` → `Cream base`. |
| `normalize_name(s)` [names] | display + `normalized_name` (lowercase, ASCII-folded, punctuation→space, collapsed) | Never merges by similarity. Pharmacopoeia tags (`IP`, `BP`, `USP`, `Ph.Eur`) removed into `pharmacopoeia`. |
| `normalize_ingredient(s)` [ingredients] | `{ingredient_name, normalized_ingredient_name, base_ingredient_name, salt_form, alias_applied}` | Curated `ingredient_aliases.csv` only (alias, canonical, alias_type ∈ spelling_variant/inn_variant/abbreviation/salt_form, source_example, rationale): e.g. amoxycillin→amoxicillin, aciclovir→acyclovir, cetrizine→cetirizine, hcl→hydrochloride, hydrchloride→hydrochloride, glimeperide/glimipride→glimepiride, potassium clavulanate→clavulanic acid (salt_form potassium), acetaminophen→paracetamol. Salt stripping (§4.3) via `salt_descriptors.csv`, guarded by `protected_names.csv`. Fuzzy similarity is used only to write `possible_spelling_variants.csv` suggestions (difflib ratio ≥ 0.90 between distinct normalized ingredient tokens); suggestions are never applied. |
| `parse_composition(text, source)` [ingredients] | list of components `{raw_ingredient_text, name, strength…, equivalent_of, release_type, is_active, component_order}` | Source-specific front-ends: JA name grammar (split on ` and `, `,`, `+`, `&`, `/`-strength lists like `(30/15/500 Mg)` distributed in order; ` with ` only for category=medicine), ceiling `(A)/(B)/(C)` letter mapping between Formulation and Dosage&Strength (a value without unit inherits the next stated unit, flag `unit_inherited`), retail `Each … contains:` lead-in stripped, components found by sequential `<name> [IP|BP|USP] [-|–|:]? <number> <unit>` matching, `X eq. to Y n unit` → component Y with strength n (raw X kept in `equivalent_of`), excipients (`Preservative:`, `Colour:`, `Excipients`, `q.s.`, `excipients.csv` names such as titanium dioxide, chlorocresol, methylparaben) → `is_active=false`. Combikit / combi-pack text → `needs_review: combination_pack`. Unparseable → zero components + review. |
| `normalize_strength(s)` [strength] | `{strength_value, strength_value_max, strength_unit, strength_basis, denominator_value, denominator_unit, concentration_value, concentration_unit, raw_strength}` | Mass canonical unit mg (g/gm/gram ×1000, mcg/µg/ug ×0.001) — deliberate deviation from spec §11's display example `1000 mg → 1 g`: keys must be unit-stable, so 1 g and 1000 mg both key as `1000|mg`; `canonical_name` display may render ≥1000 mg as g, and `raw_strength` is always kept (listed in §21); volume ml; `IU`/`I.U.` → iu; `units`/`U` → unit (kept distinct from iu); `%`, `% w/w|w/v|v/v` → unit percent + basis; `million/billion spores|CFU` → million_cfu (billion ×1000); `Lf`, `AU` kept; ranges `13-15mg` → value 13, max 15; ratios `1:200000` → unit ratio, value null, raw kept, warning. Concentrations (`250 MG/ 5 ML`, `100 mg per ml`, `per 5ml`) keep the stated denominator and add `concentration_value` per 1 denominator unit (250 mg/5 ml → 50 mg/ml) — the concentration context is never dropped (§11). |
| `normalize_unit(s)` [units] | alias → controlled unit | `unit_aliases.csv`: mg, g, mcg, ml, l, iu, unit, percent, tablet, capsule, dose, vial, ampoule, pack, sachet, strip, suppository, pessary, lozenge, patch, device, piece, pair, kit, cu_m … |
| `normalize_dosage_form(s)` [dosage_form] | `{dosage_form, dosage_form_detail, route}` | `dosage_forms.csv` ordered pattern list (longest first). Vocabulary: spec §12 list (tablet, capsule, injection, oral_liquid, syrup, suspension, cream, ointment, gel, lotion, drops, eye_drops, ear_drops, nasal_spray, inhaler, powder_for_injection, suppository, patch, device, consumable, other) **plus data-driven additions**: infusion, solution, powder, granules, sachet, lozenge (ceiling `pastilles` map here), oral_strip, chewing_gum (ceiling `gum`), pessary, kit, vaccine, spray, shampoo, mouthwash, paste, nebuliser_solution, medical_gas. This 38-value list is the single final vocabulary: `vocab/dosage_forms.csv` holds it, migration 021's `dosage_form` CHECKs list exactly these values, and `test_schema_sql.py` asserts the two sets are equal. `dosage_form_detail` keeps modifiers (film coated, dispersible, chewable, effervescent, bilayered, orally disintegrating). Route only when the form implies it unambiguously (eye_drops→ophthalmic, suppository→rectal, inhaler→inhalation). Unknown → `other` + warning. **PSD compact fallback** (`source='pharma_sahi_daam'` only, applied only when the normal worded patterns find no form). Let `L` be the leading alphabetic run of the de-spaced, uppercased, NFKC `ocr_clean` Dosage Form & Strength cell, i.e. everything before the first digit, `%`, `(` or `/`. `compact(p)` = uppercase alphanumerics of a pattern. `L` is segmented greedily from position 0. At each position, take the longest `compact(p)` that is a prefix of the rest, choosing from `release_types.csv` patterns, `dosage_form_detail` words and `dosage_forms.csv` patterns. Ties go to the order in the CSV. The parse is accepted only if `L` is consumed completely **and** exactly one dosage-form pattern was consumed. The result is that pattern's form, plus the release type and detail of the other consumed patterns, plus the non-blocking flag `dosage_form_from_compact`. Otherwise the result is `other` + `spacing_unresolved` (no partial guess). `normalize_release_type` takes the release from the same segmentation. The strength remainder (after `ocr_clean` letter↔digit spacing, e.g. `250 MG/5 ML`) goes to `normalize_strength`, which tokenizes on `/` and whitespace. Required tests: `POWDERFORINJECTION1000000` → powder_for_injection (strength value without unit, flagged as today); `ORALLIQUID250MG/5ML` → oral_liquid, 250 mg per 5 ml, concentration 50 mg/ml; `MODIFIEDRELEASETABLET500MG` → tablet + release modified_release; `TABLET300MG` → tablet without the flag (worded path after spacing); `ACETAZOLAMIDESYSTEMIC` (no form) → `other` + `spacing_unresolved`. |
| `normalize_release_type(s)` [release] | one of `not_specified, immediate_release, sustained_release, extended_release, prolonged_release, controlled_release, modified_release, delayed_release, enteric_coated, gastro_resistant, mixed_release` | SR/ER/CR/MR/XR/PR/DR/EC abbreviations map 1:1 to their own value; SR and ER are **not** merged (§27). Component-level release kept; medicine-level = the single value if all components agree or are not_specified, else `mixed_release` (e.g. Paracetamol IR 300 mg + SR 700 mg bilayer, retail p.301). |
| `normalize_pack_size(s, dosage_form)` [pack] | `{pack_quantity, pack_unit, pack_container, pack_description, flags}` | `10's`/`10's Tablets` → 10 + countable unit from dosage form (tablet/capsule/suppository/strip/sachet/lozenge/pessary; otherwise `unit` + flag); `30's Bottle` → 30 tablet, container bottle; `500 ml`/`100ml` → 500 ml; `30g`/`20 gm` → g; `200 MDI`/`120 MD` → 200 dose; `Vial`/`1 Vial`/`Vial & Wfi` → 1 vial (implicit 1 flagged `implicit_quantity_1`; `with_diluent` flag); `Pair` → 1 pair; dimensions (`5 cm X 3 m`) → 1 piece + description; anything else → quantity null, description kept, warning `pack_unparsed` (never guessed, §14). |
| `normalize_company_name(s)` [company] | `{company_raw, company_name (display), company_key}` | Re-join wraps; strip leading `M/s`, `M/s.`; strip trailing `/`; `&`→`and`; `ltd`/`ltd.`→limited, `pvt`/`pvt.`/`p.`→private, `co.`→company, `(i)`/`(india)` spelling unified; punctuation removed for `company_key`. **Legal form is kept in the key** (`Windlas Biotech Limited` ≠ `Windlas Biotech Private Limited`); `company_variants.csv` lists keys that differ only by legal form for future curation (§25 "do not aggressively merge"). |
| `parse_price(s, source)` [price] | `{price, price_status, raw_price_text, embedded_unit_text}` | Removes `\x00`, `¹`/`₹`/OCR `&` currency glyphs, OCR space-in-number; `2.14 WITHDRAWAL` → 2.14 + `price_status='withdrawn'`; `76.19/200 ml pack` → 76.19 + embedded unit; JA `0` → price null + `zero_mrp` flag; non-numeric → null + review. Decimal, never float. |
| `parse_price_unit(s, source, completion_ctx)` [price] | `{price_basis, price_unit, price_unit_quantity, pack_content_quantity, pack_content_unit, completed, completion_source}` | Basis vocabulary `per_unit` (price covers `price_unit_quantity` of `price_unit`), `per_pack` (price covers one pack; contents optional), `unspecified`. `1 Tablet`→per_unit/tablet/1; `10 Tablet`/`28's Tablet`→per_unit/tablet/10|28; `Tablet`→per_unit/tablet/1 + flag `implicit_quantity_1`; `1 ML`/`Per ml`→per_unit/ml/1; `Per Metered Dose`→per_unit/dose/1; `Each Vial`→per_unit/vial/1; `Each Pack (3 ml)`→per_pack, content 3 ml; `Combi Pack`→per_pack; `Injection`/`Suspension`/`Cream`/`Gel` (no quantity) → `unspecified`, unit null, warning `price_unit_unspecified` (not guessed). Ceiling truncation completion: §4.4. |
| `parse_so_number(s)` [so] | list of normalized SO numbers `NNNN(E)` + flags | Accepts `1547(E)`, `5493 (E)`, `999E)` (flag `so_paren_repaired`), `S.O.` prefix; splits `&`, `and`, whitespace lists; strips garbage after `\n` (`1547(E)\nGÿý` → 1547(E), flag). |
| `parse_so_date(s)` [dates] | list of ISO dates + flags | Day-first always (Indian convention): `dd-Mon-yy` (yy → 20yy), `dd-Mon-yyyy`, `dd/mm/yyyy`, `dd-mm-yyyy`, `yyyy-mm-dd`, OCR `26- Mar- 2024`; multi-date split on `&`/`and`/whitespace. Invalid calendar dates, 3-digit years (`23/01/208`), dates before 2000-01-01 or after the upper bound → null + review `unparseable_date` (never repaired by guess). Upper bound = the source's `document_date` when non-null (ceiling: footer print date; retail and PSD: PDF `creationDate`, §5.1), else the run date. |
| `pair_orders(so_list, date_list)` [so] | `order_refs` list of `{so_number, so_date}` | Pairs by position when counts are equal; otherwise review `so_date_count_mismatch`. Primary (`source_order_number`, `source_date`) = the pair with the latest date; all pairs kept in `order_refs`. |
| `classify_product_category(name, group, parse)` [category] | `{product_category, product_subcategory, rule_id}` | Ordered rules (§4.5). |
| `build_canonical_key(components, form, release)` / `build_strict_key` [canonical] | key strings | §4.6. |

### 4.2 Medicine names / formulation (§8, §26)
Canonical medicine identity is the structured tuple (active ingredient set with strengths, dosage form, release type), never a string comparison. `canonical_name` is rendered from the structure, e.g. `Paracetamol 650 mg Tablet`, `Amoxicillin 500 mg + Clavulanic Acid 125 mg Tablet`, `Metformin 500 mg Tablet (Sustained release)`. Retail `Medicines` column text is used for brand/dosage form only; ingredients come from the `Formulations` (composition) column, which is more reliable (the Medicines column has typos such as `Metfomon`, `Glimeperide`).

`extract_brand_name(medicines_text, components) -> (brand | None, basis | None)` [names], retail only (JA products are generics: brand None):
1. `parenthetical`: the text inside the **last** `( … )` of the rejoined Medicines cell, if after stripping dosage-form/release words it is non-empty and contains no ingredient token (normalized ingredient or alias of any parsed component, or any lexicon ingredient). `Cefixime Trihydrate+ Ofloxacin (Cefolac OZ Tablet)` → `Cefolac OZ`.
2. `name_not_generic`: the leading token run of the Medicines cell before the first dosage-form word or digit, if none of its tokens is an ingredient/alias token and the run has ≥ 3 letters. `Leemol – 650 tablet` → `Leemol`.
3. otherwise `(None, None)` (e.g. `Paracetamol 650mg tablet`).
Tests cover the three examples plus a cell whose parenthetical is a strength (`(500 mg)` → not a brand).

Retail dosage-form evidence precedence (form is part of `canonical_key`): (1) Formulations lead-in `Each <form words> contains` (`Each film coated tablet contains` → tablet, detail film coated); (2) dosage-form words in the Medicines cell; (3) the Units column, only when it names a countable form (`1 Tablet`, `1 Capsule`, vial, sachet, suppository, pessary, lozenge); volume/mass units such as `1 ml` are not used as form evidence. First source yielding a form wins; if a lower-precedence source yields a different form, review `dosage_form_conflict` (non-blocking). If none yields a form → `other` + review `dosage_form_missing` (non-blocking; the record loads but cannot match a formed key). Ceiling/PSD form comes from the Dosage & Strength lead word; JA from the Generic Name form words.

### 4.3 Salt handling
`normalized_ingredient_name` keeps the stated salt (after alias normalization), `base_ingredient_name` strips a trailing salt/hydrate descriptor from `salt_descriptors.csv` (hydrochloride, dihydrochloride, hydrobromide, sodium, potassium, calcium, maleate, besylate/besilate, mesylate, succinate, tartrate, fumarate, citrate, phosphate, sulphate/sulfate, acetate, valerate, dipropionate, propionate, trihydrate, monohydrate, dihydrate, sesquihydrate, anhydrous) only when the remainder is ≥4 characters, appears in the base lexicon (ceiling/JA names), and the full name is not in `protected_names.csv` (sodium chloride, potassium chloride, calcium carbonate, ferrous sulphate, zinc sulphate, magnesium hydroxide, … any name whose remainder is an element/ion). Rationale: ceiling uses base names (`METFORMIN TABLET 500 MG`) while JA/retail state salts (`Metformin Hydrochloride 500mg`); matching needs the base, auditing needs the salt. Stated strengths are not converted between salt and base mass; where the source gives `eq. to`, the declared equivalent is used (§10).

### 4.4 Ceiling price-unit completion (measured truncation)
For a clipped ceiling price cell: (1) **prefix-vocabulary completion** — the truncated last token (`Ta`, `M`, `G`, `Ea`, `Eac`, `E`, `Do`, `Pe`, `Co`) is completed only if every word in `price_unit_words.csv` (built from the complete unit strings observed in the same source, e.g. Tablet, Capsule, ML, GM, Gram, Dose, Each, Vial, Pack, Per, Combi, Suppository) that starts with the prefix normalizes to the same unit (`Ta`→tablet; `G`→{GM, Gram}→g; `Ea`/`Eac`/`E` + following line `Vial)`/`Pack)` → each vial/pack); (2) **PSD corroboration** — when a PSD record matches exactly on formulation, strength, SO, date and price (§9) and its full unit starts with the truncated prefix, the PSD unit is adopted. Method (2) uses only P1/P2 pairs from the overlap stage (§11), so completion runs in `resolve`, after `overlap`. Both methods run; `completion_source` ∈ `prefix_vocab`, `pharma_sahi_daam`, `prefix_vocab+pharma_sahi_daam`; if they disagree, or neither applies (`1 M` is ambiguous between ML/MG/MDI unless PSD resolves it; bare `1`, empty, `0.`), the unit stays null, basis `unspecified`, and the record is queued `price_unit_truncated_unresolved`. `raw_price_unit_text` keeps the truncated text. Completed rows are counted in the report.

### 4.5 Medicine vs non-medicine (§13)
`classify_product_category` rules, first match wins, every decision stores `rule_id`:
1. `category_rules.csv` keyword rules on the normalized name (word-boundary regex): diagnostic kits (`test kit`, `self-testing kit`, `pregnancy test`) → medical_device/diagnostic; instruments & aids (stopcock, catheter, cannula, needle, syringe, infusion set, belt, brace, support, knee cap, walking cane/stick, insulin pen without strength) → medical_device; dressings & disposables (cotton, gauze, bandage, tape, suture, gloves, mask, surgical cap, diaper, sanitary napkin, ear buds, urine bag, drainage sheet) → surgical_consumable; foods/cosmetics (protein powder, energy drink, malt based food, immunity bar, face wash, moisturising cream, hand sanitizer, mosquito repellent) → other/{nutraceutical, cosmetic, hygiene}.
2. Group defaults: `Surgical & Medical Consumables` → surgical_consumable; `Nutraceuticals` → other/nutraceutical; `Ayurvedic` → other/ayurvedic.
3. Parsed ≥1 active ingredient with strength, or a recognized pharmaceutical dosage form together with a recognized ingredient → medicine.
4. Otherwise unknown (review `category_unknown`).
Rule 1/2 run before any dosage-form keyword logic, so "Abdominal Belt Velcro, Cream color" and "3-way stopcock" can never become medicines (tested). Ceiling devices (`Bare Metal Stents`, `DEVICE --`, `CONDOM`, IUD, liquid medical oxygen) use the same rules (device/medical_gas). Non-medicines are kept as `medicines` rows with their category (no ingredients) so every product has a parent entity; nothing is deleted. Their `dosage_form` (column is `not null`) is fixed by category: `medical_device` → `device`, `surgical_consumable` → `consumable`, `other`/`unknown` → the `normalize_dosage_form` result if it recognizes a form, else `other`. `canonical_key` stays `<category>|<normalized name>`, so the form never merges non-medicines.

### 4.6 Canonical key & search fields (§33)
- `canonical_key` = active components sorted by (`base_ingredient_name`, value) joined by ` + `, each `name|value|unit` where value is a Decimal rendered without exponent or trailing zeros in the canonical unit (mg, ml, iu, percent…), concentrations rendered `value|mg/ml` (per-1 denominator), percent with basis `0.05|%w/w`, ranges `13-15|mg`; then `|dosage_form`; then `|release_type` only when not `not_specified`. Examples: `paracetamol|650|mg|tablet`; `amoxicillin|500|mg + clavulanic acid|125|mg|tablet`; `metformin|500|mg|tablet|sustained_release`; `paracetamol|50|mg/ml|oral_liquid`. Non-medicines: `<category>|<normalized name>`.
- `strict_key` = same grammar using `normalized_ingredient_name` (salt kept) and stated (not per-1) denominators — for exact-label comparisons. It is a **per-record** value stored on `medicine_products` and `medicine_prices` (§5.5–§5.6); `medicines.representative_strict_key` is only the representative record's value.
- Search fields on `medicines`: `search_name` (lowercase ASCII-folded canonical_name), `search_ingredients` (sorted base names joined ` + `), `search_formulation` (`amoxicillin 500 mg + clavulanic acid 125 mg`), `search_strength` (`500 mg + 125 mg`), `search_dosage_form` (`tablet` or `tablet sustained_release`). Products add `search_brand`.
- Single Paracetamol 650 mg and Paracetamol 650 mg + Caffeine 50 mg have different keys by construction; Amoxicillin 500 mg ≠ Amoxicillin 500 mg + Clavulanic Acid 125 mg (§28). No equivalence across keys is stored anywhere (§29).

## 5. Database schema (§17, §32) — grounded in §17, deviations justified

Same model in processed CSVs (column names identical) and in migration 021. IDs are UUIDs computed deterministically by the pipeline with `uuid5(NAMESPACE, key)` (NAMESPACE = fixed UUID in `config.py`): data source `data_source|{source_code}|{file_sha256}`, source record `source_record|{file_sha256}|{page or 0}|{row}`, medicine `medicine|{canonical_key}`, ingredient `ingredient|{canonical_key}|{component_order}`, product `product|{source_record_id}`, price `price|{source_record_id}|{price_type}`, link `link|{source_record_id}|{linked_source_record_id}|{link_type}`. Every table with a `uuid` id is in this list; nothing calls `uuid4`/random, and `test_ids.py` asserts it by grepping `pipeline/` for `uuid4`/`gen_random_uuid` (allowed only in migration DDL defaults). DB columns still default to `gen_random_uuid()`. Vocabulary columns are `text` + `CHECK` rather than enums — deliberately unlike migration 001's `create type … as enum` — because these vocabularies will grow with new source versions and Postgres enum values cannot be removed or reordered. Every CHECK on a nullable column is written `col is null or col in (…)`; `NULL` never appears inside an `IN` list (it would make the CHECK always pass), and `test_schema_sql.py` rejects that pattern.

NUL-safe raw text (applies to every `raw_*` column, `raw_record`, `raw_text`): Postgres `text` rejects U+0000 and `jsonb` rejects `\u0000`, yet every ceiling price cell and 22 retail rows contain `\x00`-interleaved UTF-16. `io_utils.db_safe_text(s) -> (text, had_nul)` replaces each U+0000 with U+2400 (`␀`, SYMBOL FOR NULL) after asserting the input contains no U+2400 (so `restore = s.replace('\u2400', '\x00')` is exact); `db_safe_json(obj)` applies it to every string value. It is applied by `build` to every processed CSV column that mirrors a DB column and therefore to the import SQL. Intermediate CSVs keep NUL verbatim (Python 3.12 `csv` round-trips it). `record_hash` is computed over the verbatim intermediate values, before substitution. `source_records.raw_record_encoding` records which form is stored.

### 5.1 `data_sources` — one row per source file version
`id uuid pk`, `source_code text not null check in ('jan_aushadhi','nppa_ceiling','nppa_retail','pharma_sahi_daam')`, `source_name text not null` (e.g. "NPPA Retail Price Information"), `publisher text` (PMBJP / NPPA), `source_type text check in ('structured_csv','text_pdf','image_pdf')`, `source_file text not null`, `file_sha256 text not null check (file_sha256 ~ '^[0-9a-f]{64}$')`, `file_size_bytes bigint not null`, `page_count int`, `record_count int`, `document_date date` + `document_date_basis text check (document_date_basis is null or document_date_basis in ('pdf_print_date_footer','pdf_creation_date'))` (ceiling: footer `Print Date`; retail and PSD: PDF metadata `creationDate` if present, else both null; JA: null — a null date makes the SO-date upper bound the run date), `dataset_version text not null`, `pipeline_version text not null`, `source_role text[] not null default '{primary}' check (cardinality(source_role) >= 1 and source_role <@ array['primary','secondary_validation','historical','provenance_only']::text[])` (JA/ceiling/retail `{primary}`; PSD set by the §11 outcome → role mapping `psd_role`, never empty), `default_tax_status text`, `description text`, `is_current boolean not null default true`, `ingested_at timestamptz not null`, `extractor_version text not null`. Unique `(source_code, file_sha256)`.
Deviation (added hash/size/version/role/is_current/document_date_basis): required by §39–§40 and by the PSD role decision; per-file-version rows let a 2027 file coexist with this one.

### 5.2 `source_records` — every extracted row, raw (private)
`id uuid pk`, `source_id uuid not null fk data_sources`, `source_page int check (>=1)`, `source_row int not null check (>=1)`, `source_serial text`, `raw_record jsonb not null check (jsonb_typeof = 'object')`, `raw_text text`, `raw_record_encoding text not null default 'verbatim' check (raw_record_encoding in ('verbatim','nul_as_u2400'))`, `record_hash text not null` (SHA-256 of canonical JSON of raw_record minus serial — Level-1 duplicate detection), `parsed_record jsonb` (this record's normalization output), `extraction_method text check in ('csv','pdf_table','ocr')`, `ocr_confidence numeric(4,3) check between 0 and 1`, `extraction_status text check in ('extracted','partial','failed')`, `normalization_status text check in ('normalized','normalized_with_warnings','needs_review','failed','not_applicable')`, `validation_status text check in ('valid','warning','invalid')`, `review_reasons text[] not null default '{}'`, `duplicate_status text check in ('unique','exact_duplicate','probable_duplicate','cross_source_duplicate')`, `duplicate_of uuid fk source_records`, `confidence numeric(4,3)` (overall record confidence: 1.0 for CSV/text PDF without warnings, lowered by rule, OCR = min cell conf), `extracted_at timestamptz not null`. Unique `nulls not distinct (source_id, source_page, source_row)`.
Deviation: added raw_text, record_hash, parsed_record, review_reasons, duplicate fields, extraction_method, ocr_confidence, source_serial — needed for §7 (raw + normalized per record), §19–§20 (duplicate levels) and §23 (OCR QC).

### 5.3 `medicines` — canonical formulation (also non-medicine items, by category)
`id uuid pk`, `canonical_key text not null unique`, `representative_strict_key text not null` (comment: strict key of the representative record only; per-record strict keys live on products/prices), `canonical_name text not null`, `normalized_name text not null`, `dosage_form text not null check (vocab §4.1)`, `dosage_form_detail text`, `release_type text not null default 'not_specified' check (vocab)`, `route text`, `product_category text not null check in ('medicine','medical_device','surgical_consumable','other','unknown')`, `product_subcategory text`, `ingredient_count smallint not null default 0` (number of **active** components, `is_active=true`; excipients are not counted), `is_combination boolean generated always as (ingredient_count > 1) stored`, `search_name`, `search_ingredients`, `search_formulation`, `search_strength`, `search_dosage_form text`, `needs_review boolean not null default false` (= own parse reasons non-empty **or** `bool_or(needs_review)` over its products and prices, computed in `build`), `review_reasons text[] not null default '{}'`, `last_dataset_version text not null`, `is_active_in_dataset boolean not null default true`, `created_at`, `updated_at timestamptz` (trigger `public.set_updated_at()`).
Deviation: canonical/strict keys, release_type, route, detail, subcategory, ingredient_count and search fields added (§26, §27, §33). Release type is part of identity so Metformin 500 mg and Metformin SR 500 mg are different medicines.

### 5.4 `medicine_ingredients`
`id uuid pk`, `medicine_id uuid not null fk medicines`, `component_order smallint not null`, `ingredient_name text not null` (display), `normalized_ingredient_name text not null` (alias-normalized, salt kept), `base_ingredient_name text not null`, `salt_form text`, `is_active boolean not null default true`, `strength_value numeric(18,6)`, `strength_value_max numeric(18,6)`, `strength_unit text`, `strength_basis text check in ('per_unit_dose','per_volume','per_mass','percent_w_w','percent_w_v','percent_v_v','percent','per_dose','unspecified')`, `denominator_value numeric(18,6)`, `denominator_unit text`, `concentration_value numeric(18,6)`, `concentration_unit text`, `release_type text`, `equivalent_of text` (raw "X eq. to" text), `raw_strength text`, `raw_ingredient_text text not null`. Unique `(medicine_id, component_order)`; checks `strength_value >= 0`, `strength_value_max >= strength_value`.
The raw text is that of the deterministic representative record (first by source precedence ceiling → retail → JA → PSD, then page/row); every record's own components remain in `source_records.parsed_record`.
Deviation: base/salt split, is_active (excipients), denominators/concentration, range max, component release, equivalence text (§9–§11, §27).

### 5.5 `medicine_products` — source-specific listings (Jan Aushadhi items, NPPA retail formulations)
`id uuid pk`, `medicine_id uuid not null fk`, `source_id uuid not null fk`, `source_record_id uuid not null unique fk`, `drug_code text` (JA), `brand_name text`, `brand_name_basis text check (brand_name_basis is null or brand_name_basis in ('parenthetical','name_not_generic'))` (rules in §4.2), `raw_product_name text not null` (JA Generic Name / retail Medicines cell; column comment "retail: Medicines column (= spec raw_medicine_name)"), `product_name text not null`, `product_identity_key text not null` (stable product identity across SOs, §5.5a), `strict_key text not null` (this record's own strict key), `raw_composition text` (JA Generic Name / retail Formulations cell, verbatim; column comment "retail: Formulations column (= spec raw_formulation and raw_composition; the source has a single column for both)"), `raw_mrp text` (JA MRP cell verbatim, incl. the 344 `0` values), `raw_manufacturer`, `manufacturer` (display), `manufacturer_key`, `raw_marketing_company`, `marketing_company`, `marketing_company_key text`, `pack_quantity numeric(12,3) check (> 0)`, `pack_unit text`, `pack_container text`, `raw_pack_description text`, `raw_group_name text`, `group_name text` (case-unified), `product_category`, `product_subcategory`, `search_brand text`, `source_page int`, `source_row int`, `source_serial text not null`, `needs_review boolean not null default false`, `review_reasons text[] not null default '{}'`, `dataset_version text not null` (version that first produced the row), `last_dataset_version text not null` (version that last produced it).
Ceiling and PSD rows are formulation-level price references, not products, so they create no product rows. Level-1 exact duplicates (§8) create neither a product nor a price row.

#### 5.5a Product identity
A `medicine_products` row is a **listing**: one per source record (`product|{source_record_id}`). The **product** is the set of listings with equal `product_identity_key`, which is computed in `resolve` by `build_product_identity_key` [canonical]. Components are joined with `|`, and an absent component is the empty string:
- retail: `canonical_key | manufacturer_key | marketing_company_key | brand_key | unit_part | price_unit_quantity`. `brand_key` = `normalize_name(brand_name)`, or empty if there is none. `unit_part` = the normalized `price_unit`, or `raw:` + `normalize_name(raw Units cell)` when the unit is unresolved. Two listings with different unresolved unit texts therefore never merge.
- JA: `canonical_key | normalize_name(product_name) | pack_quantity | pack_unit`. When the pack is unparsed (`pack_quantity` null), the last two parts become `raw:` + `normalize_name(raw_pack_description)`.
- Price fields (price, SO, date) are never part of the key. This is §9's history group key minus the price fields.
`unique products` (§23/§46) = `count(distinct product_identity_key)` per source and combined. `product listings` = row count, reported separately. B-tree index `medicine_products (product_identity_key)`. The key is in the view (§5.8). Retail/JA price history grouping (§9) reuses this key, so there is one definition.
Deviation: companies stay as normalized text columns + keys instead of a `companies` table (704 raw variants with legal-form ambiguity; a table forces merge decisions §25 forbids making automatically — backlogged). Provenance columns copied in (see 5.6).

### 5.6 `medicine_prices`
`id uuid pk`, `medicine_id uuid not null fk`, `product_id uuid fk medicine_products` (null for ceiling/PSD references), `source_id uuid not null fk`, `source_record_id uuid not null fk`, `price numeric(12,4) not null check (>= 0)`, `currency text not null default 'INR' check = 'INR'`, `price_type text not null check in ('jan_aushadhi_mrp','nppa_ceiling_price','nppa_retail_price')`, `price_basis text not null check in ('per_unit','per_pack','unspecified')`, `price_unit text`, `price_unit_quantity numeric(12,3)`, `pack_content_quantity numeric(12,3)`, `pack_content_unit text`, `normalized_unit_price numeric(18,6)`, `normalized_unit text`, `tax_status text not null check in ('excluding_taxes','excluding_local_taxes_gst','not_stated')`, `raw_price_text text not null`, `raw_price_unit_text text`, `price_unit_completed boolean not null default false`, `price_unit_completion_source text`, `price_status text not null default 'listed' check in ('listed','withdrawn')`, `history_status text not null check in ('latest','historical','conflicting','probable_duplicate','single')`, `nlem_version text`, `source_order_number text`, `source_date date`, `order_refs jsonb not null default '[]'`, `raw_so_number text`, `raw_so_date text`, `strict_key text not null`, `history_group_key text` (§9 group key; null = ungroupable), `raw_formulation text` (ceiling/PSD Formulation cell only; **null for retail and JA**, whose raw text is reached through `product_id` → `raw_product_name`/`raw_composition`; CHECK `(price_type = 'nppa_ceiling_price') or raw_formulation is null`), `raw_dosage_strength text` (ceiling/PSD Dosage & Strength cell; same CHECK), `corroborated_by_psd boolean not null default false`, `needs_review boolean not null default false`, `review_reasons text[] not null default '{}'`, `source_page int`, `source_row int`, `source_serial text not null`, `dataset_version text not null`, `last_dataset_version text not null`. Unique `(source_record_id, price_type)`.
Human citation format (used by reports, tests and Phase 2): `"{source_name}, page {source_page}, S.No {source_serial} (table row {source_row}), SO {source_order_number} dated {source_date}"`, e.g. `NPPA Retail Price Information, page 2, S.No 13 (table row 5), SO 3389(E) dated 2013-11-05`. `source_row` is the 1-based data row within the page's table; `source_serial` is the printed serial.
Deviations, all justified: (a) `medicine_id NOT NULL` and `product_id` nullable — §17 hangs prices off products only, but ceiling prices belong to a formulation, not to a product; forcing fake products would corrupt §18's structure. (b) Provenance (`source_record_id`, page, row, SO, date, dataset_version) denormalized onto prices/products so an authenticated reader can answer "NPPA Retail Price Information, page X, row Y, SO Z" (§16) while raw `source_records` stays private (§38). (c) Unit quantity, pack contents and a derived `normalized_unit_price` (§6). (d) `price_status` for the measured `WITHDRAWAL` rows, `history_status` for §19, `order_refs` for multi-SO rows, `nlem_version` for ceiling.

### 5.7 New supporting tables
- `ingredient_aliases` (`alias text pk`, `normalized_ingredient_name text not null`, `alias_type text check in ('spelling_variant','inn_variant','abbreviation','salt_form')`, `rationale text not null`, `source_example text`) — the curated `vocab/ingredient_aliases.csv` exported so Phase 2 can normalize user queries the same way. Readable by authenticated.
- `source_record_links` (`id uuid pk` = uuid5 `link|…` key, §5; `source_record_id uuid not null fk`, `linked_source_record_id uuid not null fk`, `link_type text not null check in ('exact_overlap','near_overlap','conflicting_price','conflicting_so','exact_duplicate','probable_duplicate','historical_version')`, `differing_fields text[]`, `details jsonb`; unique `(source_record_id, linked_source_record_id, link_type)`, matching the id key) — persists overlap and duplicate evidence (§20, §21). Private. Direction is fixed so ids are stable: for overlap links `source_record_id` = PSD record, linked = ceiling record; for duplicate/history links `source_record_id` = the later record (higher page/row), linked = the earlier one.

### 5.7a Spec raw-field → column mapping
| Spec field (section) | Source | Stored in |
|---|---|---|
| `source` (§2) | JA | `medicine_products.source_id` → `data_sources.source_code` |
| `drug_code` (§2) | JA `Drug Code` | `medicine_products.drug_code` |
| `source_serial_number` (§2) | JA `Sr No` | `source_serial` on `source_records`, `medicine_products`, `medicine_prices` |
| `raw_product_name` (§2) | JA `Generic Name` | `medicine_products.raw_product_name` (also `raw_composition`, the composition lives in the name) |
| `raw_unit_size` (§2) | JA `Unit Size` | `medicine_products.raw_pack_description` |
| `raw_mrp` (§2) | JA `MRP` | `medicine_products.raw_mrp`; `medicine_prices.raw_price_text` when a price row exists |
| `raw_group_name` (§2) | JA `Group Name` | `medicine_products.raw_group_name` |
| `raw_medicine_name` (§4) | retail `Medicines` | `medicine_products.raw_product_name` |
| `raw_formulation`, `raw_composition` (§4) | retail `Formulations` (one column holds both) | `medicine_products.raw_composition` |
| `units` (§4) | retail `Units` | `medicine_prices.raw_price_unit_text` |
| `manufacturer`, `marketing_company` (§4) | retail | `medicine_products.raw_manufacturer`/`manufacturer`, `raw_marketing_company`/`marketing_company` |
| `retail_price`, `price_basis`, `SO_number`, `SO_date` (§4) | retail | `medicine_prices.raw_price_text`/`price`, `price_basis`, `raw_so_number`/`source_order_number`, `raw_so_date`/`source_date` |
| Formulation, Dosage & Strength (§3, §5) | ceiling / PSD | `medicine_prices.raw_formulation`, `raw_dosage_strength` |
| every cell, verbatim (§7) | all | `source_records.raw_record` (private) |
`medicine_prices.raw_formulation` is never populated for retail or JA. The DB CHECK in §5.6 and a validation check (§13) both enforce this.

### 5.8 `medicine_master_view` (§32)
Three `UNION ALL` branches, so every price, every priceless product and every bare medicine appears exactly once, and ceiling prices (`product_id` null) are neither dropped nor multiplied across products:

```sql
create or replace view public.medicine_master_view with (security_invoker = true) as
with ing as (
  select medicine_id,
         jsonb_agg(jsonb_build_object('name', ingredient_name, 'base', base_ingredient_name,
                   'strength_value', strength_value, 'strength_unit', strength_unit,
                   'concentration_value', concentration_value, 'concentration_unit', concentration_unit,
                   'release_type', release_type) order by component_order)
           filter (where is_active) as ingredients
  from public.medicine_ingredients group by medicine_id)
-- 1) one row per price (ceiling/PSD prices have no product)
select p.id as price_id, pr.id as product_id, m.id as medicine_id, <M cols>, ing.ingredients, <PR cols>, <P cols>, <DS cols>
from public.medicine_prices p
join public.medicines m        on m.id = p.medicine_id
left join public.medicine_products pr on pr.id = p.product_id
join public.data_sources ds    on ds.id = p.source_id
left join ing                  on ing.medicine_id = m.id
union all
-- 2) products with no price row (e.g. 344 JA zero-MRP items)
select null::uuid, pr.id, m.id, <M cols>, ing.ingredients, <PR cols>, <P cols as typed nulls>, <DS cols>
from public.medicine_products pr
join public.medicines m     on m.id = pr.medicine_id
join public.data_sources ds on ds.id = pr.source_id
left join ing               on ing.medicine_id = m.id
where not exists (select 1 from public.medicine_prices p where p.product_id = pr.id)
union all
-- 3) medicines with neither products nor prices
select null::uuid, null::uuid, m.id, <M cols>, ing.ingredients, <PR nulls>, <P nulls>, <DS nulls>
from public.medicines m left join ing on ing.medicine_id = m.id
where not exists (select 1 from public.medicine_products pr where pr.medicine_id = m.id)
  and not exists (select 1 from public.medicine_prices p where p.medicine_id = m.id);
```
Explicit column lists (written out in full in the migration, no `*`):
- M: canonical_key, canonical_name, representative_strict_key, dosage_form, dosage_form_detail, release_type, product_category, product_subcategory, ingredient_count, is_combination, search_name, search_ingredients, search_formulation, search_strength, search_dosage_form, `m.needs_review as medicine_needs_review`, `m.is_active_in_dataset`.
- PR: brand_name, raw_product_name, product_name, product_identity_key, `pr.strict_key as product_strict_key`, raw_composition, raw_mrp, manufacturer, marketing_company, pack_quantity, pack_unit, raw_pack_description, `pr.needs_review as product_needs_review`, `pr.review_reasons as product_review_reasons`.
- P: price, currency, price_type, price_basis, price_unit, price_unit_quantity, normalized_unit_price, normalized_unit, tax_status, price_status, history_status, history_group_key, nlem_version, source_order_number, source_date, `p.strict_key as price_strict_key`, raw_formulation (ceiling/PSD only, §5.7a), raw_dosage_strength, raw_price_text, corroborated_by_psd, `p.needs_review as price_needs_review`, `p.review_reasons as price_review_reasons`.
- DS + provenance: source_code, source_name, `ds.source_role`, `ds.is_current`, source_file, `coalesce(p.source_page, pr.source_page) as source_page`, `coalesce(p.source_row, pr.source_row) as source_row`, `coalesce(p.source_serial, pr.source_serial) as source_serial`, `coalesce(p.last_dataset_version, pr.last_dataset_version, m.last_dataset_version) as dataset_version`.
`raw_price_text` is NUL-safe (§5 preamble). The view never references `source_records` or `source_record_links`.

`processed/medicine_master_view.csv` is built by Python with the same three branches and the same column order. `test_schema_sql.py` asserts the column list matches the SQL view; `test_e2e_master.py` asserts parity at row level: equal row count, and the multiset of `(price_id, product_id, medicine_id)` equals the one derived independently from `medicine_prices.csv` / `medicine_products.csv` / `medicines.csv` by the branch rules. When the optional local Postgres test (§15) runs, the same multiset is compared against `select price_id, product_id, medicine_id from public.medicine_master_view`.

## 6. Price model (§15)
Three price types are never mixed: `jan_aushadhi_mrp` (per_pack, tax_status `not_stated` — the CSV does not state taxes), `nppa_ceiling_price` (tax_status `excluding_taxes`, from the column header), `nppa_retail_price` (tax_status `excluding_local_taxes_gst`, from the column header). `normalized_unit_price` is derived only when mathematically and semantically valid: per_unit with known quantity → `price / price_unit_quantity` in `price_unit`; per_pack with a countable pack (`pack_quantity` in tablet/capsule/… or ml/g/dose) → `price / pack_quantity` per pack unit; otherwise null. It is a per-row convenience for Phase 2 and never compares across rows, types or tax bases; Phase 2 must still require equal `canonical_key`, `normalized_unit` and compatible `price_type` before comparing. JA zero MRP (344 rows) creates no price row (a 0.00 MRP is not a price); the product exists, the record carries `zero_mrp`, and the count is reported. Retail prices are labelled "notified retail price as of SO date" in reports and never called current (§4, §49). Withdrawn rows keep their price with `price_status='withdrawn'`.

## 7. Combination-medicine model (§9, §10, §28)
A combination is one `medicines` row with N `medicine_ingredients` rows (`component_order` in source order, `is_active`), its `canonical_key` encodes every component with its own strength (sorted), `ingredient_count = N`, `is_combination` generated. Equivalence wording is kept (`equivalent_of`) and the declared equivalent amount is used for the component (`Amoxycillin Trihydrate eq. to Amoxycillin 875mg` → amoxicillin 875 mg; `Metoprolol succinate 47.5 mg eq. to Metoprolol Tartrate 50 mg` → component metoprolol tartrate 50 mg with salt_form tartrate, base metoprolol). Ceiling letter notation `(A)+(B)` is mapped by letter. Combination packs/kits (ceiling `Tablet 25 mg(A) + 1 Tablet (250 mg+ 12.5 mg) (B)` "Combi Pack", retail combikits) are parsed best-effort but always flagged `combination_pack` for review because one SKU contains several dosage units. Validation asserts every multi-component parse produced exactly as many ingredient rows as components and that the key lists all of them.

## 8. Duplicate strategy (§20)
- Level 1 exact: same `source_id` and `record_hash` → later record `exact_duplicate`, `duplicate_of` = first (lowest page/row); retained in `source_records`, a `source_record_links` row is written, no product row and no price row for the duplicate (avoids double counting; counted as `duplicates.exact`, §13.3). Measured: retail 2, JA 0.
- Level 2 normalized: same source and same (canonical_key, manufacturer_key, marketing_company_key, brand, pack, price, price unit, SO, date) → `probable_duplicate`; price rows kept but `history_status='probable_duplicate'`.
- Level 3 same medicine, different product (same canonical_key, different `product_identity_key`, §5.5a) → distinct products; no flag; counted (products per medicine) in the report.
- Level 4 same `product_identity_key`, different SO/date/price → history (§9).
- Cross-source: PSD vs ceiling via §10 (`cross_source_duplicate` for exact overlaps); JA vs NPPA never duplicates (different price types).
- Within-source conflicts: JA L-Ornithine (same name, pack and category, different code and MRP) → both kept, `conflicting` by the JA rule in §9, listed in `duplicate_report.csv` (columns: record_id, source, page, row, serial, status, duplicate_of, group_key, differing_fields).

## 9. Historical-record strategy (§19)
History identity (group key, stored in `medicine_prices.history_group_key`), one rule per price type:
- `nppa_retail_price`: the product's `product_identity_key` (§5.5a = canonical_key, manufacturer_key, marketing_company_key, brand key, price_unit, price_unit_quantity). If its unit part is `raw:…` (unit unresolved), the row is **ungroupable**.
- `nppa_ceiling_price` (ceiling + PSD-loaded rows): `canonical_key|price_basis|price_unit|pack_content_quantity|pack_content_unit`. If `price_unit` is null (e.g. a clipped `1 M` unit not completed by §4.4) and `price_basis` ≠ `per_pack`, the row is **ungroupable**.
- `jan_aushadhi_mrp` (no SO/date): the product's `product_identity_key` (canonical_key, normalized product_name, pack_quantity, pack_unit). Rows with an unparsed pack (`raw:` part) are still grouped. JA has no dates, so grouping only drives the conflict / duplicate rule below, which compares like-for-like raw pack text.
Ungroupable rows get `history_group_key = null` and `history_status='single'`. They are counted in `normalization_report.json` as `history_ungroupable_unit_unresolved` (per source) and listed in `review_queue.csv` with that reason (non-blocking). A null unit is never treated as equal to another unit. One row → `single`; > 1 rows with different MRP → all `conflicting` (JA L-Ornithine); > 1 rows with equal MRP → first by Sr No `single`, the others `probable_duplicate`.

Date rule (retail/ceiling groups, after excluding `probable_duplicate` rows): sort by `source_date`; a singleton → `single`; rows on the newest distinct date → `latest`, or all `conflicting` if they carry different prices; rows on older dates → `historical`.

Status precedence (one status per price row, highest wins): `exact_duplicate` (Level 1 — no price row is created at all) > `probable_duplicate` (Level 2 / JA equal-MRP) > date-rule `latest`/`historical`/`conflicting` > `single`. The §13 history check ignores `probable_duplicate` rows.

Scope: `history_status` is computed over the source file versions processed in one run (Phase 1: one version per source). It is not a cross-version status; Phase 2 filters on `is_current` (exposed in the view) before treating `latest` as current. Nothing is deleted; older SOs simply become `historical`. Example expected from the sample, conditional: Adrenaline Injection 1 mg per 1 ml — ceiling 1547(E) 26-Mar-2024 ₹12.23 `latest`; PSD 1213(E) 25-Mar-2020 ₹15.61 `historical`. This holds only if (a) R3 fires and the PSD row is `loaded_historical` (§11), and (b) the ceiling row's clipped unit was completed (§4.4) to the same `price_unit`/pack content as the PSD row. Otherwise the ceiling row is ungroupable or in a different group, and both rows are `single`. The e2e test asserts whichever outcome the data produces, together with its reason. It does not assert the example unconditionally. Retail spans 2013–2024, so `historical` counts are expected to be non-zero (to be measured).

## 10. Provenance, hashing and versioning (§16, §39, §40)
Every curated row carries `source_id` + `source_record_id` + page + row (+ SO/date for prices); every `source_records` row carries file hash via `data_sources`, page, row, printed serial and `extracted_at`. `processed/manifest.json` = `{dataset_version, pipeline_version, generated_at, run_ts, sources:[{source_code, file, sha256, size, pages, records}], outputs:[{file, kind: csv|sql, rows, sha256, sha256_content}]}`. It is written last by promote as the commit marker (§2.3a). `sha256` is the SHA-256 of the raw file bytes. `import.mjs --dry-run` and the consumer check (§2.3a) use it. `sha256_content` is the run-independent content hash that Gate 11 uses. It is defined per kind below. `pipeline_version` is derived in `config.py`, never hand-maintained:
```python
files = sorted(ROOT.glob("pipeline/**/*.py")) + sorted(ROOT.glob("pipeline/vocab/*.csv"))
digest = hashlib.sha256(b"".join(
    p.relative_to(ROOT).as_posix().encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n")
    for p in files)).hexdigest()
PIPELINE_VERSION = f"{PIPELINE_SEMVER}+{digest[:10]}"     # ROOT = medicine-data/
```
Any normalizer, vocab or extractor change therefore yields a new `pipeline_version` and a new `dataset_version`. CRLF is normalized to LF before hashing, so a `core.autocrlf=true` checkout gives the same version. `.gitattributes` is not touched. The same CRLF normalization applies to the source-bytes hash inside `extractor_version` (§3.5). Test: a tmp copy of the tree with CRLF line endings yields an identical `pipeline_version`.

Run timestamp. One `RUN_TS = datetime.now(timezone.utc).isoformat(timespec="seconds")` (e.g. `2025-02-11T14:08:24+00:00`) is taken per process in `config.py`. Every `*_at` value written by that run uses it: `extracted_at` comes from the intermediate row, `ingested_at` = `RUN_TS` of the build. Timestamps appear only in columns whose name ends in `_at`.

Content hashes (Gate 11):
- CSV: `sha256_content` is computed over the CSV with **every column whose name ends in `_at`** removed (extracted_at, ingested_at, generated_at, created_at, updated_at, verified_at), rows in file order. No other column may hold a timestamp.
- Import SQL: `sha256_content = sql_content_hash(text)`:
  ```python
  TS_LITERAL = re.compile(r"'\d{4}-\d{2}-\d{2}T[0-9:.+\-Z]*'::timestamptz")
  def sql_content_hash(text: str) -> str:
      return hashlib.sha256(TS_LITERAL.sub("'<ts>'::timestamptz", text).encode("utf-8")).hexdigest()
  ```
  The SQL builder (`export_sql.py`) emits every timestamp value in exactly this form, `'<ISO-8601>'::timestamptz`, and only for `*_at` columns (`data_sources.ingested_at`, `source_records.extracted_at`). `medicines.created_at`/`updated_at` are **not emitted**. They come from DB defaults and the `set_updated_at` trigger. The SQL header comment contains `dataset_version` and `pipeline_version` but no timestamp. Dates (`source_date`, `document_date`) are emitted as `'YYYY-MM-DD'::date`, which the pattern does not match. export-sql asserts that the number of `TS_LITERAL` matches equals the number of timestamp values it emitted. A mismatch is fatal (exit 1), because it would mean a data string imitated the pattern or a timestamp escaped normalization. `dataset_version = "p1-" + sha256(pipeline_version + "|" + "|".join(sorted(f"{source_code}:{sha256}")))[:12]` — deterministic, so the same code + inputs always produce the same version and IDs. Both are recorded in `manifest.json` and `data_sources.pipeline_version`/`dataset_version`. Gate 11 (§13.1) requires equal `sha256_content` values (CSV rule and `sql_content_hash` above) across a cold rebuild. Raw `sha256` values are expected to differ and are not compared. On the curated tables, `dataset_version` means "the version that first produced this row" and `last_dataset_version` "the version that last produced it" (§16). A future file version yields a new `data_sources` row and new source records; `is_current` of the previous version of that source is set false at import; old prices remain as history.

## 11. Pharma Sahi Daam overlap strategy (§5, §21)
Runs in `stages/overlap.py` after both sources are normalized (`normalize` stage) and before `resolve`/`build`, because its output feeds ceiling unit completion (§4.4) and PSD loading. The decision is computed from the full comparison. It is not presumed from the sample.

Comparison fields per record: `compact_formulation` (NFKC, uppercase, alphanumerics only, which neutralizes OCR space loss and full-width glyphs), `alias_formulation` (ACICLOVIR and ACYCLOVIR compare equal only through the reviewed alias file). It is built per component, never by substring replacement. The formulation is split on `+`, `(A)`/`(B)`/… letter markers, `,` and ` AND `, and each component is compacted. A component is replaced by `compact(canonical)` only when it **equals** `compact(alias)` of an `ingredient_aliases.csv` row. The components are rejoined with `+` in their original order. Test: an alias embedded in a longer compact word is not replaced. `dosage_form`, `strength_key` (canonical components incl. units), `so_number`, `so_date`, `price` (Decimal, 2 dp), `price_unit` (normalized; a truncated ceiling unit is compared as a prefix of the PSD unit's raw text).

Matching is one-to-one and runs in passes. Each pass only sees records left unmatched by earlier passes. Candidates within a pass are blocked by the pass key; inside a block, pairs are formed greedily in ascending (ceiling SL No, PSD serial) order, so the result is deterministic.

| Pass | Block key | Additional equality required | Classification |
|---|---|---|---|
| P1 | compact_formulation, dosage_form, strength_key, so_number, so_date | price equal; unit equal | `exact` |
| P2 | same as P1 | price equal; ceiling unit truncated and a prefix of the PSD unit | `exact_truncated_unit` |
| P3 | alias_formulation, dosage_form, strength_key, so_number, so_date | price equal (unit equal or prefix) | `near` (differing_fields = [formulation_spelling]) |
| P4 | dosage_form, strength_key, so_number, so_date, price | compact_formulation Levenshtein ≤ 2, both lengths ≥ 8, and no other ceiling record in the block within distance 2 (ambiguity guard) | `near` (differing_fields = [formulation_ocr]) |
| P5 | compact_formulation (or alias), so_number, so_date, price | strength_key differs, but compact strength text Levenshtein ≤ 2 | `near` (differing_fields = [strength_ocr]) |
| P6 | compact_formulation (or alias), dosage_form, strength_key, so_number, so_date | price differs | `conflicting_price` |
| P7 | compact_formulation (or alias), dosage_form, strength_key, price | so_number or so_date differs | `conflicting_so` |

What is left becomes `only_in_psd` / `only_in_ceiling`. `near` pairs from P4/P5 are never used to correct data. They are links with `needs_review` and are listed in the overlap CSV. P3 pairs use only curated aliases, so they count as corroboration. P6/P7 pairs are never resolved automatically: both rows are kept, linked (`conflicting_price`/`conflicting_so`), and listed in `review_queue.csv`.

Dispositions are assigned in two steps. Step 1 assigns a **candidate disposition** to each PSD record from the matching result and the parse state. Step 2 runs after the decision rules R1–R4 below and assigns the **final disposition**. Only final dispositions create rows. Both are stored in `parsed_record` (`psd_candidate_disposition`, `psd_disposition`) and in the overlap CSV.

| Candidate | Condition | Final disposition (step 2) | Effect on master tables |
|---|---|---|---|
| `validation_only` | matched by P1/P2/P3 | `validation_only` always | no price row (avoids double counting); `source_record_links` row; ceiling record gets `corroborated_by_psd=true`; P2 supplies ceiling unit completion |
| `review_near` | matched by P4/P5 | `review_near` always | no price row; link + review |
| `conflict` | P6/P7 | `conflict` always | no PSD price row; both records flagged `conflicting`, review |
| `loaded_historical` | only_in_psd, so_date < `ceiling_newest_so_date` (26-Mar-2024), all fields parsed, no blocking OCR reason | `loaded_historical` **only if R3 fired and R1 passed**; otherwise `review_only`, reason `psd_only_not_loaded` | `nppa_ceiling_price` row with `source_id` = PSD; history per §9 |
| `loaded_supplementary` | only_in_psd, so_date ≥ `ceiling_newest_so_date`, fields parsed, no blocking OCR reason | `loaded_supplementary` **only if R4 fired**; otherwise `review_only`, reason `psd_only_current_so` | `nppa_ceiling_price` row from PSD with `needs_review=true`, reason `psd_only_current_so` |
| `review_only` | only_in_psd with a blocking OCR/parse reason (§13), or formulation text that could not be reconstructed into ingredients | `review_only` | `source_records` only; listed in `ocr_review_required.csv` |

Final `review_only` records produced by step 2 (reasons `psd_only_current_so` or `psd_only_not_loaded`) are listed in `review_queue.csv` and `ocr_review_required.csv`, with action `none`, and with their counts in the overlap report. They stay visible, but they are not loaded as prices. When R4 does not fire, no current-SO price row exists from PSD, which matches "the ceiling PDF alone is primary for current data". R3 fires exactly when there is at least one `loaded_historical` candidate and R1 passes, so a `loaded_historical` candidate is demoted only when R1 fails.

Statistics are written to `reports/pharma_sahi_daam_overlap.json`, one key per §21 item: `total_psd`, `total_ceiling`, `exact` (= P1), `exact_truncated_unit` (P2), `near` (P3 + P4 + P5, broken down by pass), `only_in_psd` (broken down by SO number and SO date), `only_in_ceiling` (broken down by NLEM version and SO), `conflicting_price`, `conflicting_so`, `ceiling_coverage` = (P1+P2+P3)/total_ceiling, `psd_coverage` = (P1+P2+P3)/total_psd, `ocr_field_accuracy` (§12), `ceiling_units_completed_via_psd`, `dosage_form_from_compact` count, `candidate_disposition_counts`, `disposition_counts` (final), `rule_fired` ({R1..R4: fired | not_fired | not_evaluated}), `source_role`, `recommendation`. Record-level pairs go to `pharma_sahi_daam_overlap.csv` (psd_page, psd_row, psd_serial, ceiling_page, ceiling_row, ceiling_sl_no, pass, classification, differing_fields, disposition) and to `source_record_links`.

Pre-registered decision rules. They are evaluated in order and the fired rule IDs go into the report:
- R1 (OCR gate, fails closed): if mean PSD record confidence < 0.90, or > 10% of PSD records carry a blocking OCR reason, or `ocr_field_accuracy` < 0.95, or `ocr_field_accuracy_pairs` < 100 (accuracy treated as unmeasured), or any `serial_gap` exists, PSD gets the recommendation **DO NOT LOAD INTO MASTER MEDICINE TABLE** (`source_role = {provenance_only}`, table below). R2–R4 are not evaluated, and their outcome is reported as `not_evaluated`. All `loaded_*` candidates become `review_only` (`psd_only_not_loaded`). Matched records keep `validation_only`/`review_near`/`conflict` as evidence links only. No PSD price rows are created, and the records stay in `source_records` for provenance. PSD unit completion still applies only to P1/P2 exact matches, because those are corroborated field by field.
- R2 (validation): if R1 passes and `ceiling_coverage` ≥ 0.95, the matched PSD records act as a **SECONDARY VALIDATION SOURCE**.
- R3 (historical): if R1 passes and there is at least one `loaded_historical` **candidate**, PSD-only older SOs are a **HISTORICAL SOURCE**.
- R4 (primary): PSD is **KEEP AS PRIMARY** only if all hold: R1 passes; `ceiling_coverage` ≥ 0.95 (PSD contains nearly every ceiling row); and `count(only_in_psd with so_date ≥ ceiling_newest_so_date) / total_ceiling > 0.05` (PSD carries materially more *current* rows than the ceiling PDF). Then PSD's `source_role` includes `primary` and the ceiling keeps `primary` too (co-primary; the ceiling text layer remains the preferred record wherever both match), and the report lists every current-SO PSD-only row. Otherwise the ceiling PDF alone is primary for current data (text layer, no OCR risk). `ceiling_newest_so_date` = max parsed ceiling SO date (measured 2024-03-26). Unit tests (`test_overlap.py`) cover R4 true (coverage 0.97, 8% current PSD-only) and false (coverage 0.97, 2%; coverage 0.90, 8%) from crafted statistics.
- If R2 fails while R1 passes, the report lists every unmatched ceiling record. PSD-only handling (R3, and R4 for `loaded_supplementary`) still runs.

Outcome → role mapping. This is the single function `psd_role(rules) -> (source_role, recommendation)` in `overlap.py`, and it is used everywhere (data_sources row, overlap report, final report):

| Outcome | PSD `source_role` | `recommendation` text |
|---|---|---|
| R1 fires | `{provenance_only}` | DO NOT LOAD INTO MASTER MEDICINE TABLE |
| R1 passes, none of R2–R4 fire | `{provenance_only}` | DO NOT LOAD INTO MASTER MEDICINE TABLE (+ list of unmatched ceiling records) |
| otherwise | union of fired: R2 → `secondary_validation`, R3 → `historical`, R4 → `primary` (array sorted in this order) | the fired labels joined with ` + ` (SECONDARY VALIDATION SOURCE / HISTORICAL SOURCE / KEEP AS PRIMARY), plus the supporting numbers |

The role set is therefore never empty, which satisfies `cardinality(source_role) >= 1` (§5.1). The ceiling's role is `{primary}` in every outcome. `recommendation` in the report is the human-readable form plus the supporting numbers. Consistency invariants (validation errors, §13):
- (a) if any price row has `source_id` = PSD, then `source_role` ∩ {historical, primary} ≠ ∅;
- (b) PSD price rows with `source_date ≥ ceiling_newest_so_date` exist only if `primary` ∈ `source_role`;
- (c) PSD price rows with older dates exist only if `historical` ∈ `source_role`;
- (d) `provenance_only` is never combined with another role.
`test_overlap.py` covers the R1 → `{provenance_only}` case, R1-pass with no other rule firing → `{provenance_only}`, `{secondary_validation, historical}`, and R4 → includes `primary` with `loaded_supplementary` rows. It also covers the R4-not-fired case, where a current-SO PSD-only candidate becomes `review_only` with `psd_only_current_so`.

Working hypothesis, recorded but not used as an input: the 23-row sample (19/19 1547/1548(E) rows exact, 4/4 1213(E)/2020 rows PSD-only) and 1042 − 908 = 134 suggest the outcome **SECONDARY VALIDATION SOURCE + HISTORICAL SOURCE**, with the ceiling PDF primary. The final report must state whether the measured numbers confirmed this hypothesis.

## 12. OCR quality control (§23)
`reports/ocr_review_required.csv` columns: `source, page, row, serial, field, raw_text, parsed_text, ocr_confidence, reason, action` (action ∈ `none`, `auto_corrected_corroborated`, `inferred_from_sequence`). Reasons: `low_confidence` (any data cell < 0.85 — configurable; probe: data cells mostly 0.90–0.99, header `SO` 0.56), `serial_ocr_mismatch`, `serial_not_detected`, `serial_low_confidence`, `row_missing` (one row per serial in a `serial_gap`, §3.4 step 6; blocking — the row was never extracted), `price_unparsed`, `so_unparsed`, `date_unparsed`, `suspicious_chars` (in unit/number tokens: `mca`/`mcq`→mcg?, `rng`→mg?, letter O / l / I / S / B inside numbers, `C1` for `Cl`, missing `(E)`), `spacing_unresolved`, `row_segmentation_fallback`. Rules: corrections are never silent; a correction is applied only when deterministic and corroborated by an exact ceiling match (then `auto_corrected_corroborated`, raw OCR still preserved); display spacing for formulation/dosage text is restored by segmenting against the ceiling/dosage-form lexicon only when the compact text equals a lexicon entry's compact form (flag `ocr_text_reconstructed_from=nppa_ceiling`), otherwise text stays compact and is queued. Engine identity, version, scale and model hashes are recorded in each cache file and in the report.

Spec §23 suspicious-pattern detectors. They are pure functions in `normalize/ocr_checks.py`, unit-tested, and run on the `ocr_clean` text of the strength, price, SO and date cells:
- unit-token confusions, checked against `unit_aliases.csv`: a token that is not a known unit but is within edit distance 1 of one (`mca`, `mcq`, `rng`, `mq`, `m1`) → `suspicious_chars`;
- letter-in-number: `[0-9][OoIlSB][0-9]` or a leading/trailing `O`/`l` adjacent to digits (`1O0`, `5l`) → `suspicious_chars`. It is not corrected unless corroborated;
- element confusions in formulation text: `C1`, `0` between letters (`S0DIUM`), `1` between letters → `suspicious_chars`;
- price cell that does not parse to a Decimal after stripping the currency glyph (`₹`, `&`, `%`, `?`, `#`) → `price_unparsed`;
- SO without `(E)` → `so_unparsed` (it is repaired to `(E)` only if corroborated by P1–P3 matching).

OCR quality metrics in `ingestion_report.json` → `pharma_sahi_daam.ocr_quality`: box-confidence distribution (min/p5/median/mean per data cell), cells < 0.85, records per reason, `serial_inferred` count, `row_segmentation_fallback` pages, and **`ocr_field_accuracy`**. That last metric is the data-driven check. Pairing: block PSD and ceiling records on (compact_formulation, so_number) — a key independent of the measured fields strength / price / date — and keep **only blocks containing exactly one ceiling record and exactly one PSD record** (many-to-many blocks such as Paracetamol Injection 150 mg ×6 packs, or several strengths of one formulation under one SO, are excluded because their pairing is undefined). Over those 1:1 pairs, `ocr_field_accuracy` = matching fields / compared fields for strength_key, price (2 dp), so_date (SO number is the block key, so it is measured separately as `so_number_accuracy` over 1:1 blocks on (compact_formulation, so_date)). The ceiling text layer is the ground truth. Reported with its denominator `ocr_field_accuracy_pairs` and a per-field breakdown; if pairs < 100, R1 (§11) treats accuracy as unmeasured and fails closed.

Blocking OCR reasons: `price_unparsed`, `so_unparsed`, `date_unparsed`, and `suspicious_chars` in a strength or price cell that is not corroborated. They lead to `review_only` (§11). Non-blocking reasons: `low_confidence` with every field parsed, `serial_inferred`, `spacing_unresolved` when the formulation can still be parsed into ingredients, and `row_segmentation_fallback`. Those records load with `needs_review`.

## 13. Validation strategy (§30, §47)
`stages/validate.py` runs on `processed/.staging/` inside `build`, after export-sql. The staged import SQL is part of what it validates. Standalone, it runs on `processed/` only after the §2.3a manifest check passes. Expected page counts and serial ranges are never literals in `validate.py`. Pages come from the run-start raw-manifest entry's `page_count` (= `doc.page_count`). Serial continuity means the serials are exactly `1..max(serial)` with `max(serial) == record count`. This version's literal numbers (37/595/62 pages; 2439/908/3111 records) are asserted only in the e2e tests. Each check: `{id, gate, severity: error|warning, count, sample_ids[≤20], description}` → `validation_report.json`; gates → `quality_gates.json`. Any `error` stops promotion (staging is kept for inspection; the previous `processed/` is untouched) and exits 1.

| Check | Severity | Gate |
|---|---|---|
| 4 source files exist, hashes equal manifest before and after the run | error | 1, 3, 11 |
| Required columns/headers present per source | error | 1 |
| Every page `1..page_count` (from the raw manifest) has an `ok` checkpoint; no `failed`/`no_table`/`header_mismatch` (`all_pages_processed`) | error | 1 |
| Serial continuity for JA, ceiling, retail: serials = `1..max(serial)`, `max(serial) == record count`; gaps listed | error | 1 |
| Intermediate sidecar of every source matches the current file hash, extractor_version and CSV hash (§3.5); `pending == 0` | error | 1, 11 |
| PSD serials: zero `serial_gap`; last row of page 62 OCR-read (`serial_inferred=false`, conf ≥ 0.85) and equal to record count (`last_serial_unverified`); per-page OCR-read serial spans consistent with row positions (`page_serial_inconsistent`) — §3.4 step 6 | error | 1, 9 |
| Text-PDF header row found on every page by `find_header_row` (no `header_mismatch`); page 1 header index = 1 | error | 1 |
| Processed CSV columns mirroring DB columns and the import SQL contain no U+0000 and no `\u0000` escape; `restore(db_safe_text(x)) == x` for every substituted value; `raw_record_encoding='nul_as_u2400'` exactly on rows that had a NUL | error | 3 |
| Reconciliation per source (§13.3): `rows_extracted = records_accepted + records_review + records_validation_only + records_rejected + duplicates.exact`; every source record in exactly one bucket; every emitted reason is mapped to exactly one issue family — nothing silently dropped | error | 2, 8 |
| `medicine_prices.raw_formulation` and `raw_dosage_strength` null on every `nppa_retail_price` / `jan_aushadhi_mrp` row (§5.7a) | error | 3 |
| Every product has a non-null `product_identity_key` equal to `build_product_identity_key` recomputed from its columns; every retail/JA price's `history_group_key` equals its product's key, or is null exactly when the key is ungroupable (§9) | error | 4, 8 |
| `source_record_links` ids equal the uuid5 link key (§5); no duplicate `(source_record_id, linked_source_record_id, link_type)` | error | 2, 11 |
| PSD role consistency (§11 invariants a–d): `source_role` non-empty; PSD price rows ⇒ role ∩ {historical, primary} ≠ ∅; current-SO PSD price rows ⇒ `primary`; older-SO PSD price rows ⇒ `historical`; `provenance_only` alone | error | 9 |
| Import SQL (staged): pglast parse OK; no U+0000 / `\u0000`; per-table insert counts = CSV row counts; FK closure and id uniqueness over the inserted ids; `TS_LITERAL` match count = emitted timestamp count (§10, §16) | error | 2, 11 |
| Every source_record has source_id + row (+ page for PDFs); every product/price links to a source_record and data_source | error | 2 |
| raw_record non-empty and equals the intermediate raw row (hash) | error | 3 |
| Every loaded record has normalized name, canonical_key, dosage_form in vocab, product_category in vocab | error | 4, 6 |
| Multi-component parses: ingredient row count = components = key components | error | 5 |
| strength_value ≥ 0, strength_value_max ≥ value, units in vocab | error | 6 |
| price ≥ 0; price_type/basis/tax_status in vocab; tax_status consistent with source; raw_price_text kept | error | 7 |
| per_unit rows have price_unit; unspecified rows have null normalized_unit_price | error | 7 |
| pack_quantity > 0 where present | error | 6 |
| SO dates parse, 2000-01-01 ≤ date ≤ document_date; unparseable ones are in review queue | error | 7 |
| history_status assigned to every price; JA groups follow the JA rule (§9); in every retail/ceiling history group with >1 distinct source_date, ignoring `probable_duplicate` rows, exactly the newest-date rows are `latest`/`conflicting` and all others `historical`; no price row dropped between resolve input and output | error | 8 |
| Every price/product row with a non-blocking review reason has `needs_review=true` and that reason in `review_reasons`; every PSD `loaded_supplementary` price has `needs_review=true` with `psd_only_current_so`; every PSD-sourced price whose record has any non-blocking OCR reason has `needs_review=true`; `medicines.needs_review` equals own reasons ∨ bool_or(products, prices) | error | 9, 12 |
| Master view CSV row-level parity with the three-branch rule (§5.8) | error | 4 |
| Zero `historical` rows in retail (would contradict the measured 2013–2024 spread) | warning | 8 |
| PSD dispositions: every PSD record has exactly one; disposition counts sum to total_psd; no PSD price row for `validation_only`/`review_near`/`conflict`/`review_only` | error | 9 |
| Overlap report present with all §21 statistics and a recommendation | error | 9 |
| OCR records with confidence below threshold are in `ocr_review_required.csv` | error | 9 |
| No column name or vocab value implying clinical equivalence/substitution. The check matches exact tokens, never substrings. Names are lowercased and split on `_`/space. A name fails if any token is in {`substitute`, `substitutes`, `substitution`, `bioequivalent`, `safer`}, if any adjacent token pair is `equivalent to`, `therapeutic equivalent` or `alternative to`, or if any token starts with `recommend`. It runs over every CSV header, migration-021 column name and vocab CSV value. `equivalent_of` is explicitly allow-listed (it stores the label's own "eq. to" text, a salt/strength declaration, not a clinical claim, §7). All applied aliases come from the curated file. | error | 12 |
| canonical_key unique; FK integrity across CSVs; deterministic IDs re-derivable | error | 4 |
| Non-medicine test items (stopcock, abdominal belt) categorized non-medicine | error | 12 |
| Zero-MRP, price_unit_unspecified, pack_unparsed, implicit_quantity, `history_ungroupable_unit_unresolved` counts | warning | — |

### 13.3 Data-quality report schema (spec §31) — `reports/normalization_report.json.sources.<source_code>`
`build` writes this object (after resolve, from the staged tables) for each of `jan_aushadhi`, `nppa_ceiling`, `nppa_retail`, `pharma_sahi_daam`, with exactly these keys:

| Key | Definition |
|---|---|
| `source_file`, `file_sha256` | from the run-start raw-manifest entry |
| `pages_total` | raw-manifest `page_count` (null for JA) |
| `pages_processed` | pages with an `ok` checkpoint (null for JA) |
| `rows_extracted` | intermediate CSV row count = `source_records` rows for the source |
| `records_accepted` | loaded (produced ≥ 1 product or price row) with `needs_review=false` on every row it produced |
| `records_review_loaded` | loaded, with `needs_review=true` on at least one produced row |
| `records_review_only` | not loaded, kept in `source_records` with `normalization_status='needs_review'`: blocking reasons, `extraction_status='partial'`, PSD final `review_only`/`review_near`/`conflict` |
| `records_review` | `records_review_loaded + records_review_only` (spec "records requiring review") |
| `records_validation_only` | PSD final `validation_only`: matched evidence that by design creates no row (0 for the other sources) |
| `records_rejected` | `extraction_status='failed'` (malformed row, e.g. CSV width ≠ 6). Such records are kept in `source_records` but cannot be normalized |
| `duplicates` | `{exact, probable}`. `exact` = Level-1 duplicates (no product/price row). `probable` = Level-2/JA-equal-MRP rows. These are loaded, already counted in accepted/review, and **not** part of the sum |
| `missing_values` | `{field: count}` of empty required raw fields per §14.2, every §14.2 field of the source present (0 allowed) |
| `ocr_issues` | `{reason: count}` for the OCR family (§12 reasons); `{}` for non-OCR sources |
| `normalization_issues`, `price_parsing_issues`, `date_parsing_issues`, `company_parsing_issues` | `{reason: count}` per family |
| `history_ungroupable_unit_unresolved` | count (§9) |

Buckets are exclusive and assigned in precedence order: rejected > duplicates.exact > validation_only > review_only > review_loaded > accepted. **Invariant** (validation error, §13 table): `rows_extracted = records_accepted + records_review + records_validation_only + records_rejected + duplicates.exact`. Issue families: `config.REASON_FAMILY` maps every reason code to exactly one of `extraction, ocr, normalization, price, date, company, duplicate, history`, for example `price_unparsed`/`zero_mrp`/`price_unit_truncated_unresolved` → price, `unparseable_date`/`so_date_count_mismatch` → date, `company_missing` → company. Issue counts are records carrying the reason, so one record may count under several reasons. A reason missing from `REASON_FAMILY` is a validation error. `report.py` reads only these keys for the §31/§46 per-source numbers, and no other derivation is allowed. A missing key prints `NOT MEASURED` and fails Gate 1 (§23).

### 13.1 `verify` stage — Gates 10 and 11 (`stages/verify.py`, npm `medicine:verify`, last step of `pipeline`)
- (a) Gate 10: runs `python -m pytest medicine-data/tests -m "not slow" --junitxml=medicine-data/reports/pytest.xml` as a subprocess (timeout 1200 s; per-test timeout 300 s from `pytest.ini`). Parses the junit XML: It then runs `node --test medicine-data/tests/node/` (timeout 120 s). Gate 10 passes only if `failures == 0`, `errors == 0`, zero skipped tests carry the `e2e` marker (e2e tests record their marker in the junit `properties`), **and** the node test run exits 0. The `@pytest.mark.db` test (§15) and `slow` tests are not part of Gate 10; their status is reported.
- (b) Gate 11 (reproducibility from raw): re-runs extraction for JA/ceiling/retail with `--force` into `processed/.verify/` with a separate checkpoint root (`intermediate/cache/.verify/`, ≈3 min measured: retail ≈2.5 min, ceiling ≈10 s), PSD from the OCR **box** cache (row segmentation, serials, normalization re-run from boxes), then normalize → overlap → resolve → build-to-staging → export-sql → validate into `processed/.verify/`. The rebuild uses its own intermediate root and never promotes, so `processed/` is untouched. `verify` first runs the §2.3a manifest check on `processed/`. It then compares each output's `sha256_content` with the manifest's `outputs[].sha256_content`. For CSVs that is the `*_at`-excluded hash. For the import SQL it is `sql_content_hash`, with timestamps normalized (§10). Raw `sha256` is not compared, because timestamps legitimately differ. Gate 11 passes only if every file matches. Mismatching files are listed with the first differing row (CSV) or the first differing statement index (SQL, compared after `TS_LITERAL` normalization).
- (c) OCR determinism spot check: re-OCRs PSD pages 1, 31, 62 cold (≈50 s) and requires byte-identical box JSON to the cache; mismatch → Gate 11 fails with the page list.
- Results written to `quality_gates.json` (gates 10, 11 with evidence) and `reports/verify_report.json`. Long work: `verify` is run in the background like ingest (`run_in_background=true`, log `medicine-data\logs\verify.log`), polling `reports/verify_progress.json`.

### 13.2 Review handling
A record is **loaded with `needs_review`** for non-blocking reasons (low OCR confidence with all fields parsed, implicit quantity, unit completion, spelling/alias applied, company join heuristic, `dosage_form_conflict`/`dosage_form_missing`, `dosage_form_from_compact`, `history_ungroupable_unit_unresolved`, `psd_only_current_so` on a `loaded_supplementary` row, which exists only when R4 fired). For those records, the flag and reasons are written onto the product and/or price row the record produces (`needs_review`, `review_reasons`). They propagate to `medicines.needs_review`, so authenticated readers and the master view see them. A record is **kept only in `source_records` (`normalization_status='needs_review'`)** for blocking reasons, and for PSD records demoted to `review_only` by step 2 of §11 (`psd_only_current_so` when R4 did not fire, `psd_only_not_loaded`). The blocking reasons are: no parseable price; no active ingredient for a category=medicine record; unresolved column shift; unparseable date where no date at all; unresolved serial collision; combination_pack where components can't be separated. The blocking/non-blocking lists live in `config.py`. `review_queue.csv` lists every review record (source, page, row, serial, reasons, raw excerpt).

## 14. Error handling and input validation

### 14.1 Operations
| Operation | Failure | Recoverable? | Caller receives | Logged |
|---|---|---|---|---|
| Locate source file | missing / unreadable | fatal for that source; stage continues other sources | stage exit 2 at end, `ingestion_report.json` `status=missing` | ERROR |
| Hash verify | differs from manifest | recoverable (new version) | new dataset_version; checkpoints with old hash ignored | WARNING |
| CSV decode/header | not UTF-8 / header mismatch | fatal for JA | exit 2 | ERROR |
| CSV row width ≠ 6 | malformed row | recoverable | record `extraction_status=failed`, review | WARNING (count) |
| Open PDF | corrupt/encrypted | fatal for that source | exit 2 | ERROR |
| Page extraction | exception, no table, header mismatch | recoverable per page | checkpoint `status=failed|no_table|header_mismatch`; retried once; validation error if still failing | ERROR with page |
| Column mapping | shape check fails | recoverable | `partial` + review | DEBUG per row, summary count INFO |
| OCR engine init | onnxruntime/model load error | fatal for PSD | exit 2, other sources complete | ERROR |
| OCR page | exception | recoverable per page | checkpoint failed, retried once | ERROR with page |
| Page budget (any PDF) | > `--max-seconds` budget, or `--pages` chunk leaves pages pending | recoverable | stage stops starting pages, assembly skipped, **exit 3** "partial; resume with the same command"; `pipeline` stops | INFO |
| `--pages` with ≠ 1 source | ambiguous invocation | fatal (usage) | exit 2 "use --pages with a single --sources value" | ERROR |
| normalize input check | sidecar missing, or file_sha256 / extractor_version / csv_sha256 mismatch, or `pending > 0` | fatal for the stage | exit 2 `intermediate_stale` (source + field named); nothing read | ERROR |
| Promote | `atomic_write`/rename retries exhausted mid-set | fatal | exit 1; `manifest.json` absent (renamed to `.prev` in step 1), so consumers report `processed_incomplete`; staging kept; re-run `build` | ERROR with file |
| Consumer manifest check (§2.3a) | manifest missing / file missing / `sha256` mismatch | fatal for that consumer | exit 1 `processed_incomplete` with file list | ERROR |
| export-sql timestamp check | `TS_LITERAL` match count ≠ emitted timestamp count | fatal | exit 1, nothing promoted | ERROR |
| Normalize field | unparseable value | recoverable | null normalized value + reason in `review_reasons` | summary counts INFO; details in reports |
| Write output | I/O error | fatal | exit 1; temp file removed; previous file intact (atomic replace) | ERROR |
| Validation | error-severity check | fatal for promotion | exit 1; staging kept | ERROR per check |
| export-sql | pglast parse error; U+0000 / `\u0000` found in output | fatal | exit 1, nothing promoted (export-sql runs before validate/promote) | ERROR with statement index |
| `db_safe_text` | input already contains U+2400 (substitution would not be reversible) | fatal for build | exit 1 | ERROR with record id |
| Acquire extraction lock | held by another process | fatal for that source | exit 2 | ERROR |
| verify | pytest failure / e2e skipped / content-hash mismatch | gate failure (not a crash) | exit 1, `quality_gates.json` updated | ERROR per failing gate |
| import.mjs `--dry-run` | manifest missing, SQL file missing / `sha256` ≠ manifest | fatal | exit 1 `processed_incomplete` | ERROR |
| import.mjs `--dry-run` | `DATABASE_URL` unset | not an error | prints `target: (not configured)`, exit 0 | INFO |
| import.mjs `--apply` | flags missing, connection/SQL error, statement timeout | fatal | exit 1, `rollback` issued on the same session | ERROR via `scrub()` (no secrets) |
Exit codes: 0 ok, 1 validation/write/import/promote failure, 2 source/engine/usage/stale-intermediate failure, **3 partial ingest (resume with the same command)**. `run.mjs` propagates all four unchanged.

### 14.2 Field-level input rules (raw extraction; failure → review reason, never fatal)
| Source field | Rule |
|---|---|
| JA Sr No | required, integer, contiguous |
| JA Drug Code | required, digits, unique in file |
| JA Generic Name | required, 1–500 chars |
| JA Unit Size | required, ≤ 200 chars |
| JA MRP | required, `^\d+(\.\d+)?$`, ≥ 0; 0 → `zero_mrp` |
| JA Group Name | required |
| Ceiling SL No / NLEM | integer contiguous / in {2011, 2015, 2022} |
| Ceiling & PSD Formulation, Dosage & Strength | required, ≤ 500 chars |
| SO Number (all PDFs) | `\d{1,5}\s*\(?E\)` per item after cleaning |
| SO Date (all PDFs) | §4.1 `parse_so_date` grammar |
| Price (all) | Decimal ≥ 0, ≤ 2 decimals ceiling/PSD, ≤ 3 retail |
| Retail S.No | integer contiguous |
| Retail Units | required (empty → `price_unit_missing`) |
| Retail Manufacturer / Marketing | required (empty → `company_missing`) |
| PSD cell confidence | ≥ 0.85 per data cell else `low_confidence` |

### 14.3 Invariant ownership
- Raw sources immutable — pipeline (read-only opens, no write paths outside `medicine-data/`) + validation re-hash. Both, because a bug in one layer must still be caught.
- Provenance completeness — pipeline build + DB `NOT NULL`/FK constraints (defence in depth for any future import path).
- Vocabulary validity — normalizers (source of truth, tested) + DB `CHECK` constraints (reject a bad import).
- Canonical key uniqueness — pipeline (one medicine per key) + DB unique index.
- No clinical equivalence — data model has no such fields; aliases only from the curated, reviewed CSV; Gate 12 check.
- Read-only exposure to the app — DB grants + RLS (the only layer the frontend touches).
- No double counting of duplicates — resolve stage (no price row for exact duplicates) + unique `(source_record_id, price_type)`.
- DB-storable raw text (no U+0000) — `build` (`db_safe_text`, the only producer of DB-mirroring values) + `export-sql` assertion + validation check; the DB itself would reject NUL, but only at apply time, which is too late.
- Single extraction writer per source — OS file lock (`checkpoint.py`); the OS, not the pipeline, owns release on crash.
- PSD row completeness — `pharma_sahi_daam.py` serial assignment (gaps surfaced, never renumbered) + validation (`serial_gap`, `last_serial_unverified`).
- Review visibility — `build` sets `needs_review`/`review_reasons` on products/prices/medicines; validation checks propagation; the view exposes them.
- Processed set consistency — promote (manifest written last, §2.3a) + every consumer's manifest check. The writer alone cannot guarantee it on Windows, so readers verify.
- Fresh intermediates — assembly sidecar (writer) + `normalize` input check (reader), §3.5.
- PSD role ↔ loaded rows — `overlap.py` (`psd_role`, step-2 dispositions) + validation invariants a–d (§11). The role is computed from the same rule results that gate loading, so they cannot drift apart unnoticed.
- Product identity — `resolve` (`build_product_identity_key`, single function used for products and history) + validation recomputation.
- Stable child-row set in the DB — export-sql (deterministic ids + stale derived-row deletes, §16) + the unique constraints on `(medicine_id, component_order)` and on the link triple.

## 15. Supabase migration `021_medicine_master_data.sql`
Follows 009/011/017 conventions: header comment (purpose, security model, why each deviation), `set local search_path = public, extensions, pg_catalog;`, `create table if not exists`, idempotent `drop policy if exists`/`create policy`, `comment on table/column` for every table and non-obvious column.
- `create extension if not exists pg_trgm with schema extensions;` followed by a guard. `if not exists` is a no-op when pg_trgm is already installed in another schema, and `extensions.gin_trgm_ops` would then fail with an obscure error. A DO block is not a function, so the "no new functions" rule holds:
  ```sql
  do $$ begin
    if exists (select 1 from pg_extension e join pg_namespace n on n.oid = e.extnamespace
               where e.extname = 'pg_trgm' and n.nspname <> 'extensions') then
      raise exception 'pg_trgm is installed outside schema extensions; move it before applying 021';
    end if;
  end $$;
  ```
  Then GIN `extensions.gin_trgm_ops` indexes on `medicines.search_name`, `medicines.search_ingredients`, `medicine_products.search_brand`.
- B-tree indexes on every FK (`medicine_ingredients.medicine_id`, `medicine_products.medicine_id/source_id`, `medicine_prices.medicine_id/product_id/source_id/source_record_id`, `source_records.source_id`, `source_record_links` both ends), plus `medicine_ingredients (base_ingredient_name, strength_value, strength_unit)`, `medicine_products (manufacturer_key)`, `(marketing_company_key)`, `(product_identity_key)`, `medicine_prices (history_group_key)`, `medicine_prices (price_type, source_date desc)`, `medicines (dosage_form, release_type)`.
- `updated_at` trigger on `medicines` using existing `public.set_updated_at()`.
- RLS on the 8 **tables**: `alter table … enable row level security` on all of them; `revoke all on public.<t> from anon, authenticated;` for each. The 6 public tables (`data_sources, medicines, medicine_ingredients, medicine_products, medicine_prices, ingredient_aliases`) get `grant select on public.<t> to authenticated;` plus `drop policy if exists <t>_select_authenticated on public.<t>; create policy <t>_select_authenticated on public.<t> for select to authenticated using (true);`. `source_records` and `source_record_links`: no grants and no policies → reachable only by service_role / the migration owner (raw data never exposed, §38). No INSERT/UPDATE/DELETE grants to any app role (writes only by server-side import). `anon` gets nothing.
- View (views have no RLS of their own; `CREATE POLICY` on a view is an error): `create or replace view public.medicine_master_view with (security_invoker = true) as …` (§5.8), then `revoke all on public.medicine_master_view from anon, authenticated; grant select on public.medicine_master_view to authenticated;` — **no policy**. With `security_invoker`, the caller's grants and the underlying tables' RLS policies apply; it never references `source_records`/`source_record_links`.
- No new functions (so migration 017's anon-EXECUTE concern does not arise).
- Phase 1 does NOT run `npm run db:migrate` (which applies all pending files to the remote project). Applying it is a later, explicit user action.

### 15.1 Migration verification (two layers)
(a) **Mandatory AST assertions** in `tests/test_schema_sql.py` using `pglast.parse_sql` on 021 (pglast parse alone cannot catch RLS or semantic errors):
- every `CreateStmt` has a matching `AlterTableStmt` with `AT_EnableRowSecurity` and a `GrantStmt(is_grant=false, privileges=all)` revoking from `anon` and `authenticated`;
- no `GrantStmt` grants to `anon`; every grant to `authenticated` is `SELECT` only;
- no `GrantStmt` or `CreatePolicyStmt` targets `source_records` or `source_record_links`;
- no `CreatePolicyStmt` targets the view; each of the 6 public tables has exactly one `for select to authenticated` policy;
- the `ViewStmt` has option `security_invoker=true` and no `RangeVar` in its query tree names `source_records` or `source_record_links`;
- no `A_Const` NULL inside an `IN` list (`A_Expr` kind `AEXPR_IN`) within any CHECK constraint;
- every `dosage_form` CHECK lists exactly the values in `vocab/dosage_forms.csv`;
- every FK column referenced in §15 indexes has a `CREATE INDEX`;
- CSV header sets equal the migration column lists for every table and the view.
- the pg_trgm guard `DoStmt` precedes the first `gin_trgm_ops` index; `CREATE FUNCTION` count is 0;
- `medicine_prices` carries the `raw_formulation`/`raw_dosage_strength` CHECK (§5.6); `source_record_links` has the unique triple; `medicine_products.product_identity_key` is `not null` and indexed.
The same parser runs over the generated import SQL: parse, no U+0000 / `\u0000`, `DeleteStmt` targets only `medicine_ingredients`, `source_record_links`, `ingredient_aliases`, and the outer statements start with `begin` and end with `commit`.

(b) **Optional real apply** (`@pytest.mark.db`, outside Gate 10): `pgserver==0.1.4` has a cp312 win_amd64 wheel (reviewer-verified via `pip install --dry-run`). It goes in a separate `medicine-data/requirements-dev-db.txt` installed by `npm run medicine:setup -- --with-db` (background, logged). The test starts a throwaway server in a tmp dir (timeout 120 s), creates roles `anon`, `authenticated` (NOLOGIN), schema `extensions`, and a stub `public.set_updated_at()` (if `pg_trgm` is not in `pg_available_extensions` of the bundled server, the test is skipped with that reason rather than editing 021); applies 021, then the import SQL, each in a transaction; asserts `set role anon; select 1 from public.medicines` → permission denied, `set role authenticated; select 1 from public.source_records` → permission denied, `set role authenticated; select count(*) from public.medicine_master_view` succeeds and equals the CSV row count, and the view's `(price_id, product_id, medicine_id)` multiset equals the CSV's. If the wheel fails to install or the server fails to start, the test is skipped with the reason, and the final report records "local DB apply: skipped — <reason>" (never reported as passed).

## 16. Import design (dry-run)
- `export-sql` (Python) writes `processed/import/medicine_import_<dataset_version>.sql`: `begin;` → inserts in FK order data_sources → source_records → medicines → medicine_ingredients → medicine_products → medicine_prices → ingredient_aliases → source_record_links, as multi-row `insert … values … on conflict (id) do update set <every non-key column> = excluded.<col>` batches of 500 (≈7.5k source records total, expected a few MB). Excluded from the update set: `id`, `data_sources.ingested_at`, `medicines.created_at`, and `dataset_version` on curated tables (first-producing version is preserved); `last_dataset_version` is updated. This lets a pipeline fix on the same source files reach the DB (spec §37 "fix the pipeline, never edit rows"). Ids come only from the uuid5 list (§5, including `link|…`), so a re-import upserts in place and never duplicates. After the upserts, still inside the same transaction, **derived** child rows that this dataset no longer produces are deleted. They are fully re-derivable from raw, so deleting them loses no source or history data. The id arrays are emitted sorted for determinism:
  ```sql
  delete from public.medicine_ingredients mi
   where mi.medicine_id in (select id from public.medicines where last_dataset_version = '<this>')
     and mi.id <> all ('{<all ingredient ids in this import>}'::uuid[]);
  delete from public.source_record_links l
   where l.source_record_id in (select id from public.source_records
                                where source_id = any ('{<source ids in this import>}'::uuid[]))
     and l.id <> all ('{<all link ids in this import>}'::uuid[]);
  delete from public.ingredient_aliases where alias <> all ('{<all aliases in this import>}'::text[]);
  ```
  The first statement removes, for example, the third ingredient row of a medicine whose representative record now parses to two components. The second removes overlap and duplicate links the current pipeline no longer derives for the same source files. The third keeps the aliases table equal to the curated file. **`data_sources`, `source_records`, `medicines`, `medicine_products` and `medicine_prices` are never deleted** by the import. Only the soft retirement below applies to them. After the deletes: `update public.medicines set is_active_in_dataset = false where last_dataset_version <> '<this dataset_version>' and not exists (select 1 from public.medicine_prices p where p.medicine_id = medicines.id and p.last_dataset_version = '<this>') and not exists (select 1 from public.medicine_products pr where pr.medicine_id = medicines.id and pr.last_dataset_version = '<this>');` — a medicine whose `canonical_key` changed is marked, never deleted. Product/price rows no longer produced keep their older `last_dataset_version` (exposed in the view as `dataset_version`), so Phase 2 can filter them out without deletion. Then `update public.data_sources set is_current = false where source_code = … and file_sha256 <> …;` for superseded versions, `commit;`. Values are escaped by a single tested literal function (E-strings, `''` and `\\` doubling, `::jsonb` casts), and every string passes through `db_safe_text`/`db_safe_json` first (§5), so the file contains no U+0000 byte and no `\u0000` escape (asserted by export-sql and by a test). Data comes from files, but the SQL builder is still treated as untrusted-input sensitive. Timestamps are emitted only as `'<ISO-8601>'::timestamptz` in `*_at` columns, and `created_at`/`updated_at` are not emitted (§10). The file is written to `processed/.staging/import/` and promoted with the CSVs. Its raw `sha256` and its `sql_content_hash` go into `manifest.json` (§10, §2.3a). pglast parses the whole file, and any error fails the stage before validate/promote.
- Dry-run checks run inside `validate` on the staged SQL and CSVs, before promote: row counts per table, FK closure, uniqueness, and the timestamp-literal count. They are reported in `validation_report.json` (§13).
- `scripts/medicine/import.mjs --dry-run` (default when no flag): runs the §2.3a manifest check, verifies the SQL file's raw `sha256` against the manifest, and prints per-table counts. It never connects. It does **not** require `DATABASE_URL`: when that is set, it prints the target it *would* use (redacted via `redactDatabaseUrl`), and when it is unset, it prints `target: (not configured)`, exit 0.
- `--apply` exists for later use but requires both `--apply` and `--confirm-remote-import=<dataset_version>`. It connects with `scripts/lib/pg.mjs` `connect({applicationName:'medix-medicine-import'})`, which sets `statement_timeout: 120000`, then runs `set statement_timeout = '15min'` on the same session. It sends the file **as-is** as one simple-query call. The file already contains `begin;`…`commit;`, so `import.mjs` adds no outer transaction. On any error it issues `rollback` (harmless if no transaction is open) and exits 1, logging through `scrub()`. It is not executed in Phase 1 and is reported as untested.
- No system Postgres is available (Docker daemon not running, no psql/supabase CLI — as observed in the initial design step, not re-checked in review). The real-apply check is the optional `pgserver` test (§15.1b); otherwise dry-run + AST assertions only.

## 17. Test strategy (§24, §35, §36)
- Unit (fast, no files): one module per normalizer with verbatim sampled strings, e.g. `parse_price('\x00 \x000\x00.\x002\x008\x00(\x001\x00 \x00T\x00a\x00b', 'nppa_ceiling')` → 0.28 + clipped unit `1 Ta`; `parse_price_unit` completion `1 Ta`→tablet, `1 G`→g, `1 M` alone → unresolved; `parse_so_number('2872(E) and\n1208(E)')`, `('5493 (E)')`, `('999E)')`; `parse_so_date('20/09/2013\nand\n05/05/2014')`, `('05-Nov-13')`, `('2024-12-19')`, `('23/01/208')` → None; `rejoin_wrapped_lines(['Paracetamo','l Drops'])`, `(['Akums','Drugs & Ph','armaceutica','ls Limited'])`, `(['Cream','base'])` (no join); `normalize_company_name('M/s Windlas Biotech Limited /')` vs `'Windlas Biotech Pvt. Ltd.'` (different keys) and `'Pure & Cure'` = `'Pure and Cure'`; `normalize_strength('ORAL LIQUID 250 MG/ 5 ML')` keeps 5 ml and concentration 50 mg/ml; `'1000 mg'` → 1000 mg canonical with raw kept, and `'1 g'` → same canonical; `'13-15mg'` range; `normalize_release_type('SR')` ≠ `'ER'`; `normalize_pack_size("10's", 'tablet')`, `('500 ml')`, `('Vial & Wfi')`, `('5 cm X 3 m in Monopack')`; `classify_product_category` for `3-way stopcock with 10 cm extension line` and `Abdominal Belt Velcro, Cream color (Large)` → not medicine; `parse_composition` for `Amoxycillin 500mg and Potassium Clavulanate 125mg Tablets IP`, `Paracetamol 650mg and Caffeine 50mg Tablets IP`, `Each 5 ml contains: Paracetamol IP 250 mg,Mefenamic Acid IP 100 mg`, `Metoprolol succinate - 47.50 mg eq. to Metoprolol Tartrate - 50 mg (as extended release form)`, ceiling `ABACAVIR (A)+LAMIVUDINE (B)` / `TABLET 600 (A) + 300 MG (B)`, `Beclomethasone … Praservative: Chlorocresol IP 0.1% w/w` (excipient inactive); canonical keys for §33 examples; Metformin 500 vs Metformin SR 500 different keys.
- Unit (NUL safety, `test_io_utils.py`): `db_safe_text` on the verbatim ceiling cell `'¹\x00 \x000\x00.\x002\x008\x00(\x001\x00 \x00T\x00a'` → no `\x00`, `had_nul=True`, and `restore(...)` equals the input; input already containing U+2400 → raises; `atomic_write` retries on a mocked `PermissionError` and succeeds on attempt 3; progress-write exhaustion only warns.
- Unit (`extract_brand_name`, dosage-form precedence, rejoin rules): the §4.1/§4.2 examples.
- Unit (PSD serial assignment, `test_psd_serials.py`, synthetic band lists): exact sequence; one unreadable serial → inferred; a dropped row (`…, 41, 43, 44`) → `serial_gap` 42 + `row_missing`, later serials **not** renumbered; an unconfirmed jump (`41, 47, 43`) → inferred 42 + `serial_ocr_mismatch`; last-row inferred → `last_serial_unverified`.
- Extraction integration (real files, small ranges, seconds): `find_header_row` on ceiling and retail page 1 → index 1, 7 / 9 logical columns; page 2 → index 0; ceiling page 1 (24 rows, S.No 9 Abacavir+Lamivudine), retail page 2 (S.No 9–17; Paracetamol drops = **S.No 13, table row 5**, 3389(E), 05-Nov-13 — the e2e test asserts both `source_serial == '13'` and `source_row == 5`), retail page 1 (11-column table maps to 9 logical columns), a column-shift page (found during implementation from the measured rows) → review, checkpoint resume (run pages 1–3, delete one checkpoint, rerun → only that page processed). PSD page 1 OCR is `@pytest.mark.slow`; it uses the OCR cache if present and is skipped (with reason) otherwise, never run implicitly for 16 s.
- End-to-end on `processed/` (`@pytest.mark.e2e`, skipped with a clear message if processed data is missing; Gate 10 fails if any e2e test is skipped — enforced by `verify`, §13.1): §35 list — Paracetamol 650/500 mg tablet, Amoxicillin 500 mg, Amoxicillin + Clavulanic Acid, Azithromycin 500 mg, Cetirizine 10 mg, Pantoprazole 40 mg, Metformin 500 mg vs Metformin SR 500 mg, combinations, a syrup, an injection, a cream, drops, and stopcock/abdominal belt as non-medicines. §36 Paracetamol: lookup by key `paracetamol|650|mg|tablet` returns the ceiling record (₹2.01, per_unit tablet, 1547(E), 26-Mar-2024, page 29, NLEM 2022) and retail single-ingredient 650 mg tablet records (pages 25 and 30 measured); the JA `Paracetamol 650mg and Caffeine 50mg` product must not appear under the single-ingredient key; for each of JA / retail / PSD the test asserts whatever the data contains (presence is asserted only where measured above; absence is reported, never fabricated).
- Overlap (`test_overlap.py`, synthetic records, no OCR): one fixture per pass P1–P7, plus the ambiguity guard (two ceiling names within distance 2 → no P4 match), one-to-one behaviour (two identical PSD rows vs one ceiling row → one match + one only_in_psd), deterministic ordering, disposition for each case, each decision rule R1–R4 firing (and not firing) from crafted statistics, `ocr_field_accuracy` excluding a 2×2 block from pairing, and R1 failing closed when pairs < 100.
- OCR checks (`test_ocr_checks.py`): `mca`/`rng` flagged, `1O0` flagged, `S0DIUM` flagged, `500` and `MG` not flagged; `ocr_clean('TABLET300MG')` = `TABLET 300 MG`; full-width `（` → `(`.
- Checkpoint (`test_checkpoint.py`, tmp dir): atomic write; corrupt JSON treated as absent; `extractor_version` mismatch → re-extract; a second process (spawned with `subprocess`, timeout 30 s) cannot acquire a held lock and exits 2; after the holder process exits (including a hard kill), the lock is acquirable again without any stale-lock logic; `--max-seconds 0` processes no page and reports partial.
- Schema: the §15.1(a) AST assertions on `021_medicine_master_data.sql` and the generated import SQL (incl. no U+0000/`\u0000`); optional §15.1(b) `@pytest.mark.db` real apply.
- Reproducibility: unit test that re-running `build` on unchanged intermediates yields identical content hashes (`*_at` excluded); the full cold-rebuild proof is `verify` (§13.1).
- Versioning: changing one byte of a vocab CSV in a tmp copy changes `pipeline_version` and `dataset_version`.
- Import builder: `on conflict … do update` lists every non-key column except the excluded ones (§16); a fixture with a changed `canonical_key` leaves the old medicine with `is_active_in_dataset=false` in the generated SQL's post-update.
- History (`test_resolve.py`): JA equal-MRP pair → single + probable_duplicate; JA different-MRP pair → both conflicting; retail group with an older probable duplicate passes the §13 history check; a ceiling row with null `price_unit` (per_unit) is ungroupable → `single`, `history_group_key` null, counted in `history_ungroupable_unit_unresolved`, never grouped with a PSD row of the same canonical key.
- Content hash (`test_export_sql.py`): two exports of identical staged data with different `RUN_TS` → equal `sql_content_hash`, different raw `sha256`; the SQL contains no `created_at`/`updated_at`; a raw text value containing `'2024-01-01T00:00:00+00:00'::timestamptz` as data (escaped inside an E-string) is not matched by `TS_LITERAL`, and the match-count assertion holds; a deliberately unnormalized timestamp format makes export-sql fail.
- Stale child rows (`test_export_sql.py`): an import for a medicine whose component count drops from 3 to 2 contains the `medicine_ingredients` delete with exactly the 2 current ids in its array; link ids equal `uuid5(link|…)` and are identical across two builds; no `delete` statement targets `data_sources`, `source_records`, `medicines`, `medicine_products` or `medicine_prices` (AST check).
- Promote / manifest (`test_promote.py`, tmp dir): promote writes `manifest.json` last (mocked `atomic_write` records the order); a simulated failure on the 5th file leaves no `manifest.json` and `verify_processed` raises `processed_incomplete`; a byte flipped in a promoted CSV → `processed_incomplete`; a failing export-sql or validate leaves `processed/` byte-identical.
- Partial ingest (`test_checkpoint.py`, `test_run_cli.py`): `--max-seconds 0` → exit 3, no assembly, sidecar unchanged; `pipeline` stops after an ingest exit 3 and does not run normalize (asserted from the log/progress file); `--pages 1-3 --sources a,b` → exit 2; normalize with a sidecar whose `extractor_version`/`file_sha256`/`csv_sha256` differs, or with `pending > 0` → exit 2 `intermediate_stale`.
- PSD compact forms (`test_normalize_dosage_form.py`): the five §4.1 compact-fallback cases; the fallback never fires for non-PSD sources.
- Alias per component (`test_overlap.py`): `ACICLOVIR+X` → `ACYCLOVIR+X`; an alias string embedded in a longer compact component is unchanged.
- PSD roles (`test_overlap.py`): the §11 role-mapping cases, plus validation invariants a–d failing on crafted violating fixtures.
- Product identity (`test_resolve.py`): one retail brand × manufacturer under three SOs → 3 listings, 1 `product_identity_key`, prices in one history group; two listings differing only in unresolved Units text → 2 keys.
- Data-quality report (`test_report_schema.py`): a synthetic source with one record per bucket satisfies the §13.3 invariant; a record dropped from every bucket fails it; an unmapped reason code fails validation.
- Raw-field mapping: retail/JA price rows with non-null `raw_formulation` fail validation; schema AST test finds the §5.6 CHECK.
- Gate 12 denylist: `equivalent_of` passes (allow-listed, and `equivalent` alone is not a banned token); `substitute_for`, `equivalent_to` and `recommended_brand` fail; `substituted` text inside a free-text rationale value is not scanned (only names and controlled vocab values are).
- Validation derives counts: a fixture source with `page_count=3` and serials 1–5 passes without literals; serials 1,2,4 fail.
- Versioning: CRLF copy of the tree → same `pipeline_version`.
- `import.mjs` and `run.mjs` (`medicine-data/tests/node/*.test.mjs`, run by `node --test medicine-data/tests/node/` as part of `medicine:test` and of Gate 10): `--dry-run` with `DATABASE_URL` unset prints `target: (not configured)` and exits 0; a manifest/sha mismatch exits 1; `--apply` without `--confirm-remote-import` exits 1 without connecting (connect is stubbed).
- Interpreter resolution (`run.mjs`, stubbed spawn): candidate order and the 3.12 version assert.

## 18. Anti-hang execution rules (mandatory for the implementer)
- Never run interactive commands; pip always `--no-input --disable-pip-version-check`; pytest `-q` without `--pdb`.
- Every shell command gets an explicit timeout. Long work (venv install, full retail extraction, OCR) runs as a background process writing to `medicine-data/logs/*.log`; the agent polls the log instead of blocking.
- OCR runs in chunks (`--pages 1-10 --max-seconds 300`, then 11-20, …); each chunk is resumable from the per-page cache. If a command exceeds its timeout, kill it and continue with a smaller chunk — progress is never lost.
- Do not rely on `%ERRORLEVEL%` echo chains in cmd; write status to a file/log and read it. Partial ingest (exit 3) shows up as `pending > 0` in `<source>_progress.json`: re-issue the same command. A stopped `pipeline` prints "resume with the same command".
- Emit an `info` progress message after each milestone: venv ready, extractors done per source, normalization done, overlap done, validation passed, tests passed, verify (Gates 10/11) done.
- `verify` (≈5 min cold) and the optional `--with-db` setup run in the background with logs, polled via their progress/log files (15 s timeout per poll).

## 19. Implementation sequence (next step)
1. Recreate venv, write `requirements.txt`, `.gitignore` additions, npm scripts, `scripts/medicine/run.mjs`.
2. `config.py`, `io_utils.py`, `hashing.py`, `checkpoint.py`, `ids.py`, `log.py`; manifest.
3. Normalizers + vocab CSVs + unit tests (drive from the sampled strings in §17).
4. Extractors: JA → ceiling → retail (background) → PSD OCR (background chunks) + extraction tests.
5. normalize stage (with sidecar check) → overlap (candidate dispositions, R1–R4, `psd_role`, final dispositions) → resolve (unit completion, duplicates, history, `product_identity_key`) → build to staging → export-sql to `.staging/import/` → validate (incl. SQL and §13.3 invariant) → promote (manifest last); reports.
6. Migration 021 + `import.mjs --dry-run` + schema/export/promote tests. export-sql is needed by step 5's `build`. It may be implemented in step 5 and tested here.
7. Full `npm run medicine:pipeline` (ends with `verify`: pytest junit + cold rebuild for Gates 10/11, §13.1); final report (`reports/final_report.md`) with the 13 items of §50 using measured numbers only.
Do-not-touch: no edits to migrations 001–020, `src/**`, `tests/security/**`, `.env*`; `package.json` and `.gitignore` additive only; no git staging/commits; no worktree; raw files never modified/moved.

## 20. Known risks and limitations (to be confirmed in the final report)
- Ceiling `1 M` units (202 rows) are resolvable only through PSD corroboration; any not matched stay `unspecified` and queued.
- OCR spacing loss means PSD display text depends on ceiling-lexicon reconstruction; PSD-only formulations without a lexicon match keep compact text (queued).
- Salt-vs-base mass differences are not converted; `canonical_key` uses base names with stated strengths, `strict_key` keeps salts — Phase 2 must choose consciously.
- Retail units like `Injection`/`Suspension` give no quantity; those prices are `unspecified` and not unit-comparable.
- Company names are normalized conservatively; legal-form variants of the same company stay separate.
- The import `--apply` path against Supabase is untested in Phase 1. Migration + import SQL are verified by AST assertions (mandatory) and, if `pgserver` starts, by a local throwaway apply with role checks (optional; reported as run or skipped with reason).
- `history_status` is per source-file version; cross-version "current" filtering relies on `data_sources.is_current`.

## 21. Deviations from §17 (summary)
1. `medicine_prices.medicine_id` required, `product_id` optional — ceiling/PSD prices are formulation references, not products.
2. Provenance (source_record_id, page, row, printed serial, SO, date, dataset_version/last_dataset_version) and per-record raw fields (strict_key, raw_composition, raw_mrp, raw_formulation, raw_dosage_strength) plus `needs_review`/`review_reasons` denormalized onto products/prices so provenance, raw text and review state are answerable without exposing private `source_records`.
3. `data_sources` is per file version (sha256, size, pages, dataset_version, `source_role text[]` set from the measured PSD rules, is_current, document_date basis).
4. `source_records` gains raw_text, record_hash, parsed_record, review_reasons, duplicate status/link, extraction method, OCR confidence, printed serial; unique locator.
5. `medicines` gains canonical/strict keys, release_type, route, dosage_form_detail, subcategory, ingredient_count/is_combination, search fields, needs_review; non-medicine items are rows with a category.
6. `medicine_ingredients` gains base/salt split, is_active, range max, denominator/concentration, component release_type, equivalence text, raw strength.
7. `medicine_products` gains drug_code, brand basis, raw+normalized+key company columns, pack container, group name, category, search_brand; no separate companies table (backlogged).
8. `medicine_prices` gains unit quantity, pack contents, normalized_unit_price, raw texts, unit-completion flags, price_status, history_status, nlem_version, order_refs.
9. New `ingredient_aliases` (curated, public-to-authenticated) and `source_record_links` (private evidence).
10. Vocabularies as `text` + `CHECK`, not enums; deterministic UUIDv5 IDs.
11. `raw/` holds a hash manifest instead of file copies.
12. Dosage-form vocabulary extended with forms present in the data — the final 38-value list in §4.1 (lozenge incl. ceiling pastilles, chewing_gum for ceiling `gum`, pessary, kit, vaccine, infusion, oral_strip, medical_gas, …).
13. Canonical mass unit is mg (1 g → 1000 mg) rather than spec §11's display example `1000 mg → 1 g`, so keys are unit-stable; display may still render g; `raw_strength` kept.
14. Raw text stored NUL-safe in the DB (U+0000 → U+2400, reversible, flagged by `source_records.raw_record_encoding`), because Postgres text/jsonb cannot hold U+0000; intermediate files keep NUL verbatim.
15. `medicines.strict_key` renamed `representative_strict_key`; `medicines` gains `review_reasons`, `last_dataset_version`, `is_active_in_dataset` (soft retirement instead of delete on re-import).
16. `medicine_products.product_identity_key` and `medicine_prices.history_group_key` (§5.5a, §9). A product listing is one source row, and a product is a stable identity across SOs. §17 does not distinguish the two, but §18/§46 need the distinction.
17. `medicine_prices.raw_formulation`/`raw_dosage_strength` are ceiling/PSD-only. Retail/JA raw names and compositions live on `medicine_products` (§5.7a mapping to spec §2/§4 field names).
18. Import deletes stale **derived** child rows (`medicine_ingredients`, `source_record_links`, `ingredient_aliases`) inside its transaction. Source, curated and price rows are never deleted (§16).

## 22. Coverage of spec §48
1 source characteristics → §1 · 2 extraction → §3 (checkpoint/resume §3.5) · 3 normalization → §4 · 4 schema → §5, §15, §21 · 5 duplicates → §8 · 6 history → §9 · 7 provenance → §10, §5.6 · 8 price model → §6 · 9 combinations → §7 · 10 PSD overlap → §11 (OCR QC §12) · 11 validation → §13 (Gates 10/11 via `verify`, §13.1) · 12 tests → §17 (migration checks §15.1).

## 23. Final report (§46, §50) — where each number comes from
`stages/report.py` writes `reports/final_report.md` only from the JSON reports, after the §2.3a manifest check. Every number is read from a file; nothing is typed by hand. If a value is missing, the report prints `NOT MEASURED` and Gate 1/9 fails. Per-source §31 numbers (rows/pages processed, extracted, accepted, rejected, review, duplicates, missing values, OCR/normalization/price/date/company issues) come only from `normalization_report.json.sources.<code>` (§13.3), and each source section opens with that block. "Unique products" = `count(distinct product_identity_key)` (§5.5a), printed next to "product listings" (row count). The PSD section prints `source_role`, `rule_fired` and the candidate vs final disposition counts (§11).
- Source A (`ingestion_report.json.jan_aushadhi` + `normalization_report.json`): rows found / processed, unique drug codes, unique normalized names, duplicate-name analysis (the 5 measured repeats, conflicts), group counts (raw and case-unified), product_category counts, zero-MRP count.
- Source B: pages processed (37/37), records extracted / validated, price units by basis/unit (incl. truncated, completed by method, unresolved), SO numbers × dates, NLEM versions.
- Source C: pages processed (595/595), records extracted, distinct manufacturer / marketing keys (raw vs normalized), SO date histogram by year, price records by basis, withdrawn, column-shift and review counts by reason.
- Source D: pages processed (62/62), records extracted vs last printed serial, `ocr_quality` (§12), the overlap statistics and dispositions (§11), unique PSD-only records by SO/date, conflicts, fired rules and recommendation, and whether the hypothesis was confirmed.
- Combined (`validation_report.json` + processed CSV counts): unique canonical medicines (by category), unique base ingredients, unique formulations (= canonical_keys with category medicine), unique products (distinct `product_identity_key`) and product listings, price rows by type and history_status, `source_record_links` by type, unresolved/review records by source and reason, and `quality_gates.json` (12 gates, pass/fail with evidence).
- The §50 items 1–13 follow: implemented files (from the git working-tree status, read-only), commands, tests run/passed/failed (pytest `--junitxml` summary), known limitations (§20 entries confirmed or refuted with numbers), and the recommended next step.

## 24. Revision notes (tightening pass, before design review)
- §3.4: PSD header-detection fallback; deterministic `ocr_clean` derived text (letter↔digit spacing, NFKC), with raw OCR preserved.
- §3.5: checkpoint/resume hardened for 595 pages. `extractor_version` is derived from a code hash, so stale checkpoints are invalidated automatically. Corrupt checkpoints are re-extracted. A single-writer lock file with stale-PID recovery is added, plus a polled progress JSON, a periodic MuPDF store shrink, and defined assembly behaviour for failed or pending pages. Exact background commands for cmd are given.
- §11: overlap matching rewritten as seven deterministic one-to-one passes. This fixes the earlier inconsistency where blocking on formulation made formulation near-matches impossible. Each PSD record gets one disposition, and PSD-only rows on the current SO date now have defined handling (`loaded_supplementary`, review). Decision rules R1–R4 now have numeric thresholds, including when PSD would be primary, and a working hypothesis is stated separately from the computed result.
- §12: spec §23 suspicious-pattern detectors are now concrete. The new `ocr_field_accuracy` metric is measured against the ceiling text layer. Blocking and non-blocking OCR reasons are enumerated.
- §5.1: `source_role` changed to a constrained `text[]`, because PSD can legitimately hold several roles.
- §4.4: execution order made explicit (overlap → resolve).
- §13: ambiguous "error/warning" check split; PSD disposition reconciliation check added.
- §17: overlap, OCR-check and checkpoint tests added.
- §23: final-report sourcing for §46/§50.
(The stale-PID lock described above is superseded by the OS-held lock, §25 finding 19.)

## 25. Responses to design review (design-review.json, CHANGES_REQUESTED: 4 HIGH, 16 MEDIUM, 10 NIT)
All 30 findings are addressed in the plan; none are backlogged or rejected.

| # | Sev | Response (where) |
|---|---|---|
| 1 | HIGH | Addressed. New §3.1a `find_header_row` (de-spaced, lowercased content match over `table.extract()`) + `column_ranges` from that row; `Table.header` never used; expected lists for both PDFs; page-1 index = 1 tests; validation check added (§13). |
| 2 | HIGH | Addressed. `db_safe_text`/`db_safe_json` (U+0000 → U+2400, reversibility asserted) in §5 preamble; `source_records.raw_record_encoding`; `record_hash` over verbatim values; export-sql + validation + unit tests assert no NUL / `\u0000` (§13, §14.1, §16, §17). |
| 3 | HIGH | Addressed. §3.4 step 6 rewritten: confirmed jumps accepted and recorded as blocking `serial_gap` + per-serial `row_missing`; no renumbering; last page-62 serial must be OCR-read (`last_serial_unverified`); per-page consistency check; R1 fails on any gap; synthetic tests. |
| 4 | HIGH | Addressed. R4 now requires R1, `ceiling_coverage ≥ 0.95` and current-SO PSD-only rows > 5% of ceiling; co-primary roles; true/false unit tests (§11). |
| 5 | MED | Addressed. One canonical order stated in §2.3 and used in §0, §19 (`… overlap → resolve …`); `build` redefined. |
| 6 | MED | Addressed. Policies on the 6 tables only; view gets revoke + `grant select to authenticated`, no policy (§15). |
| 7 | MED | Addressed. §15.1(a) mandatory pglast-AST RLS/grant/view/CHECK assertions; §15.1(b) optional `pgserver==0.1.4` real apply with anon/authenticated role tests, skipped-with-reason if unavailable. |
| 8 | MED | Addressed. `is null or … in (…)` for `brand_name_basis`, `document_date_basis` and every nullable CHECK; AST lint rejects NULL in IN lists (§5, §15.1). |
| 9 | MED | Addressed. `on conflict (id) do update` with defined exclusions; `last_dataset_version` on medicines/products/prices; `is_active_in_dataset` soft retirement; version semantics in §10/§16. |
| 10 | MED | Addressed. `PIPELINE_VERSION` derived from SEMVER + hash of `pipeline/**/*.py` and `vocab/*.csv`; stored in manifest and `data_sources.pipeline_version` (§10, §5.1); test added. |
| 11 | MED | Addressed. `needs_review` + `review_reasons` on products and prices, exposed in the view; `medicines.needs_review` = own ∨ bool_or (§5.3, §5.5, §5.6, §5.8, §13.2). |
| 12 | MED | Addressed. Per-record `strict_key`, `raw_composition`, `raw_mrp` on products; `strict_key`, `raw_formulation`, `raw_dosage_strength` on prices; `medicines.representative_strict_key`; all in the view. |
| 13 | MED | Addressed. `source_serial text not null` on products/prices/view; citation format defined (§5.6); test now "S.No 13 (table row 5)" asserting both (§17). |
| 14 | MED | Addressed. Three-branch view SQL with explicit column lists (§5.8); Python mirrors it; row-level `(price_id, product_id, medicine_id)` multiset parity. |
| 15 | MED | Addressed. §9 JA identity rule, status precedence, `probable_duplicate` excluded from the history check, per-version scope + `is_current` in view; §13 check updated; tests. |
| 16 | MED | Addressed. `extract_brand_name` rules and retail dosage-form evidence precedence with `dosage_form_conflict`/`dosage_form_missing` (§4.2). |
| 17 | MED | Addressed. `ocr_field_accuracy` over 1:1 blocks only, with `ocr_field_accuracy_pairs`; SO accuracy measured on a separate block key; R1 fails closed if pairs < 100 (§11, §12). |
| 18 | MED | Addressed. New `verify` stage (§13.1): junit parse (no failures, no skipped e2e), cold rebuild of text sources + PSD from box cache, cold re-OCR of pages 1/31/62, hashes exclude all `*_at` columns (§10). |
| 19 | MED | Addressed. OS-held lock via `msvcrt.locking`/`fcntl.flock`; no PID liveness check; tests for second-process denial and release after hard kill (§3.5, §17). |
| 20 | MED | Addressed. Alpha-run tokenization, new "both in lexicon → space" rule ahead of the lowercase rule, with the reviewer's test cases (§4.1). |
| 21 | NIT | Addressed. Wording now "deliberately unlike migration 001's enums" (§5). |
| 22 | NIT | Addressed. mg canonicalization stated in §4.1 and listed as deviation 13 (§21). |
| 23 | NIT | Addressed. One 38-value vocabulary (`chewing_gum`, `lozenge` absorbing pastilles) in §4.1; CSV ↔ CHECK equality test; §21 item 12 aligned. |
| 24 | NIT | Addressed. `atomic_write` retries `os.replace` 5× with backoff; progress-file failure is WARNING only (§3.5, §17). |
| 25 | NIT | Addressed. `ingest` prints extraction lines; `build` prints the full §44 three-line block (§3.5). |
| 26 | NIT | Addressed. `document_date` basis per source (ceiling footer, retail/PSD `creationDate`, else null → run date as upper bound) (§4.1, §5.1). |
| 27 | NIT | Addressed. Parser version is recorded after install, not claimed; schema test fails if PG ≥ 15 syntax does not parse; `requirements.lock` with hashes generated by setup (§2.2). |
| 28 | NIT | Addressed. `ingredient_count` = active components only (§5.3). |
| 29 | NIT | Addressed. `ds.is_current` and `ds.source_role` in the view (§5.8). |
| 30 | NIT | Addressed. `pytest-timeout==2.4.0` (resolution verified via pip dry-run in this revision) and `pytest.ini` `timeout = 300` (§2.2). |

## 26. Responses to design review round 3 (design-review.json, CHANGES_REQUESTED: 1 HIGH, 8 MEDIUM, 12 NIT) — FINAL
All 21 findings are resolved in the plan body. None are backlogged or rejected. The plan is **FINAL**. The "Implementation must" column is the checklist the implementation reviewer verifies against the code.

| # | Sev | Resolved in | Implementation must |
|---|---|---|---|
| 1 | HIGH | §10 (run timestamp, content hashes, `sql_content_hash`), §13.1(b), §16, §14.1, §17 | Use one `RUN_TS` per process for all `*_at` values. In `export_sql.py`, emit timestamps only as `'<ISO-8601>'::timestamptz` in `*_at` columns and never emit `medicines.created_at`/`updated_at`. Keep the SQL header free of timestamps. Implement `TS_LITERAL`/`sql_content_hash` exactly as in §10 and fail export-sql if the match count ≠ the emitted timestamp count. `manifest.outputs[]` carries both `sha256` (raw) and `sha256_content` (CSV: `*_at`-excluded; SQL: `sql_content_hash`). `verify` compares only `sha256_content`. Test: two exports at different `RUN_TS` → equal `sql_content_hash`, different `sha256`. |
| 2 | MED | §11 (two-step dispositions, outcome→role table, invariants a–d), §5.1, §13 table, §13.2, §17 | Implement candidate → final dispositions. `loaded_supplementary` requires R4, else `review_only` with `psd_only_current_so`. `loaded_historical` requires R3 (and R1), else `review_only` with `psd_only_not_loaded`. Implement a single `psd_role()` returning `{provenance_only}` for R1-fired or no-rule-fired, else the sorted union. The role is never empty. Add validation checks a–d. Write tests for the empty-set → `provenance_only`, R1 → `provenance_only` and R4-not-fired demotion cases. |
| 3 | MED | §0, §2 layout, §2.3 (canonical order, stage list), new §2.3a (promote + commit marker + consumer check), §13, §13.1, §14.1, §16, §19 | Run the order `build(.staging) → export-sql(.staging/import/) → validate(.staging) → promote → report → verify`. Promote: rename `manifest.json`→`manifest.prev.json`, `atomic_write` each file in the fixed order, write `manifest.json` last, then remove staging. Implement `verify_processed()` (Python) and the same check in `import.mjs`, used by validate-standalone, report, verify, import, e2e and the db test. On failure → `processed_incomplete`, exit 1. A failing export-sql or validate leaves `processed/` untouched (test). |
| 4 | MED | §2.3, §3.5 (exit 3, sidecar, normalize check, background instructions), §14.1, §18, §17 | `ingest` exits 3 when any requested source still has pending pages. `run.mjs` propagates it. `pipeline` stops on non-zero ingest and prints the resume hint. Assembly writes `<source>_raw.meta.json` after the CSV. `normalize` exits 2 `intermediate_stale` unless file_sha256, extractor_version and csv_sha256 match and `pending == 0`. `pipeline --max-seconds` is forwarded to ingest only. Tests for each. |
| 5 | MED | §4.1 `normalize_dosage_form` (PSD compact fallback), §3.4 step 5, §11 overlap report count, §13.2, §17 | Implement the greedy full-consumption segmentation of the compact leading run against compact release, detail and form patterns, PSD only and only when the worded patterns fail. Set flag `dosage_form_from_compact` (non-blocking). On failure → `other` + `spacing_unresolved`. `normalize_strength` tokenizes on `/`. The five listed tests must pass (`POWDERFORINJECTION1000000`, `ORALLIQUID250MG/5ML`, `MODIFIEDRELEASETABLET500MG`, `TABLET300MG`, `ACETAZOLAMIDESYSTEMIC`). |
| 6 | MED | §5 id list (uuid5 link key, no uuid4), §5.7 (link unique triple + direction), §16 (stale derived-row deletes, never-delete list), §15.1(a), §13 table, §17 | Add the uuid5 link id, the unique `(source_record_id, linked_source_record_id, link_type)` constraint and the fixed link direction. Inside the import transaction after the upserts, emit exactly the three deletes in §16 (`medicine_ingredients`, `source_record_links`, `ingredient_aliases`) with sorted id arrays. There are no deletes on data_sources/source_records/medicines/products/prices (AST test). Test the 3→2 component drop. |
| 7 | MED | New §13.3 (schema, bucket definitions incl. `records_rejected`, precedence, invariant, `REASON_FAMILY`), §13 table, §23, §8, §17 | `build` writes `normalization_report.json.sources.<code>` with exactly the §13.3 keys. Buckets are exclusive and follow the stated precedence. Validation error if `rows_extracted ≠ accepted + review + validation_only + rejected + duplicates.exact`, or if any reason code is unmapped. `report.py` reads per-source §31/§46 numbers only from these keys. |
| 8 | MED | §5.5 column comments, §5.6 (`raw_formulation` ceiling/PSD only + CHECK), new §5.7a mapping table, §5.8 view, §13 table, §15.1(a), §21 item 17 | Never populate `medicine_prices.raw_formulation`/`raw_dosage_strength` for retail/JA. Add the DB CHECK and the validation check. The retail Medicines cell goes to `medicine_products.raw_product_name` and the retail Formulations cell to `raw_composition`, with the stated column comments in 021. |
| 9 | MED | New §5.5a (`product_identity_key`), §5.5 column, §5.6 `history_group_key`, §8, §9 (history reuses the key), §5.8 view, §15 index, §13 table, §23, §21 item 16, §17 | Implement `build_product_identity_key` (retail and JA rules incl. the `raw:` fallback) in one function used for both products and retail/JA history grouping. Store `medicine_products.product_identity_key` (not null, indexed, in the view) and `medicine_prices.history_group_key`. The final report shows unique products = distinct keys plus product listings = row count. |
| 10 | NIT | §4.5 | Non-medicine `dosage_form`: medical_device→device, surgical_consumable→consumable, otherwise the recognized form or `other`. |
| 11 | NIT | §13 preamble and table rows | Validation derives page counts from the raw manifest `page_count` and serial continuity from `1..max(serial) == count`. Literal 37/595/62 and 2439/908/3111 appear only in e2e tests. |
| 12 | NIT | §10 code block, §3.5 `extractor_version` | Apply `.replace(b"\r\n", b"\n")` before hashing in both version hashes. Test with a CRLF tree copy. |
| 13 | NIT | §13 Gate 12 row, §17 | Token-exact denylist (+ `recommend*` prefix) over column names and controlled vocab values, with `equivalent_of` allow-listed. Tests as listed. |
| 14 | NIT | §15 (DO-block guard), §15.1(a) | Place the guard DO block before the trgm indexes. AST test: guard precedes the first `gin_trgm_ops` index and there are 0 `CREATE FUNCTION`. |
| 15 | NIT | §2.2, §2.3, §17 | `run.mjs setup` follows the resolution chain `MEDICINE_PYTHON` → `py -3.12` → `python3.12` → `%LOCALAPPDATA%\Programs\Python\Python312\python.exe`, asserts version 3.12, prints the choice, and exits 2 if none qualifies. |
| 16 | NIT | §2.3, §14.1, §17 | `--pages` with ≠ 1 source → exit 2 with the stated message. `pipeline` rejects `--pages`. |
| 17 | NIT | §2.1 | Implement raw manifest `versions[]` with a `current` flag, append-only. Record the run-start entry in `ingestion_report.json`. Validation compares against that entry. |
| 18 | NIT | §5.7a | The JA spec fields are mapped exactly as in the table (`raw_unit_size`→`raw_pack_description`, `source_serial_number`→`source_serial`, …). Column comments in 021 cite the spec names. |
| 19 | NIT | §11 `alias_formulation`, §17 | Apply aliases per component by whole-component equality on compact text, never by substring. Test with an embedded alias. |
| 20 | NIT | §16, §14.1, §17 | `--dry-run` works without `DATABASE_URL` (`target: (not configured)`, exit 0). `--apply` sends the file as-is with no outer transaction, runs `set statement_timeout = '15min'` first, and issues `rollback` on error. Node tests under `medicine-data/tests/node/` are part of Gate 10. |
| 21 | NIT | §9 (ungroupable rule, conditional Adrenaline example), §13 warning row, §13.2, §17 | A null ceiling `price_unit` (non-per_pack) or a retail `raw:` unit part makes the row ungroupable: `history_group_key` null, `single`, counted as `history_ungroupable_unit_unresolved`, queued non-blocking. The e2e test asserts the data-produced Adrenaline outcome with its reason, not the example unconditionally. |

Constraints unchanged by this revision: Windows/cmd, in-place work (no worktree), no git commits, `package.json`/`.gitignore` additive only, migrations 001–020 untouched, RLS not weakened (021 only adds RLS-enabled tables, revoke-all + select-to-authenticated on 6 tables, nothing on `source_records`/`source_record_links`), no remote migration apply or import (dry-run only), no UI, recommendation engine, clinical equivalence, LLM parser or web scraping.

