"""Validation of the staged dataset (plan §13). Any error-severity check blocks promotion."""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from .. import config, hashing, ids
from ..io_utils import ProcessedIncomplete, read_csv, read_json, restore_text, verify_processed
from ..log import get_logger
from ..normalize import vocab
from . import resolve as rs
from .tables import MASTER_VIEW, TABLES

log = get_logger("validate")

GATES = {1: "All four sources processed", 2: "Every extracted record has source provenance",
         3: "Raw source values preserved", 4: "Medicine names/formulations normalized",
         5: "Multi-ingredient medicines represented structurally", 6: "Dosage forms and strengths normalized",
         7: "Price types and price units distinguished", 8: "Historical records preserved",
         9: "Pharma Sahi Daam overlap quantified", 10: "Validation tests pass",
         11: "Pipeline reproducible from raw files", 12: "No unsupported medical equivalence assumptions"}
DENY_TOKENS = {"substitute", "substitutes", "substitution", "bioequivalent", "safer"}
DENY_PAIRS = {("equivalent", "to"), ("therapeutic", "equivalent"), ("alternative", "to")}
ALLOW = {"equivalent_of"}


def denylisted(name: str) -> bool:
    if name in ALLOW:
        return False
    toks = [t for t in re.split(r"[_\s]+", name.lower()) if t]
    if any(t in DENY_TOKENS or t.startswith("recommend") for t in toks):
        return True
    return any((a, b) in DENY_PAIRS for a, b in zip(toks, toks[1:]))


class Checks:
    def __init__(self):
        self.items: list[dict] = []

    def add(self, cid: str, gates: list[int], bad: list, description: str, severity: str = "error"):
        self.items.append({"id": cid, "gate": gates, "severity": severity, "count": len(bad),
                           "sample_ids": [str(b) for b in bad[:20]], "description": description,
                           "passed": len(bad) == 0})

    def errors(self) -> int:
        return sum(1 for c in self.items if c["severity"] == "error" and not c["passed"])


def _b(v) -> bool:
    return str(v).lower() == "true"


def validate_dir(st: Path, sql_path: Path, ts_count: int, recs, o, buckets, ing_rep, entries, reports, out) -> dict:
    C = Checks()
    csv = {n: read_csv(st / f"{n}.csv") for n in TABLES}
    view = read_csv(st / "medicine_master_view.csv")
    # ---- structural / gate 1
    now = hashing.rehash_all()
    C.add("source_files_hash_unchanged", [1, 3, 11], [s for s in config.SOURCE_ORDER if now[s] != entries[s]["sha256"]],
          "4 source files exist and their SHA-256 equals the run-start manifest entry")
    hdr = {"jan_aushadhi": config.JA_HEADER, "nppa_ceiling": config.CEILING_HEADER, "nppa_retail": config.RETAIL_HEADER,
           "pharma_sahi_daam": config.PSD_COLUMNS}
    C.add("required_columns", [1], [f"{s}:{r['source_serial']}" for s in config.SOURCE_ORDER for r in recs[s]
                                     if not set(hdr[s]) <= set(r["raw_record"].keys())],
          "required source columns present on every raw record")
    bad = []
    for s in config.SOURCE_ORDER:
        meta = read_json(config.INTERMEDIATE / f"{s}_raw.meta.json")
        pc = entries[s].get("page_count")
        if pc is not None and (meta["pages_ok"] != pc or meta["pages_failed"]):
            bad.append(s)
    C.add("all_pages_processed", [1], bad, "every page 1..page_count has an ok checkpoint")
    bad = []
    for s in ("jan_aushadhi", "nppa_ceiling", "nppa_retail"):
        ser = sorted(int(r["source_serial"]) for r in recs[s])
        if ser != list(range(1, len(ser) + 1)):
            bad.append(s)
    C.add("serial_continuity", [1], bad, "serials are exactly 1..max(serial) with max == record count")
    bad = []
    for s in config.SOURCE_ORDER:
        meta = read_json(config.INTERMEDIATE / f"{s}_raw.meta.json")
        if meta["file_sha256"] != entries[s]["sha256"] or meta["extractor_version"] != hashing.extractor_version(s):
            bad.append(s)
    C.add("intermediate_sidecar_fresh", [1, 11], bad, "sidecar file hash and extractor_version match")
    # PSD serials
    psd = sorted(recs["pharma_sahi_daam"], key=lambda r: (r["source_page"], r["source_row"]))
    gaps = read_json(config.INTERMEDIATE / "pharma_sahi_daam_raw.meta.json").get("serial_gaps", [])
    C.add("psd_serial_gap", [1, 9], [g["missing"] for g in gaps], "no PSD serial gaps (dropped rows)")
    last = psd[-1] if psd else None
    bad = []
    if last:
        conf = (last["raw_record"].get("cell_confidence") or {}).get("S.No.")
        ocr_s = (last["raw_record"].get("S.No.") or "").strip()
        if "serial_inferred" in last["extraction_warnings"] or conf is None or conf < config.OCR_LOW_CONF or \
                ocr_s != str(len(psd)) or last["source_serial"] != str(len(psd)):
            bad.append("last_serial_unverified")
    C.add("psd_last_serial_verified", [1, 9], bad, "last PSD row is OCR-read (conf>=0.85) and equals the record count")
    bad = []
    pages: dict[int, list] = {}
    for r in psd:
        pages.setdefault(r["source_page"], []).append(r)
    for pg, rows in pages.items():
        # OCR-read = serial accepted from OCR (not inferred from the sequence), plan §3.4 step 6.
        readable = [(i, int(r["raw_record"]["S.No."])) for i, r in enumerate(rows)
                    if "serial_inferred" not in r["extraction_warnings"]
                    and re.fullmatch(r"\d+", (r["raw_record"].get("S.No.") or "").strip())]
        if len(readable) >= 2:
            (i_f, f), (i_l, l_) = readable[0], readable[-1]
            if l_ - f != i_l - i_f:
                bad.append(pg)
    C.add("psd_page_serial_consistent", [1, 9], bad, "per page, OCR-read serial span equals row-position span")
    hm = [s for s in ("nppa_ceiling", "nppa_retail") if (ing_rep["sources"][s].get("page_warnings") or {}).get("header_mismatch")]
    C.add("text_pdf_header_found", [1], hm, "find_header_row located the header on every text-PDF page")
    # ---- NUL safety / gate 3
    bad = []
    for n in list(TABLES) + ["medicine_master_view"]:
        data = (st / f"{n}.csv").read_text(encoding="utf-8")
        if "\x00" in data or "\\u0000" in data:
            bad.append(n)
    sqltext = sql_path.read_text(encoding="utf-8")
    if "\x00" in sqltext or "\\u0000" in sqltext:
        bad.append("import_sql")
    srmap = {r["source_record_id"]: r for s in config.SOURCE_ORDER for r in recs[s]}
    for row in csv["source_records"]:
        raw = json.loads(row["raw_record"])
        orig = srmap[row["id"]]["raw_record"]
        had = json.dumps(orig, ensure_ascii=False).find("\\u0000") >= 0
        restored = json.loads(restore_text(json.dumps(raw, ensure_ascii=False)), strict=False)
        enc_ok = (row["raw_record_encoding"] == "nul_as_u2400") == (had or "\x00" in (srmap[row["id"]].get("raw_text") or ""))
        if restored != orig or not enc_ok:
            bad.append(row["id"])
    C.add("nul_safe_and_reversible", [3], bad, "no U+0000 in DB-mirroring outputs; U+2400 substitution reversible")
    # ---- reconciliation §13.3
    bad = []
    nrep = reports["normalization"]["sources"]
    for s, n in nrep.items():
        if n["rows_extracted"] != n["records_accepted"] + n["records_review"] + n["records_validation_only"] + \
                n["records_rejected"] + n["duplicates"]["exact"]:
            bad.append(s)
    C.add("reconciliation_invariant", [2, 8], bad,
          "rows_extracted = accepted + review + validation_only + rejected + duplicates.exact")
    unm = sorted({rr for s in config.SOURCE_ORDER for r in recs[s] for rr in r["reasons"] if rr not in config.REASON_FAMILY})
    C.add("reason_family_mapped", [2, 8], unm, "every emitted reason maps to exactly one issue family")
    # ---- raw field mapping
    bad = [p["id"] for p in csv["medicine_prices"] if p["price_type"] != "nppa_ceiling_price"
           and (p["raw_formulation"] or p["raw_dosage_strength"])]
    C.add("raw_formulation_ceiling_only", [3], bad, "raw_formulation/raw_dosage_strength null on retail/JA prices")
    # ---- product identity / history keys
    prod_by_id = {p["id"]: p for p in csv["medicine_products"]}
    bad = []
    for p in csv["medicine_products"]:
        r = srmap[p["source_record_id"]]
        if not p["product_identity_key"] or p["product_identity_key"] != rs.identity_key(r):
            bad.append(p["id"])
    for pr in csv["medicine_prices"]:
        if pr["price_type"] in ("nppa_retail_price", "jan_aushadhi_mrp"):
            pk = prod_by_id[pr["product_id"]]["product_identity_key"]
            ungroup = pr["price_type"] == "nppa_retail_price" and not pr["price_unit"]
            if (ungroup and pr["history_group_key"]) or (not ungroup and pr["history_group_key"] != pk):
                bad.append(pr["id"])
    C.add("product_identity_and_history_keys", [4, 8], bad, "identity key recomputed equal; history key = product key")
    # ---- links
    bad, triples = [], Counter()
    for lk in csv["source_record_links"]:
        if lk["id"] != ids.link_id(lk["source_record_id"], lk["linked_source_record_id"], lk["link_type"]):
            bad.append(lk["id"])
        triples[(lk["source_record_id"], lk["linked_source_record_id"], lk["link_type"])] += 1
    bad += [str(t) for t, n in triples.items() if n > 1]
    C.add("link_ids_deterministic_unique", [2, 11], bad, "link ids are uuid5 link keys; unique triple")
    # ---- PSD role invariants
    role = o["source_role"]
    psd_src = next(d["id"] for d in csv["data_sources"] if d["source_code"] == "pharma_sahi_daam")
    psd_prices = [p for p in csv["medicine_prices"] if p["source_id"] == psd_src]
    newest = o["ceiling_newest_so_date"]
    bad = []
    if not role:
        bad.append("empty_role")
    if psd_prices and not set(role) & {"historical", "primary"}:
        bad.append("a")
    if any(p["source_date"] >= newest for p in psd_prices) and "primary" not in role:
        bad.append("b")
    if any(p["source_date"] < newest for p in psd_prices) and "historical" not in role:
        bad.append("c")
    if "provenance_only" in role and len(role) > 1:
        bad.append("d")
    C.add("psd_role_invariants", [9], bad, "PSD source_role consistent with loaded PSD prices (invariants a-d)")
    # ---- SQL checks
    sql_bad = []
    try:
        from .export_sql import parse_summary
        summ = parse_summary(sqltext)
        for n in TABLES:
            if summ["inserts"].get(n, 0) != len(csv[n]):
                sql_bad.append(f"{n}: sql {summ['inserts'].get(n, 0)} != csv {len(csv[n])}")
        if set(summ["deletes"]) - {"medicine_ingredients", "source_record_links", "ingredient_aliases"}:
            sql_bad.append("delete_on_protected_table")
        if summ["first"] != ("TransactionStmt", "TRANS_STMT_BEGIN") or summ["last"] != ("TransactionStmt", "TRANS_STMT_COMMIT"):
            sql_bad.append("not_wrapped_in_begin_commit")
    except Exception as e:  # noqa: BLE001
        sql_bad.append(f"parse: {e}")
    from ..io_utils import TS_LITERAL
    if len(TS_LITERAL.findall(sqltext)) != ts_count:
        sql_bad.append("timestamp_literal_count")
    C.add("import_sql_dry_run", [2, 11], sql_bad, "import SQL parses; per-table insert counts equal CSV rows; ts count")
    # ---- FK closure / uniqueness
    ids_of = {n: Counter(r["id"] for r in csv[n]) for n in TABLES if n != "ingredient_aliases"}
    bad = [f"{n}:{i}" for n, c in ids_of.items() for i, k in c.items() if k > 1]
    sr_ids, ds_ids = set(ids_of["source_records"]), set(ids_of["data_sources"])
    med_ids, prod_ids = set(ids_of["medicines"]), set(ids_of["medicine_products"])
    for r in csv["source_records"]:
        if r["source_id"] not in ds_ids or (r["duplicate_of"] and r["duplicate_of"] not in sr_ids):
            bad.append(r["id"])
    for r in csv["medicine_ingredients"]:
        if r["medicine_id"] not in med_ids:
            bad.append(r["id"])
    for r in csv["medicine_products"]:
        if r["medicine_id"] not in med_ids or r["source_id"] not in ds_ids or r["source_record_id"] not in sr_ids:
            bad.append(r["id"])
    for r in csv["medicine_prices"]:
        if r["medicine_id"] not in med_ids or r["source_id"] not in ds_ids or r["source_record_id"] not in sr_ids \
                or (r["product_id"] and r["product_id"] not in prod_ids):
            bad.append(r["id"])
    for r in csv["source_record_links"]:
        if r["source_record_id"] not in sr_ids or r["linked_source_record_id"] not in sr_ids:
            bad.append(r["id"])
    keys = Counter(m["canonical_key"] for m in csv["medicines"])
    bad += [k for k, n in keys.items() if n > 1]
    bad += [m["id"] for m in csv["medicines"] if m["id"] != ids.medicine_id(m["canonical_key"])]
    C.add("fk_integrity_unique_keys", [2, 4, 11], bad, "FK closure, unique ids/canonical_key, deterministic ids")
    # ---- provenance
    bad = [r["id"] for r in csv["source_records"] if not r["source_row"] or
           (srmap[r["id"]]["source_code"] != "jan_aushadhi" and not r["source_page"])]
    bad += [p["id"] for p in csv["medicine_prices"] + csv["medicine_products"] if not p["source_serial"]]
    C.add("provenance_complete", [2], bad, "every record has source/page/row; products/prices carry serial")
    # ---- raw record preserved
    bad = [r["id"] for r in csv["source_records"] if not json.loads(r["raw_record"]) or
           r["record_hash"] != srmap[r["id"]]["record_hash"]]
    C.add("raw_record_preserved", [3], bad, "raw_record non-empty and hash equals intermediate raw row")
    # ---- vocab checks
    forms = set(vocab.dosage_form_values())
    bad = [m["id"] for m in csv["medicines"] if not m["normalized_name"] or not m["canonical_key"]
           or m["dosage_form"] not in forms or m["product_category"] not in vocab.PRODUCT_CATEGORIES
           or m["release_type"] not in vocab.RELEASE_TYPES]
    C.add("medicine_vocab", [4, 6], bad, "normalized name, canonical_key, dosage_form/category/release in vocab")
    # multi-component structure
    ing_by_m: dict[str, list] = {}
    for i in csv["medicine_ingredients"]:
        ing_by_m.setdefault(i["medicine_id"], []).append(i)
    bad = []
    for m in csv["medicines"]:
        act = [i for i in ing_by_m.get(m["id"], []) if _b(i["is_active"])]
        n_key = 0 if m["product_category"] != "medicine" else m["canonical_key"].rsplit("|", 1)[0].count(" + ") + 1
        if m["product_category"] == "medicine" and (len(act) != int(m["ingredient_count"]) or len(act) != n_key):
            bad.append(m["canonical_key"])
    C.add("combination_components_preserved", [5], bad, "ingredient rows = components = key components")
    units_ok = {"mg", "ml", "iu", "unit", "percent", "ratio", "lf", "au", "mmol", "meq", "million_cfu", ""}
    bad = [i["id"] for i in csv["medicine_ingredients"] if (i["strength_value"] and float(i["strength_value"]) < 0)
           or (i["strength_value_max"] and float(i["strength_value_max"]) < float(i["strength_value"] or 0))
           or i["strength_unit"] not in units_ok or i["strength_basis"] not in vocab.STRENGTH_BASES]
    C.add("strength_values_units", [6], bad, "strength >= 0, max >= value, units/basis in vocab")
    bad = [p["id"] for p in csv["medicine_products"] if p["pack_quantity"] and float(p["pack_quantity"]) <= 0]
    C.add("pack_quantity_positive", [6], bad, "pack_quantity > 0 where present")
    tax = {"jan_aushadhi": "not_stated", "nppa_ceiling": "excluding_taxes", "nppa_retail": "excluding_local_taxes_gst",
           "pharma_sahi_daam": "excluding_taxes"}
    ds_code = {d["id"]: d["source_code"] for d in csv["data_sources"]}
    bad = [p["id"] for p in csv["medicine_prices"] if float(p["price"]) < 0 or p["price_type"] not in vocab.PRICE_TYPES
           or p["price_basis"] not in vocab.PRICE_BASES or p["tax_status"] != tax[ds_code[p["source_id"]]]
           or not p["raw_price_text"] or p["currency"] != "INR"]
    C.add("price_model", [7], bad, "price >= 0; type/basis/tax vocab; tax consistent with source; raw kept")
    bad = [p["id"] for p in csv["medicine_prices"] if (p["price_basis"] == "per_unit" and not p["price_unit"])
           or (p["price_basis"] == "unspecified" and p["normalized_unit_price"])]
    C.add("price_units", [7], bad, "per_unit rows have a unit; unspecified rows have no normalized unit price")
    bad = []
    dd = {s: ing_rep["sources"][s].get("document_date") for s in config.SOURCE_ORDER}
    for p in csv["medicine_prices"]:
        if p["source_date"]:
            ub = dd[ds_code[p["source_id"]]] or config.RUN_TS[:10]
            if not ("2000-01-01" <= p["source_date"] <= ub):
                bad.append(p["id"])
        elif p["price_type"] != "jan_aushadhi_mrp":
            bad.append(p["id"])
    C.add("so_dates_valid", [7], bad, "SO dates parse and lie in [2000-01-01, document_date]")
    # history
    bad = []
    if any(not p["history_status"] or p["history_status"] not in vocab.HISTORY_STATUSES for p in csv["medicine_prices"]):
        bad.append("status_missing")
    groups: dict = {}
    for p in csv["medicine_prices"]:
        if p["history_group_key"] and p["price_type"] != "jan_aushadhi_mrp" and p["history_status"] != "probable_duplicate":
            groups.setdefault((p["price_type"], p["history_group_key"]), []).append(p)
    for k, rows in groups.items():
        dates = {r["source_date"] for r in rows}
        if len(dates) > 1:
            newest = max(dates)
            for r in rows:
                want = {"latest", "conflicting"} if r["source_date"] == newest else {"historical"}
                if r["history_status"] not in want:
                    bad.append(r["id"])
    n_input = sum(1 for s in config.SOURCE_ORDER for r in recs[s] if r.get("_loaded") and r.get("price") is not None)
    if n_input != len(csv["medicine_prices"]):
        bad.append(f"price_rows {len(csv['medicine_prices'])} != loaded priced records {n_input}")
    C.add("history_rules", [8], bad, "history_status assigned; newest-date rows latest/conflicting, others historical")
    retail_hist = sum(1 for p in csv["medicine_prices"] if p["price_type"] == "nppa_retail_price" and p["history_status"] == "historical")
    C.add("retail_has_historical", [8], [] if retail_hist else ["zero_historical_retail"],
          "retail spans 2013-2024, historical rows expected", "warning")
    # review propagation
    bad = []
    for row in csv["medicine_products"] + csv["medicine_prices"]:
        rr = json.loads(row["review_reasons"]) if row["review_reasons"] else []
        if bool(rr) != _b(row["needs_review"]):
            bad.append(row["id"])
    for p in csv["medicine_prices"]:
        if p["source_id"] == psd_src and srmap[p["source_record_id"]]["psd_disposition"] == "loaded_supplementary" and \
                "psd_only_current_so" not in (p["review_reasons"] or ""):
            bad.append(p["id"])
    mrev: dict[str, bool] = {}
    for row in csv["medicine_products"] + csv["medicine_prices"]:
        mrev[row["medicine_id"]] = mrev.get(row["medicine_id"], False) or _b(row["needs_review"])
    bad += [m["id"] for m in csv["medicines"] if _b(m["needs_review"]) != mrev.get(m["id"], False)]
    C.add("review_flags_propagated", [9, 12], bad, "needs_review == bool(review_reasons); medicines = bool_or")
    # master view parity
    exp = Counter()
    priced_products = {p["product_id"] for p in csv["medicine_prices"] if p["product_id"]}
    for p in csv["medicine_prices"]:
        exp[(p["id"], p["product_id"], p["medicine_id"])] += 1
    for pr in csv["medicine_products"]:
        if pr["id"] not in priced_products:
            exp[("", pr["id"], pr["medicine_id"])] += 1
    used = {p["medicine_id"] for p in csv["medicine_prices"]} | {p["medicine_id"] for p in csv["medicine_products"]}
    for m in csv["medicines"]:
        if m["id"] not in used:
            exp[("", "", m["id"])] += 1
    got = Counter((v["price_id"], v["product_id"], v["medicine_id"]) for v in view)
    C.add("master_view_parity", [4], [] if exp == got else [f"expected {sum(exp.values())} got {sum(got.values())}"],
          "master view rows = 3-branch rule over prices/products/medicines")
    # PSD dispositions
    fin = Counter(r["psd_disposition"] for r in recs["pharma_sahi_daam"])
    bad = [] if sum(fin.values()) == len(recs["pharma_sahi_daam"]) else ["sum"]
    no_price = {"validation_only", "review_near", "conflict", "review_only"}
    bad += [p["id"] for p in psd_prices if srmap[p["source_record_id"]]["psd_disposition"] in no_price]
    C.add("psd_dispositions", [9], bad, "every PSD record has one final disposition; no prices for non-loaded")
    orep = reports["overlap"]
    need = ["total_psd", "total_ceiling", "exact", "near", "only_in_psd", "only_in_ceiling", "conflicting_price",
            "conflicting_so", "recommendation", "source_role", "rule_fired"]
    C.add("overlap_report_complete", [9], [k for k in need if k not in orep], "overlap report has all §21 statistics")
    ocr_idx = {(r["page"], r["row"]) for r in reports["ocr_review_rows"] if r["reason"] == "low_confidence"}
    bad = [r["source_serial"] for r in recs["pharma_sahi_daam"]
           if any(v is not None and v < config.OCR_LOW_CONF for k, v in (r["raw_record"].get("cell_confidence") or {}).items()
                  if k != "S.No.") and (r["source_page"], r["source_row"]) not in ocr_idx]
    C.add("ocr_low_conf_in_review_file", [9], bad, "low-confidence OCR records listed in ocr_review_required.csv")
    # Gate 12
    bad = [n for t, cols in TABLES.items() for n in cols if denylisted(n)] + [n for n in MASTER_VIEW if denylisted(n)]
    for name in ("dosage_forms", "release_types", "category_rules"):
        for r in vocab.rows(name):
            for k in ("dosage_form", "release_type", "product_category", "product_subcategory"):
                if r.get(k) and denylisted(r[k]):
                    bad.append(r[k])
    mig = config.REPO / "supabase" / "migrations" / "021_medicine_master_data.sql"
    if mig.exists():
        for col in re.findall(r"^\s{2,}([a-z_]+)\s+(?:uuid|text|numeric|int|smallint|bigint|boolean|date|jsonb|timestamptz)",
                              mig.read_text(encoding="utf-8"), re.M):
            if denylisted(col):
                bad.append(col)
    C.add("no_clinical_equivalence", [12], bad, "no column/vocab value implying clinical equivalence/substitution")
    bad = []
    for name in ("3-way stopcock", "abdominal belt"):
        rows = [r for r in recs["jan_aushadhi"] if name in (r.get("normalized_name") or "").replace("3 way", "3-way")]
        if not rows or any(r["product_category"] == "medicine" for r in rows):
            bad.append(name)
    C.add("non_medicine_test_items", [12], bad, "stopcock / abdominal belt classified non-medicine")
    # warnings (counts only)
    for rr in ("zero_mrp", "price_unit_unspecified", "pack_unparsed", "implicit_quantity_1"):
        n = sum(1 for s in config.SOURCE_ORDER for r in recs[s] if rr in r["reasons"])
        C.add(f"count_{rr}", [], [rr] * 0, f"{rr}: {n} records (informational)", "warning")
    gates = {}
    for g, name in GATES.items():
        if g in (10, 11):
            gates[str(g)] = {"name": name, "status": "pending_verify", "evidence": "set by the verify stage"}
            continue
        errs = [c["id"] for c in C.items if g in c["gate"] and c["severity"] == "error" and not c["passed"]]
        rel = [c["id"] for c in C.items if g in c["gate"]]
        gates[str(g)] = {"name": name, "status": "pass" if not errs else "fail", "failed_checks": errs, "checks": rel}
    report = {"generated_at": config.RUN_TS, "checks": C.items, "errors": C.errors(),
              "warnings": sum(1 for c in C.items if c["severity"] == "warning" and not c["passed"])}
    for c in C.items:
        if c["severity"] == "error" and not c["passed"]:
            log.error("validation check failed: %s (%d) %s", c["id"], c["count"], c["sample_ids"][:3])
    return {"report": report, "gates": {"gates": gates, "generated_at": config.RUN_TS}, "errors": C.errors()}


def run_standalone() -> int:
    """Re-validate promoted data: manifest check first (plan §2.3a)."""
    try:
        m = verify_processed(config.PROCESSED)
    except ProcessedIncomplete as e:
        log.error("%s", e)
        return 1
    rep = read_json(config.REPORTS / "validation_report.json")
    log.info("processed/ manifest OK (dataset_version=%s); last validation errors=%s", m["dataset_version"], rep["errors"])
    return 0 if rep["errors"] == 0 else 1
