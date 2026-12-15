# Phase 1 medicine data — final report

dataset_version `p1-372bb7d5e171` · pipeline_version `1.0.0+1937928a6e`.
Every number below is read from the generated reports/CSVs; nothing is typed by hand.

## Source A — Jan Aushadhi
- pages_total: None
- pages_processed: None
- rows_extracted: 2439
- records_accepted: 1632
- records_review_loaded: 797
- records_review_only: 10
- records_review: 807
- records_validation_only: 0
- records_rejected: 0
- duplicates: {"exact": 0, "probable": 0}
- missing_values: {"Drug Code": 0, "Generic Name": 0, "Group Name": 0, "MRP": 0, "Sr No": 0, "Unit Size": 0}
- ocr_issues: {}
- normalization_issues: {"alias_applied": 34, "category_unknown": 4, "combination_pack": 6, "denominator_distributed": 135, "dosage_form_unknown": 35, "implicit_quantity_1": 93, "no_active_ingredient": 10, "pack_unparsed": 40, "strength_count_mismatch": 30, "strength_unparsed": 149, "strength_without_name": 40}
- price_parsing_issues: {"zero_mrp": 344}
- date_parsing_issues: {}
- company_parsing_issues: {}
- history_ungroupable_unit_unresolved: 0
- unique drug codes: 2439; unique normalized names: 2428
- unique products (distinct product_identity_key): 2425; product listings: 2429
- repeated Generic Names: {"Elastic Net Fixator Bandage": 4, "L-Ornithine L-Aspartate 150mg and Pancreatin 100mg Tablets": 2, "Lactulose Solution IP 10g per 15ml": 2, "Povidone Iodine Ointment 5% w/w": 2, "Silver Sulphadiazine 1% w/w, Chlorhexidine Gluconate 0.2% w/w, Allantoin 0.1% w/w, Aloe vera 15% w/w Cream": 2}
- group names raw / case-unified: 68 / 62
- product_category: {"medical_device": 145, "medicine": 2070, "other": 48, "surgical_consumable": 172, "unknown": 4}
- zero-MRP rows (product kept, no price row): 344

## Source B — NPPA Ceiling
- pages_total: 37
- pages_processed: 37
- rows_extracted: 908
- records_accepted: 327
- records_review_loaded: 580
- records_review_only: 0
- records_review: 580
- records_validation_only: 0
- records_rejected: 0
- duplicates: {"exact": 1, "probable": 1}
- missing_values: {"Ceiling Price (Excluding Taxes) (Rs.)(Per Unit)": 0, "Dosage & Strength": 0, "Formulation": 0, "NLEM Version": 0, "SL No": 0, "SO Date": 0, "SO Number": 0}
- ocr_issues: {}
- normalization_issues: {"alias_applied": 10, "category_unknown": 3, "combination_pack": 4, "dosage_form_unknown": 1, "implicit_quantity_1": 26, "psd_conflict": 3, "strength_count_mismatch": 9, "strength_unparsed": 5, "unit_inherited": 2}
- price_parsing_issues: {"price_unit_completed": 475, "price_unit_truncated_unresolved": 21, "price_unit_unspecified": 26}
- date_parsing_issues: {"so_garbage_stripped": 1}
- company_parsing_issues: {}
- history_ungroupable_unit_unresolved: 46
- price basis: {"per_pack": 66, "per_unit": 795, "unspecified": 47}; price units: {"None": 47, "capsule": 86, "cu_m": 2, "device": 2, "dose": 17, "g": 34, "lozenge": 4, "ml": 213, "pack": 66, "pessary": 1, "suppository": 5, "tablet": 348, "vial": 83}
- clipped unit cells: 496; completion source: {"None": 21, "pharma_sahi_daam": 210, "prefix_vocab": 17, "prefix_vocab+pharma_sahi_daam": 248}; still unresolved: 21
- SO x date: {"1547(E) 2024-03-26": 728, "1548(E) 2024-03-26": 169, "1549(E) 2024-03-26": 6, "1550(E) 2024-03-26": 3, "1551(E) 2024-03-26": 2}
- NLEM versions: {"2011": 6, "2015": 171, "2022": 731}

## Source C — NPPA Retail (notified prices as of SO date; not current prices)
- pages_total: 595
- pages_processed: 595
- rows_extracted: 3111
- records_accepted: 899
- records_review_loaded: 2199
- records_review_only: 11
- records_review: 2210
- records_validation_only: 0
- records_rejected: 0
- duplicates: {"exact": 2, "probable": 0}
- missing_values: {"Formulations": 0, "Manufacturer Name": 0, "Marketing Company": 0, "Medicines": 0, "Retail Prices (Rs.) (Exclusive Local Taxes/GST)": 0, "S.No": 0, "SO Date": 6, "SO NO": 0, "Units": 0}
- ocr_issues: {}
- normalization_issues: {"alias_applied": 254, "category_unknown": 2, "column_shift_suspected": 7, "combination_pack": 8, "denominator_distributed": 8, "dosage_form_conflict": 54, "dosage_form_unknown": 39, "implicit_quantity_1": 337, "pdf_text_overflow": 20, "strength_count_mismatch": 30, "strength_unparsed": 3, "strength_without_name": 33}
- price_parsing_issues: {"price_embedded_unit": 7, "price_unit_unspecified": 219, "price_withdrawn": 2}
- date_parsing_issues: {"date_missing": 10, "so_date_count_mismatch": 12, "so_garbage_stripped": 6, "so_paren_repaired": 3, "unparseable_date": 4}
- company_parsing_issues: {"company_line_rejoined": 1805}
- history_ungroupable_unit_unresolved: 212
- manufacturers raw / keys: 708 / 464; marketing raw / keys: 541 / 304
- SO date by year: {"2013": 24, "2014": 110, "2015": 109, "2016": 192, "2017": 119, "2018": 355, "2019": 271, "2020": 273, "2021": 334, "2022": 399, "2023": 412, "2024": 503, "none": 10}
- price basis: {"per_pack": 70, "per_unit": 2822, "unspecified": 219}; withdrawn: 2; column-shift rows: 7
- unique products: 3082; listings: 3098

## Source D — Pharma Sahi Daam (OCR)
- pages_total: 62
- pages_processed: 62
- rows_extracted: 1042
- records_accepted: 84
- records_review_loaded: 90
- records_review_only: 117
- records_review: 207
- records_validation_only: 751
- records_rejected: 0
- duplicates: {"exact": 0, "probable": 0}
- missing_values: {"Ceiling Price": 0, "Dosage Form & Strength": 0, "Formulation": 1, "S.No.": 6, "SO Date": 0, "SO Number": 0}
- ocr_issues: {"dosage_form_from_compact": 148, "low_confidence": 37, "ocr_text_reconstructed": 151, "serial_low_confidence": 4, "serial_not_detected": 6, "serial_ocr_mismatch": 8, "spacing_unresolved": 71, "suspicious_chars_blocking": 14}
- normalization_issues: {"alias_applied": 10, "category_unknown": 32, "combination_pack": 5, "dosage_form_unknown": 16, "implicit_quantity_1": 35, "no_active_ingredient": 1, "psd_conflict": 3, "psd_near_match": 82, "psd_only_current_so": 28, "strength_count_mismatch": 14, "strength_unparsed": 16, "unit_inherited": 2}
- price_parsing_issues: {"price_unit_completed": 12, "price_unit_truncated_unresolved": 8, "price_unit_unspecified": 41}
- date_parsing_issues: {}
- company_parsing_issues: {}
- history_ungroupable_unit_unresolved: 2
- OCR box confidence: min 0.5047, p5 0.91, median 0.9911, mean 0.9756; boxes below 0.85: 107 of 9523
- engine: {"engine": "rapidocr-onnxruntime", "engine_version": "1.4.4", "model_files_sha256": "728f6f38fdae5a98e97278f6f0420203f39d11f5d6495bbaf89b28c4a479ffbf", "onnxruntime_version": "1.30.0", "scale": 2}
- total PSD 1042 vs ceiling 908; exact 536; exact (truncated unit) 212; near {"P3_alias": 3, "P4_formulation_ocr": 47, "P5_strength_ocr": 35, "total": 85}; conflicting price 3; conflicting SO 0
- only in PSD: 206 by SO {"1213(E)": 62, "1485(E)": 1, "1499(E)": 101, "1503(E)": 2, "1504(E)": 1, "1505(E)": 1, "1547(E)": 15, "1548(E)": 4, "1553(E)": 2, "1554(E)": 2, "1555(E)": 1, "1556(E)": 1, "1557(E)": 1, "1573(E)": 2, "1574(E)": 1, "1687(E)": 1, "1834(E)": 1, "2286(E)": 1, "2289(E)": 1, "2290(E)": 1, "4663(E)": 2, "644(E)": 2}; by date {"2016-03-02": 2, "2016-05-09": 1, "2020-03-25": 62, "2022-03-30": 105, "2022-04-18": 1, "2023-03-31": 3, "2023-08-25": 1, "2023-10-25": 2, "2024-03-26": 26, "2024-06-14": 3}
- only in ceiling: 72 {"1547(E)": 31, "1548(E)": 41}
- ceiling coverage 0.8271; PSD coverage 0.7207; OCR field accuracy {"ocr_field_accuracy": 0.9899, "ocr_field_accuracy_pairs": 232, "per_field": {"price": {"compared": 232, "matched": 232}, "so_date": {"compared": 232, "matched": 232}, "strength_key": {"compared": 232, "matched": 225}}, "so_number_accuracy": 1.0, "so_number_accuracy_pairs": 167}
- ceiling units completed via PSD: 210
- candidate dispositions {"conflict": 3, "loaded_historical": 174, "loaded_supplementary": 28, "review_near": 82, "review_only": 4, "validation_only": 751}; final {"conflict": 3, "loaded_historical": 174, "review_near": 82, "review_only": 32, "validation_only": 751}
- rules fired: {"R1": "not_fired", "R2": "not_fired", "R3": "fired", "R4": "not_fired"}; source_role ['historical']
- **Recommendation: HISTORICAL SOURCE** (working hypothesis 'SECONDARY VALIDATION SOURCE + HISTORICAL SOURCE' NOT confirmed by the measured numbers)

## Combined
- unique canonical medicines: 4110 by category {"medical_device": 150, "medicine": 3743, "other": 41, "surgical_consumable": 167, "unknown": 9}
- unique base ingredients: 1654
- unique formulations (category medicine): 3743
- unique products: 5507; product listings: 5527
- price rows: 6268 by type/history {"jan_aushadhi_mrp:conflicting": 2, "jan_aushadhi_mrp:single": 2087, "nppa_ceiling_price:conflicting": 24, "nppa_ceiling_price:historical": 8, "nppa_ceiling_price:latest": 7, "nppa_ceiling_price:probable_duplicate": 1, "nppa_ceiling_price:single": 1041, "nppa_retail_price:conflicting": 20, "nppa_retail_price:historical": 3, "nppa_retail_price:latest": 3, "nppa_retail_price:single": 3072}
- source overlaps/links: {"conflicting_price": 4, "exact_duplicate": 3, "exact_overlap": 748, "historical_version": 11, "near_overlap": 85, "probable_duplicate": 1}
- review records by source: {"jan_aushadhi": 807, "nppa_ceiling": 580, "nppa_retail": 2210, "pharma_sahi_daam": 207}
- unresolved (kept only in source_records): {"jan_aushadhi": 10, "nppa_ceiling": 0, "nppa_retail": 11, "pharma_sahi_daam": 117}
- source records: 7500

## Quality gates
- Gate 1 All four sources processed: **pass**
- Gate 2 Every extracted record has source provenance: **pass**
- Gate 3 Raw source values preserved: **pass**
- Gate 4 Medicine names/formulations normalized: **pass**
- Gate 5 Multi-ingredient medicines represented structurally: **pass**
- Gate 6 Dosage forms and strengths normalized: **pass**
- Gate 7 Price types and price units distinguished: **pass**
- Gate 8 Historical records preserved: **pass**
- Gate 9 Pharma Sahi Daam overlap quantified: **pass**
- Gate 10 Validation tests pass: **pending_verify**
- Gate 11 Pipeline reproducible from raw files: **pending_verify**
- Gate 12 No unsupported medical equivalence assumptions: **pass**

Validation: 0 error checks failed, 0 warnings; 40/40 checks passed.

## Spec §36 — Paracetamol 650 mg end-to-end
- canonical_key `paracetamol|650|mg|tablet`
- identified as: ingredient=paracetamol strength=650 mg; form=tablet
- NPPA Ceiling: 1 price row(s); ₹2.01 per_unit/tablet, SO 1547(E) dated 2024-03-26, NLEM 2022, page 29 SL 710
- Jan Aushadhi: 1 product(s); drug code 511 'Paracetamol Tablets IP 650 mg', pack 15's, MRP 15.47
- NPPA Retail: 2 price row(s) on pages [25, 30]; SO dates 2015-03-25 .. 2015-07-13
- Pharma Sahi Daam: page 45 row 12 S.No 759, price text '2.01(1 Tablet)', disposition validation_only; exact_overlap of nppa_ceiling page 29 serial 710

## Limitations and Phase 2 handoff
- Pharma Sahi Daam price rows loaded as historical: 174; history_status {"conflicting": 4, "historical": 8, "latest": 3, "single": 159}; by SO date {"2016-03-02": 2, "2016-05-09": 1, "2020-03-25": 61, "2022-03-30": 103, "2022-04-18": 1, "2023-03-31": 3, "2023-08-25": 1, "2023-10-25": 2}. `single` only means the row has no partner in its history group (spec §9); it does NOT mean the price is the standing ceiling price. Phase 2 must filter ceiling prices on `source_role` / `source_code` and `source_date` (current = NPPA Ceiling list), not on `history_status`.
- NPPA Retail: 1805 of 3111 records carry the non-blocking `company_line_rejoined` flag (1285 have it as their only reason), so `needs_review` on retail-derived rows is dominated by it. Phase 2 can separate it via the `review_reasons` arrays (products / prices / source_records).
- Prices of different types (MRP / ceiling / retail) or bases are never compared in Phase 1.
- No clinical equivalence or substitution is stored; ingredient aliases come only from the curated file.
- `src/lib/database.types.ts` was not regenerated (Phase 2, after migration 021 is applied).
- Migration 021 and the import SQL were validated by pglast AST/parse checks only; nothing was applied to Supabase. A real-Postgres apply test (RLS lockout of `source_records`, view parity) is NOT implemented; run 021 plus the import against a real Postgres before `import.mjs --apply` is ever used.
- `processed/` is a versioned data output (spec §37 option A) and is not gitignored; promote keeps only the current dataset's import SQL in `processed/import/`.
