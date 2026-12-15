"""report stage: final_report.md built only from the JSON reports and processed CSVs (plan §23)."""
from __future__ import annotations

import json
from collections import Counter

from .. import config
from ..io_utils import ProcessedIncomplete, atomic_write, read_csv, read_json, verify_processed
from ..log import get_logger

log = get_logger("report")


def _g(d, *path, default="NOT MEASURED"):
    for p in path:
        if not isinstance(d, dict) or p not in d:
            return default
        d = d[p]
    return d


def _block(n: dict) -> list[str]:
    keys = ["pages_total", "pages_processed", "rows_extracted", "records_accepted", "records_review_loaded",
            "records_review_only", "records_review", "records_validation_only", "records_rejected", "duplicates",
            "missing_values", "ocr_issues", "normalization_issues", "price_parsing_issues", "date_parsing_issues",
            "company_parsing_issues", "history_ungroupable_unit_unresolved"]
    out = []
    for k in keys:
        v = n.get(k, "NOT MEASURED")
        if isinstance(v, dict):
            v = json.dumps(v, sort_keys=True)
        out.append(f"- {k}: {v}")
    return out


SPEC36_KEY = "paracetamol|650|mg|tablet"


def spec36_section(meds, ings, prods, prices, srs, links, ds) -> list[str]:
    """Spec §36: the Paracetamol 650 mg tablet outcome in all four sources, read from processed/ only.

    A source without a row under the exact canonical key is reported as not present (never fabricated)."""
    L = ["## Spec §36 — Paracetamol 650 mg end-to-end", f"- canonical_key `{SPEC36_KEY}`"]
    m = next((x for x in meds if x["canonical_key"] == SPEC36_KEY), None)
    if m is None:
        return L + ["- not present in the master dataset", ""]
    act = [i for i in ings if i["medicine_id"] == m["id"] and i["is_active"] == "true"]
    L.append("- identified as: " + " + ".join(f"ingredient={i['base_ingredient_name']} strength={i['strength_value']} "
                                              f"{i['strength_unit']}" for i in act) + f"; form={m['dosage_form']}")
    mp = [p for p in prices if p["medicine_id"] == m["id"]]
    ceil = [p for p in mp if ds[p["source_id"]] == "nppa_ceiling"]
    L.append(f"- NPPA Ceiling: {len(ceil)} price row(s)" + "".join(
        f"; ₹{p['price']} {p['price_basis']}/{p['price_unit']}, SO {p['source_order_number']} dated {p['source_date']}, "
        f"NLEM {p['nlem_version']}, page {p['source_page']} SL {p['source_serial']}" for p in ceil))
    ja = [p for p in prods if p["medicine_id"] == m["id"] and ds[p["source_id"]] == "jan_aushadhi"]
    L.append(f"- Jan Aushadhi: {len(ja)} product(s)" + "".join(
        f"; drug code {p['drug_code']} '{p['raw_product_name']}', pack {p['raw_pack_description']}, MRP {p['raw_mrp']}"
        for p in ja) if ja else "- Jan Aushadhi: not present under this key")
    rt = [p for p in mp if ds[p["source_id"]] == "nppa_retail"]
    if rt:
        dates = sorted(p["source_date"] for p in rt if p["source_date"])
        L.append(f"- NPPA Retail: {len(rt)} price row(s) on pages {sorted({int(p['source_page']) for p in rt})}; "
                 f"SO dates {dates[0] if dates else 'none'} .. {dates[-1] if dates else 'none'}")
    else:
        L.append("- NPPA Retail: not present under this key")
    by_id = {r["id"]: r for r in srs}
    psd = []
    for r in srs:
        if ds[r["source_id"]] != "pharma_sahi_daam":
            continue
        pr = json.loads(r["parsed_record"]) if r["parsed_record"] else {}
        if pr.get("canonical_key") == SPEC36_KEY:
            psd.append((r, pr))
    if not psd:
        L.append("- Pharma Sahi Daam: not present under this key")
    for r, pr in psd:
        lk = [x for x in links if x["source_record_id"] == r["id"]]
        desc = "; ".join(f"{x['link_type']} of {ds[by_id[x['linked_source_record_id']]['source_id']]} page "
                         f"{by_id[x['linked_source_record_id']]['source_page']} serial "
                         f"{by_id[x['linked_source_record_id']]['source_serial']}" for x in lk) or "no link"
        L.append(f"- Pharma Sahi Daam: page {r['source_page']} row {r['source_row']} S.No {r['source_serial']}, "
                 f"price text '{json.loads(r['raw_record']).get('Ceiling Price')}', disposition {pr.get('bucket')}; {desc}")
    return L + [""]


def run() -> int:
    try:
        manifest = verify_processed(config.PROCESSED)
    except ProcessedIncomplete as e:
        log.error("%s", e)
        return 1
    R = config.REPORTS
    ing = read_json(R / "ingestion_report.json")
    nrep = read_json(R / "normalization_report.json")
    val = read_json(R / "validation_report.json")
    ov = read_json(R / "pharma_sahi_daam_overlap.json")
    qg = read_json(R / "quality_gates.json")
    P = config.PROCESSED
    meds = read_csv(P / "medicines.csv")
    ings = read_csv(P / "medicine_ingredients.csv")
    prods = read_csv(P / "medicine_products.csv")
    prices = read_csv(P / "medicine_prices.csv")
    links = read_csv(P / "source_record_links.csv")
    srs = read_csv(P / "source_records.csv")
    ds = {d["id"]: d["source_code"] for d in read_csv(P / "data_sources.csv")}
    S = nrep["sources"]
    summ = nrep.get("summary", {})
    L = [f"# Phase 1 medicine data — final report", "",
         f"dataset_version `{manifest['dataset_version']}` · pipeline_version `{manifest['pipeline_version']}`.",
         "Every number below is read from the generated reports/CSVs; nothing is typed by hand.", ""]
    L += ["## Source A — Jan Aushadhi", *_block(S["jan_aushadhi"])]
    ja = summ.get("jan_aushadhi", {})
    L += [f"- unique drug codes: {_g(ja, 'unique_drug_codes')}; unique normalized names: {_g(ja, 'unique_normalized_names')}",
          f"- unique products (distinct product_identity_key): {_g(summ, 'combined', 'unique_products_by_source', 'jan_aushadhi')}"
          f"; product listings: {_g(summ, 'combined', 'product_listings_by_source', 'jan_aushadhi')}",
          f"- repeated Generic Names: {json.dumps(_g(ja, 'repeated_generic_names'), ensure_ascii=False)}",
          f"- group names raw / case-unified: {_g(ja, 'raw_group_names')} / {_g(ja, 'case_unified_group_names')}",
          f"- product_category: {json.dumps(_g(ja, 'product_category'))}",
          f"- zero-MRP rows (product kept, no price row): {_g(ja, 'zero_mrp')}", ""]
    ce = summ.get("nppa_ceiling", {})
    L += ["## Source B — NPPA Ceiling", *_block(S["nppa_ceiling"]),
          f"- price basis: {json.dumps(_g(ce, 'price_basis'))}; price units: {json.dumps(_g(ce, 'price_unit'))}",
          f"- clipped unit cells: {_g(ce, 'truncated_units')}; completion source: {json.dumps(_g(ce, 'completion_source'))};"
          f" still unresolved: {_g(ce, 'unresolved_units')}",
          f"- SO x date: {json.dumps(_g(ce, 'so_x_date'))}", f"- NLEM versions: {json.dumps(_g(ce, 'nlem_version'))}", ""]
    rt = summ.get("nppa_retail", {})
    L += ["## Source C — NPPA Retail (notified prices as of SO date; not current prices)", *_block(S["nppa_retail"]),
          f"- manufacturers raw / keys: {_g(rt, 'raw_manufacturers')} / {_g(rt, 'manufacturer_keys')}; marketing raw / keys:"
          f" {_g(rt, 'raw_marketing_companies')} / {_g(rt, 'marketing_company_keys')}",
          f"- SO date by year: {json.dumps(_g(rt, 'so_date_year'))}",
          f"- price basis: {json.dumps(_g(rt, 'price_basis'))}; withdrawn: {_g(rt, 'withdrawn')}; column-shift rows: {_g(rt, 'column_shift')}",
          f"- unique products: {_g(summ, 'combined', 'unique_products_by_source', 'nppa_retail')}; listings: "
          f"{_g(summ, 'combined', 'product_listings_by_source', 'nppa_retail')}", ""]
    oq = _g(ing, "sources", "pharma_sahi_daam", "ocr_quality", default={})
    L += ["## Source D — Pharma Sahi Daam (OCR)", *_block(S["pharma_sahi_daam"]),
          f"- OCR box confidence: min {_g(oq, 'conf_min')}, p5 {_g(oq, 'conf_p5')}, median {_g(oq, 'conf_median')},"
          f" mean {_g(oq, 'conf_mean')}; boxes below 0.85: {_g(oq, 'boxes_below_threshold')} of {_g(oq, 'boxes')}",
          f"- engine: {json.dumps(_g(oq, 'engine'))}",
          f"- total PSD {ov['total_psd']} vs ceiling {ov['total_ceiling']}; exact {ov['exact']}; exact (truncated unit) "
          f"{ov['exact_truncated_unit']}; near {json.dumps(ov['near'])}; conflicting price {ov['conflicting_price']}; "
          f"conflicting SO {ov['conflicting_so']}",
          f"- only in PSD: {ov['only_in_psd']['total']} by SO {json.dumps(ov['only_in_psd']['by_so_number'])}; by date "
          f"{json.dumps(ov['only_in_psd']['by_so_date'])}",
          f"- only in ceiling: {ov['only_in_ceiling']['total']} {json.dumps(ov['only_in_ceiling']['by_so_number'])}",
          f"- ceiling coverage {ov['ceiling_coverage']}; PSD coverage {ov['psd_coverage']}; OCR field accuracy "
          f"{json.dumps(ov['ocr_field_accuracy'])}",
          f"- ceiling units completed via PSD: {ov['ceiling_units_completed_via_psd']}",
          f"- candidate dispositions {json.dumps(ov['candidate_disposition_counts'])}; final {json.dumps(ov['disposition_counts'])}",
          f"- rules fired: {json.dumps(ov['rule_fired'])}; source_role {ov['source_role']}",
          f"- **Recommendation: {ov['recommendation']}** (working hypothesis '{ov['working_hypothesis']}' "
          f"{'confirmed' if ov['hypothesis_confirmed'] else 'NOT confirmed by the measured numbers'})", ""]
    bases = {i["base_ingredient_name"] for i in ings if i["is_active"] == "true"}
    cat = Counter(m["product_category"] for m in meds)
    L += ["## Combined",
          f"- unique canonical medicines: {len(meds)} by category {json.dumps(dict(sorted(cat.items())))}",
          f"- unique base ingredients: {len(bases)}",
          f"- unique formulations (category medicine): {cat.get('medicine', 0)}",
          f"- unique products: {len({p['product_identity_key'] for p in prods})}; product listings: {len(prods)}",
          f"- price rows: {len(prices)} by type/history {json.dumps(_g(summ, 'combined', 'price_rows_by_history_status'))}",
          f"- source overlaps/links: {json.dumps(dict(sorted(Counter(l['link_type'] for l in links).items())))}",
          f"- review records by source: {json.dumps({s: S[s]['records_review'] for s in S})}",
          f"- unresolved (kept only in source_records): {json.dumps({s: S[s]['records_review_only'] for s in S})}",
          f"- source records: {len(srs)}", ""]
    L += ["## Quality gates"]
    for g, v in sorted(qg["gates"].items(), key=lambda x: int(x[0])):
        L.append(f"- Gate {g} {v['name']}: **{v['status']}**" + (f" (failed: {v.get('failed_checks')})" if v.get("failed_checks") else ""))
    L += ["", f"Validation: {val['errors']} error checks failed, {val['warnings']} warnings; "
                f"{sum(1 for c in val['checks'] if c['passed'])}/{len(val['checks'])} checks passed.", ""]
    L += spec36_section(meds, ings, prods, prices, srs, links, ds)
    psd_p = [p for p in prices if ds[p["source_id"]] == "pharma_sahi_daam"]
    psd_hs = dict(sorted(Counter(p["history_status"] for p in psd_p).items()))
    psd_dates = dict(sorted(Counter(p["source_date"] or "none" for p in psd_p).items()))
    rt_srs = [r for r in srs if ds[r["source_id"]] == "nppa_retail"]
    rt_reasons = [set(json.loads(r["review_reasons"] or "[]")) for r in rt_srs]
    clr = sum(1 for x in rt_reasons if "company_line_rejoined" in x)
    clr_only = sum(1 for x in rt_reasons if x == {"company_line_rejoined"})
    L += ["## Limitations and Phase 2 handoff",
          f"- Pharma Sahi Daam price rows loaded as historical: {len(psd_p)}; history_status {json.dumps(psd_hs)}; "
          f"by SO date {json.dumps(psd_dates)}. `single` only means the row has no partner in its history group "
          "(spec §9); it does NOT mean the price is the standing ceiling price. Phase 2 must filter ceiling prices on "
          "`source_role` / `source_code` and `source_date` (current = NPPA Ceiling list), not on `history_status`.",
          f"- NPPA Retail: {clr} of {len(rt_srs)} records carry the non-blocking `company_line_rejoined` flag "
          f"({clr_only} have it as their only reason), so `needs_review` on retail-derived rows is dominated by it. "
          "Phase 2 can separate it via the `review_reasons` arrays (products / prices / source_records).",
          "- Prices of different types (MRP / ceiling / retail) or bases are never compared in Phase 1.",
          "- No clinical equivalence or substitution is stored; ingredient aliases come only from the curated file.",
          "- `src/lib/database.types.ts` was not regenerated (Phase 2, after migration 021 is applied).",
          "- Migration 021 and the import SQL were validated by pglast AST/parse checks only; nothing was applied to "
          "Supabase. A real-Postgres apply test (RLS lockout of `source_records`, view parity) is NOT implemented; "
          "run 021 plus the import against a real Postgres before `import.mjs --apply` is ever used.",
          "- `processed/` is a versioned data output (spec §37 option A) and is not gitignored; promote keeps only the "
          "current dataset's import SQL in `processed/import/`."]
    atomic_write(R / "final_report.md", ("\n".join(L) + "\n").encode("utf-8"))
    log.info("final report written: %s", R / "final_report.md")
    return 0
