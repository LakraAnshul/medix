"""build = overlap + resolve + build tables to .staging + export-sql + validate + promote (plan §2.3, §2.3a)."""
from __future__ import annotations

import difflib
import json
import shutil
from decimal import Decimal
from pathlib import Path

from .. import config, hashing, ids
from ..io_utils import (atomic_write, content_hash, db_safe_json, db_safe_text, read_csv, read_json, sha256_file,
                        to_json_bytes, write_csv, write_json)
from ..log import get_logger
from ..normalize import vocab
from ..normalize.company import legal_form_free
from . import overlap as ov
from . import resolve as rs
from .tables import (MASTER_VIEW, PROMOTE_ORDER, TABLES, VIEW_DS, VIEW_M, VIEW_P, VIEW_PR)

log = get_logger("build")

PRECEDENCE = {"nppa_ceiling": 0, "nppa_retail": 1, "jan_aushadhi": 2, "pharma_sahi_daam": 3}
COUNTABLE_PACK = {"tablet", "capsule", "ml", "g", "dose", "sachet", "suppository", "lozenge", "pessary", "strip",
                  "patch", "vial", "ampoule", "piece", "pair", "kit"}
TAX = {"jan_aushadhi": "not_stated", "nppa_ceiling": "excluding_taxes", "nppa_retail": "excluding_local_taxes_gst",
       "pharma_sahi_daam": "excluding_taxes"}
# parsed_record keeps this record's normalization output; verbatim cell copies already live in raw_record.
DROP_FROM_PARSED = {"raw_record", "raw_text", "raw_product_name", "raw_composition", "raw_formulation",
                    "raw_dosage_strength", "raw_manufacturer", "raw_marketing_company", "raw_pack_description",
                    "raw_group_name", "raw_mrp", "raw_price_text", "raw_so_number", "raw_so_date", "search_name",
                    "search_ingredients", "search_formulation", "search_strength", "search_dosage_form",
                    "extraction_warnings", "extracted_at", "record_hash", "file_sha256"}


def staging() -> Path:
    return config.PROCESSED / ".staging"


def D(v):
    return rs.D(v)


def _num(v):
    if v is None or v == "":
        return None
    d = D(v)
    return format(d.normalize(), "f") if d is not None else None


def load_normalized() -> dict[str, list[dict]]:
    out = {}
    for s in config.SOURCE_ORDER:
        p = config.INTERMEDIATE / "normalized" / f"{s}.jsonl"
        with open(p, "r", encoding="utf-8") as f:
            out[s] = [json.loads(ln) for ln in f if ln.strip()]
    return out


def blocking_reasons(r: dict) -> set[str]:
    blk = set(r["reasons"]) & config.BLOCKING_REASONS
    if r.get("date_blocking") and r["source_code"] != "jan_aushadhi":
        blk.add("date_missing")
    if r["source_code"] in ("nppa_ceiling", "nppa_retail") and r.get("price") is None:
        blk.add("price_unparsed")
    if r.get("product_category") == "medicine" and not any(c.get("is_active") for c in r.get("components", [])):
        blk.add("no_active_ingredient")
    return blk


def _normalized_unit_price(price: Decimal, r: dict, pack_q, pack_u):
    basis = r.get("price_basis")
    if basis == "per_unit" and r.get("price_unit") and D(r.get("price_unit_quantity")):
        return (price / D(r["price_unit_quantity"])).quantize(Decimal("0.000001")), r["price_unit"]
    if basis == "per_pack" and pack_q and pack_u in COUNTABLE_PACK and D(pack_q) > 0:
        return (price / D(pack_q)).quantize(Decimal("0.000001")), pack_u
    return None, None


def run(stage_only: bool = False) -> int:
    meta_p = config.INTERMEDIATE / "normalized" / "_meta.json"
    if not meta_p.exists():
        log.error("normalized_stale: run normalize first")
        return 2
    nmeta = read_json(meta_p)
    pver = config.pipeline_version()
    if nmeta.get("pipeline_version") != pver:
        log.error("normalized_stale: pipeline_version %s != %s; re-run normalize", nmeta.get("pipeline_version"), pver)
        return 2
    entries = nmeta["manifest_entries"]
    dver = config.dataset_version(pver, {s: e["sha256"] for s, e in entries.items()})
    ing_rep = read_json(config.REPORTS / "ingestion_report.json")
    recs = load_normalized()
    psd_meta = read_json(config.INTERMEDIATE / "pharma_sahi_daam_raw.meta.json")
    serial_gaps = psd_meta.get("serial_gaps", [])

    # ---------------- overlap ----------------
    ceiling, psd = recs["nppa_ceiling"], recs["pharma_sahi_daam"]
    o = ov.run_overlap(ceiling, psd, len(serial_gaps))
    n_completed = rs.complete_ceiling_units(ceiling, o["pairs"])
    psd_by_id = {p["source_record_id"]: p for p in psd}
    for p in psd:
        p["psd_candidate_disposition"] = o["candidates"][p["source_record_id"]]
        fd, reason = o["finals"][p["source_record_id"]]
        p["psd_disposition"] = fd
        if reason:
            p["reasons"] = sorted(set(p["reasons"]) | {reason})
    corroborated = set()
    links: list[dict] = []
    for pr in o["pairs"]:
        c, s = pr["ceiling"], pr["psd"]
        lt = {"P1": "exact_overlap", "P2": "exact_overlap", "P3": "near_overlap", "P4": "near_overlap",
              "P5": "near_overlap", "P6": "conflicting_price", "P7": "conflicting_so"}[pr["pass"]]
        links.append(rs.link_row(s["source_record_id"], c["source_record_id"], lt, pr["differing_fields"],
                                 {"pass": pr["pass"], "classification": pr["classification"]}))
        if pr["pass"] in ("P1", "P2", "P3"):
            corroborated.add(c["source_record_id"])
            if pr["pass"] in ("P1", "P2"):
                s["duplicate_status"] = "cross_source_duplicate"
                s["duplicate_of"] = c["source_record_id"]
        if pr["pass"] in ("P4", "P5"):
            s["reasons"] = sorted(set(s["reasons"]) | {"psd_near_match"})
        if pr["pass"] in ("P6", "P7"):
            s["reasons"] = sorted(set(s["reasons"]) | {"psd_conflict"})
            c["reasons"] = sorted(set(c["reasons"]) | {"psd_conflict"})

    # ---------------- duplicates L1 ----------------
    for s in config.SOURCE_ORDER:
        for later, first in rs.exact_duplicates([r for r in recs[s] if r["extraction_status"] != "failed"]):
            links.append(rs.link_row(later["source_record_id"], first["source_record_id"], "exact_duplicate"))

    # ---------------- data sources ----------------
    ds_rows, ds_id = [], {}
    for s in config.SOURCE_ORDER:
        e = entries[s]
        sid = ids.data_source_id(s, e["sha256"])
        ds_id[s] = sid
        si = ing_rep["sources"][s]
        role = ["primary"] if s != "pharma_sahi_daam" else o["source_role"]
        ds_rows.append({
            "id": sid, "source_code": s, "source_name": config.SOURCES[s]["source_name"],
            "publisher": config.SOURCES[s]["publisher"], "source_type": config.SOURCES[s]["source_type"],
            "source_file": config.SOURCES[s]["file"], "file_sha256": e["sha256"], "file_size_bytes": e["size"],
            "page_count": e.get("page_count"), "record_count": len(recs[s]),
            "document_date": si.get("document_date"), "document_date_basis": si.get("document_date_basis"),
            "dataset_version": dver, "pipeline_version": pver, "source_role": role,
            "default_tax_status": config.SOURCES[s]["default_tax_status"], "description": config.SOURCES[s]["description"],
            "is_current": True, "ingested_at": config.RUN_TS, "extractor_version": si["extractor_version"]})

    # ---------------- loaded records ----------------
    loaded: list[dict] = []
    for s in config.SOURCE_ORDER:
        for r in recs[s]:
            r["_blocking"] = sorted(blocking_reasons(r))
            if r["extraction_status"] == "failed" or r.get("duplicate_status") == "exact_duplicate":
                r["_loaded"] = False
                continue
            if s == "pharma_sahi_daam":
                r["_loaded"] = r["psd_disposition"] in ("loaded_historical", "loaded_supplementary") and not r["_blocking"]
            else:
                r["_loaded"] = not r["_blocking"]
            if r["_loaded"]:
                loaded.append(r)

    # medicines (one per canonical_key, representative by precedence)
    by_key: dict[str, list[dict]] = {}
    for r in loaded:
        by_key.setdefault(r["canonical_key"], []).append(r)
    medicines, ingredients, mid_of = {}, [], {}
    for key in sorted(by_key):
        rows = sorted(by_key[key], key=lambda r: (PRECEDENCE[r["source_code"]], r.get("source_page") or 0, r["source_row"]))
        rep = rows[0]
        mid = ids.medicine_id(key)
        mid_of[key] = mid
        act = [c for c in rep.get("components", []) if c.get("is_active")]
        medicines[key] = {
            "id": mid, "canonical_key": key, "representative_strict_key": rep["strict_key"],
            "canonical_name": rep["canonical_name"], "normalized_name": rep["normalized_name"],
            "dosage_form": rep["dosage_form"], "dosage_form_detail": rep.get("dosage_form_detail"),
            "release_type": rep["release_type"], "route": rep.get("route"),
            "product_category": rep["product_category"], "product_subcategory": rep.get("product_subcategory"),
            "ingredient_count": len(act), "is_combination": len(act) > 1,
            "search_name": rep["search_name"], "search_ingredients": rep["search_ingredients"],
            "search_formulation": rep["search_formulation"], "search_strength": rep["search_strength"],
            "search_dosage_form": rep["search_dosage_form"], "needs_review": False, "review_reasons": set(),
            "last_dataset_version": dver, "is_active_in_dataset": True}
        for c in rep.get("components", []):
            ingredients.append({
                "id": ids.ingredient_id(key, c["component_order"]), "medicine_id": mid,
                "component_order": c["component_order"], "ingredient_name": c["ingredient_name"] or c["raw_ingredient_text"],
                "normalized_ingredient_name": c["normalized_ingredient_name"],
                "base_ingredient_name": c["base_ingredient_name"], "salt_form": c.get("salt_form"),
                "is_active": c["is_active"], "strength_value": _num(c.get("strength_value")),
                "strength_value_max": _num(c.get("strength_value_max")), "strength_unit": c.get("strength_unit"),
                "strength_basis": c.get("strength_basis") or "unspecified",
                "denominator_value": _num(c.get("denominator_value")), "denominator_unit": c.get("denominator_unit"),
                "concentration_value": _num(c.get("concentration_value")),
                "concentration_unit": c.get("concentration_unit"), "release_type": c.get("release_type"),
                "equivalent_of": c.get("equivalent_of"), "raw_strength": c.get("raw_strength"),
                "raw_ingredient_text": c["raw_ingredient_text"] or c["ingredient_name"]})

    # products + prices
    products, prices = [], []
    for r in loaded:
        s = r["source_code"]
        rid = r["source_record_id"]
        base_reasons = set(r["reasons"]) - set(r["_blocking"])
        prod = None
        if s in ("jan_aushadhi", "nppa_retail"):
            ik = rs.identity_key(r)
            r["_identity_key"] = ik
            prod = {
                "id": ids.product_id(rid), "medicine_id": mid_of[r["canonical_key"]], "source_id": ds_id[s],
                "source_record_id": rid, "drug_code": r.get("drug_code"), "brand_name": r.get("brand_name"),
                "brand_name_basis": r.get("brand_name_basis"), "raw_product_name": r["raw_product_name"],
                "product_name": r.get("product_name") or r["raw_product_name"], "product_identity_key": ik,
                "strict_key": r["strict_key"], "raw_composition": r.get("raw_composition"), "raw_mrp": r.get("raw_mrp"),
                "raw_manufacturer": r.get("raw_manufacturer"), "manufacturer": r.get("manufacturer"),
                "manufacturer_key": r.get("manufacturer_key"), "raw_marketing_company": r.get("raw_marketing_company"),
                "marketing_company": r.get("marketing_company"), "marketing_company_key": r.get("marketing_company_key"),
                "pack_quantity": _num(r.get("pack_quantity")), "pack_unit": r.get("pack_unit"),
                "pack_container": r.get("pack_container"), "raw_pack_description": r.get("raw_pack_description"),
                "raw_group_name": r.get("raw_group_name"), "group_name": r.get("group_name"),
                "product_category": r["product_category"], "product_subcategory": r.get("product_subcategory"),
                "search_brand": (r.get("brand_name") or "").lower() or None, "source_page": r.get("source_page"),
                "source_row": r["source_row"], "source_serial": r["source_serial"], "_reasons": set(base_reasons),
                "dataset_version": dver, "last_dataset_version": dver, "_rec": r}
            products.append(prod)
        if r.get("price") is None:
            continue
        price = D(r["price"])
        pt = config.PRICE_TYPE[s]
        pq, pu = (r.get("pack_quantity"), r.get("pack_unit")) if s == "jan_aushadhi" else \
            (r.get("pack_content_quantity"), r.get("pack_content_unit"))
        nup, nu = _normalized_unit_price(price, r, pq, pu)
        reasons = set(base_reasons)
        is_ceil = pt == "nppa_ceiling_price"
        prices.append({
            "id": ids.price_id(rid, pt), "medicine_id": mid_of[r["canonical_key"]], "product_id": prod["id"] if prod else None,
            "source_id": ds_id[s], "source_record_id": rid, "price": _num(price), "currency": "INR", "price_type": pt,
            "price_basis": r.get("price_basis") or "unspecified", "price_unit": r.get("price_unit"),
            "price_unit_quantity": _num(r.get("price_unit_quantity")),
            "pack_content_quantity": _num(r.get("pack_content_quantity")), "pack_content_unit": r.get("pack_content_unit"),
            "normalized_unit_price": _num(nup), "normalized_unit": nu, "tax_status": TAX[s],
            "raw_price_text": r.get("raw_price_text") or "", "raw_price_unit_text": r.get("raw_price_unit_text"),
            "price_unit_completed": bool(r.get("price_unit_completed")),
            "price_unit_completion_source": r.get("price_unit_completion_source"),
            "price_status": r.get("price_status") or "listed", "history_status": "single",
            "nlem_version": r.get("nlem_version"), "source_order_number": r.get("source_order_number"),
            "source_date": r.get("source_date"), "order_refs": r.get("order_refs") or [],
            "raw_so_number": r.get("raw_so_number"), "raw_so_date": r.get("raw_so_date"), "strict_key": r["strict_key"],
            "history_group_key": None,
            "raw_formulation": r.get("raw_formulation") if is_ceil else None,
            "raw_dosage_strength": r.get("raw_dosage_strength") if is_ceil else None,
            "corroborated_by_psd": rid in corroborated, "_reasons": reasons, "source_page": r.get("source_page"),
            "source_row": r["source_row"], "source_serial": r["source_serial"], "dataset_version": dver,
            "last_dataset_version": dver, "_rec": r, "_identity_key": r.get("_identity_key")})
    hist = rs.assign_history(prices)
    by_price_rec = {p["source_record_id"]: p for p in prices}
    for later, earlier, lt in hist["links"]:
        links.append(rs.link_row(later["source_record_id"], earlier["source_record_id"], lt))
        if lt == "probable_duplicate":
            later["_rec"]["duplicate_status"] = "probable_duplicate"
            later["_rec"]["duplicate_of"] = earlier["source_record_id"]
    # product review reasons pick up price-level resolve reasons
    for prod in products:
        p = by_price_rec.get(prod["source_record_id"])
        if p:
            prod["_reasons"] |= p["_reasons"] & {"history_ungroupable_unit_unresolved", "within_source_conflict",
                                                 "probable_duplicate", "conflicting_price"}
    for row in products + prices:
        row["review_reasons"] = sorted(row.pop("_reasons"))
        row["needs_review"] = bool(row["review_reasons"])
    for row in products + prices:
        m = medicines[row["_rec"]["canonical_key"]]
        if row["needs_review"]:
            m["needs_review"] = True
            m["review_reasons"] |= set(row["review_reasons"])
    for m in medicines.values():
        m["review_reasons"] = sorted(m["review_reasons"])
    # dedupe links (unique triple)
    seen_l, links_u = set(), []
    for lk in sorted(links, key=lambda x: x["id"]):
        if lk["id"] not in seen_l:
            seen_l.add(lk["id"])
            links_u.append(lk)

    # ---------------- source records + buckets ----------------
    produced = {p["source_record_id"]: p for p in products}
    sr_rows, buckets = [], {}
    for s in config.SOURCE_ORDER:
        for r in recs[s]:
            rid = r["source_record_id"]
            rows_prod = [x for x in (produced.get(rid), by_price_rec.get(rid)) if x]
            if r["extraction_status"] == "failed":
                bucket = "rejected"
            elif r.get("duplicate_status") == "exact_duplicate":
                bucket = "duplicate_exact"
            elif s == "pharma_sahi_daam" and r["psd_disposition"] == "validation_only":
                bucket = "validation_only"
            elif not rows_prod:
                bucket = "review_only"
            elif any(x["needs_review"] for x in rows_prod):
                bucket = "review_loaded"
            else:
                bucket = "accepted"
            r["_bucket"] = bucket
            buckets.setdefault(s, {}).setdefault(bucket, 0)
            buckets[s][bucket] += 1
            all_reasons = sorted(set(r["reasons"]) | set(r["_blocking"]) |
                                 {rr for x in rows_prod for rr in x["review_reasons"]})
            norm_status = {"rejected": "failed", "review_only": "needs_review"}.get(bucket)
            if norm_status is None:
                norm_status = "normalized_with_warnings" if all_reasons else "normalized"
            val_status = "invalid" if bucket in ("rejected", "review_only") else ("warning" if all_reasons else "valid")
            if r["extraction_method"] == "ocr":
                conf = D(r["ocr_confidence"]) if r.get("ocr_confidence") else Decimal("0")
            else:
                conf = Decimal("1.0") if not all_reasons else (Decimal("0.5") if bucket in ("review_only", "rejected")
                                                               else Decimal("0.9"))
            raw_safe, had = db_safe_json(r["raw_record"])
            parsed = {k: v for k, v in r.items() if k not in DROP_FROM_PARSED and not k.startswith("_")}
            parsed["bucket"] = bucket
            if parsed.get("components") == parsed.get("parsed_components"):
                parsed.pop("parsed_components", None)
            parsed_safe, _h = db_safe_json(parsed)
            raw_text, had2 = db_safe_text(r.get("raw_text"))
            sr_rows.append({
                "id": rid, "source_id": ds_id[s], "source_page": r.get("source_page"), "source_row": r["source_row"],
                "source_serial": r["source_serial"], "raw_record": raw_safe, "raw_text": raw_text,
                "raw_record_encoding": "nul_as_u2400" if (had or had2) else "verbatim", "record_hash": r["record_hash"],
                "parsed_record": parsed_safe, "extraction_method": r["extraction_method"],
                "ocr_confidence": _num(r.get("ocr_confidence")), "extraction_status": r["extraction_status"],
                "normalization_status": norm_status, "validation_status": val_status, "review_reasons": all_reasons,
                "duplicate_status": r.get("duplicate_status") or "unique", "duplicate_of": r.get("duplicate_of"),
                "confidence": str(min(conf, Decimal("1.0")).quantize(Decimal("0.001"))), "extracted_at": r["extracted_at"]})

    # NUL-safe curated text (raw_* columns mirror source cells)
    for row in products + prices:
        for k in list(row.keys()):
            if isinstance(row[k], str):
                row[k] = db_safe_text(row[k])[0]
    for row in prices:
        row["order_refs"] = db_safe_json(row["order_refs"])[0]

    aliases = [{k: r[k] for k in TABLES["ingredient_aliases"]} for r in vocab.rows("ingredient_aliases")]
    med_rows = [medicines[k] for k in sorted(medicines)]
    view_rows = master_view(med_rows, ingredients, products, prices, ds_rows)

    # ---------------- write staging ----------------
    st = staging()
    if st.exists():
        shutil.rmtree(st)
    out = {"data_sources": ds_rows, "source_records": sr_rows, "medicines": med_rows,
           "medicine_ingredients": sorted(ingredients, key=lambda x: (x["medicine_id"], x["component_order"])),
           "medicine_products": [_clean(p) for p in products], "medicine_prices": [_clean(p) for p in prices],
           "ingredient_aliases": aliases, "source_record_links": links_u}
    counts = {}
    for name, cols in TABLES.items():
        counts[name] = write_csv(st / f"{name}.csv", cols, out[name])
    counts["medicine_master_view"] = write_csv(st / "medicine_master_view.csv", MASTER_VIEW, view_rows)

    # ---------------- reports ----------------
    reports = build_reports(recs, o, n_completed, hist, buckets, products, prices, links_u, serial_gaps, dver, pver)
    from . import export_sql
    sql_path, ts_count = export_sql.export(out, dver, pver, st / "import")
    from . import validate
    vres = validate.validate_dir(st, sql_path, ts_count, recs, o, buckets, ing_rep, entries, reports, out)
    write_json(config.REPORTS / "validation_report.json", vres["report"])
    write_json(config.REPORTS / "quality_gates.json", vres["gates"])
    print_summary(recs, buckets, reports)
    if vres["errors"]:
        log.error("validation failed (%d error checks); nothing promoted; staging kept at %s", vres["errors"], st)
        return 1
    if stage_only:
        return 0
    promote(st, dver, pver, entries, counts, {s: len(recs[s]) for s in config.SOURCE_ORDER})
    log.info("Build complete: dataset_version=%s", dver)
    return 0


def _clean(row: dict) -> dict:
    return {k: v for k, v in row.items() if not k.startswith("_")}


def master_view(meds, ingredients, products, prices, ds_rows) -> list[dict]:
    ds = {d["id"]: d for d in ds_rows}
    mid = {m["id"]: m for m in meds}
    ing: dict[str, list] = {}
    for i in sorted(ingredients, key=lambda x: (x["medicine_id"], x["component_order"])):
        if i["is_active"]:
            ing.setdefault(i["medicine_id"], []).append(
                {"name": i["ingredient_name"], "base": i["base_ingredient_name"], "strength_value": i["strength_value"],
                 "strength_unit": i["strength_unit"], "concentration_value": i["concentration_value"],
                 "concentration_unit": i["concentration_unit"], "release_type": i["release_type"]})
    prod = {p["id"]: p for p in products}

    def mcols(m):
        out = {k: m[k] for k in VIEW_M if k in m}
        out["medicine_needs_review"] = m["needs_review"]
        return out

    def prcols(pr):
        if not pr:
            return {k: None for k in VIEW_PR}
        out = {k: pr.get(k) for k in VIEW_PR}
        out["product_strict_key"] = pr["strict_key"]
        out["product_needs_review"] = pr["needs_review"]
        out["product_review_reasons"] = pr["review_reasons"]
        return out

    def pcols(p):
        if not p:
            return {k: None for k in VIEW_P}
        out = {k: p.get(k) for k in VIEW_P}
        out["price_strict_key"] = p["strict_key"]
        out["price_needs_review"] = p["needs_review"]
        out["price_review_reasons"] = p["review_reasons"]
        return out

    def dscols(d, p, pr, m):
        if not d:
            return {k: None for k in VIEW_DS}
        return {"source_code": d["source_code"], "source_name": d["source_name"], "source_role": d["source_role"],
                "is_current": d["is_current"], "source_file": d["source_file"],
                "source_page": (p or {}).get("source_page") if p else (pr or {}).get("source_page"),
                "source_row": (p or {}).get("source_row") if p else (pr or {}).get("source_row"),
                "source_serial": (p or {}).get("source_serial") if p else (pr or {}).get("source_serial"),
                "dataset_version": (p or pr or m)["last_dataset_version"]}

    rows = []
    for p in sorted(prices, key=lambda x: x["id"]):
        m = mid[p["medicine_id"]]
        pr = prod.get(p["product_id"]) if p["product_id"] else None
        rows.append({"price_id": p["id"], "product_id": pr["id"] if pr else None, "medicine_id": m["id"], **mcols(m),
                     "ingredients": ing.get(m["id"]), **prcols(pr), **pcols(p), **dscols(ds[p["source_id"]], p, pr, m)})
    priced = {p["product_id"] for p in prices if p["product_id"]}
    for pr in sorted(products, key=lambda x: x["id"]):
        if pr["id"] in priced:
            continue
        m = mid[pr["medicine_id"]]
        rows.append({"price_id": None, "product_id": pr["id"], "medicine_id": m["id"], **mcols(m),
                     "ingredients": ing.get(m["id"]), **prcols(pr), **pcols(None), **dscols(ds[pr["source_id"]], None, pr, m)})
    with_rows = {p["medicine_id"] for p in prices} | {p["medicine_id"] for p in products}
    for m in meds:
        if m["id"] in with_rows:
            continue
        rows.append({"price_id": None, "product_id": None, "medicine_id": m["id"], **mcols(m),
                     "ingredients": ing.get(m["id"]), **prcols(None), **pcols(None), **dscols(None, None, None, m)})
    return rows


def build_reports(recs, o, n_completed, hist, buckets, products, prices, links, serial_gaps, dver, pver) -> dict:
    R = config.REPORTS
    # §13.3 data-quality report
    nrep = {"dataset_version": dver, "pipeline_version": pver, "generated_at": config.RUN_TS, "sources": {}}
    req_fields = {"jan_aushadhi": config.JA_HEADER, "nppa_ceiling": config.CEILING_HEADER,
                  "nppa_retail": config.RETAIL_HEADER, "pharma_sahi_daam": config.PSD_COLUMNS}
    ing = read_json(R / "ingestion_report.json")
    for s in config.SOURCE_ORDER:
        rs_ = recs[s]
        b = buckets.get(s, {})
        fam: dict[str, dict] = {k: {} for k in ("ocr_issues", "normalization_issues", "price_parsing_issues",
                                                "date_parsing_issues", "company_parsing_issues")}
        for r in rs_:
            for rr in set(r["reasons"]) | set(r.get("_blocking", [])):
                key = config.ISSUE_KEYS[config.REASON_FAMILY.get(rr, "normalization")]
                fam[key][rr] = fam[key].get(rr, 0) + 1
        if s != "pharma_sahi_daam":
            fam["ocr_issues"] = {}
        missing = {}
        for f in req_fields[s]:
            missing[f] = sum(1 for r in rs_ if not (r["raw_record"].get(f) or "").strip())
        si = ing["sources"][s]
        nrep["sources"][s] = {
            "source_file": config.SOURCES[s]["file"], "file_sha256": si["manifest_entry"]["sha256"],
            "pages_total": si.get("pages_total"), "pages_processed": si.get("pages_ok"),
            "rows_extracted": len(rs_), "records_accepted": b.get("accepted", 0),
            "records_review_loaded": b.get("review_loaded", 0), "records_review_only": b.get("review_only", 0),
            "records_review": b.get("review_loaded", 0) + b.get("review_only", 0),
            "records_validation_only": b.get("validation_only", 0), "records_rejected": b.get("rejected", 0),
            "duplicates": {"exact": b.get("duplicate_exact", 0),
                           "probable": sum(1 for p in prices if p["_rec"]["source_code"] == s
                                           and p["history_status"] == "probable_duplicate")},
            "missing_values": missing, **fam,
            "history_ungroupable_unit_unresolved": hist["history_ungroupable_unit_unresolved"].get(s, 0)}
    # extra descriptive stats
    nrep["summary"] = summary_stats(recs, products, prices, links, n_completed)
    write_json(R / "normalization_report.json", nrep)

    # overlap report
    st = o["stats"]
    by_pass: dict[str, int] = {}
    for p in o["pairs"]:
        by_pass[p["pass"]] = by_pass.get(p["pass"], 0) + 1
    matched_c = {p["ceiling"]["source_record_id"] for p in o["pairs"]}
    matched_p = {p["psd"]["source_record_id"] for p in o["pairs"]}
    only_psd = [r for r in recs["pharma_sahi_daam"] if r["source_record_id"] not in matched_p]
    only_c = [r for r in recs["nppa_ceiling"] if r["source_record_id"] not in matched_c]

    def cnt(rows, f):
        d: dict[str, int] = {}
        for r in rows:
            k = f(r) or "null"
            d[k] = d.get(k, 0) + 1
        return dict(sorted(d.items()))
    cand, fin = {}, {}
    for r in recs["pharma_sahi_daam"]:
        cand[r["psd_candidate_disposition"]] = cand.get(r["psd_candidate_disposition"], 0) + 1
        fin[r["psd_disposition"]] = fin.get(r["psd_disposition"], 0) + 1
    hyp = "SECONDARY VALIDATION SOURCE + HISTORICAL SOURCE"
    orep = {
        "total_psd": st["total_psd"], "total_ceiling": st["total_ceiling"], "exact": by_pass.get("P1", 0),
        "exact_truncated_unit": by_pass.get("P2", 0),
        "near": {"total": sum(by_pass.get(k, 0) for k in ("P3", "P4", "P5")), "P3_alias": by_pass.get("P3", 0),
                 "P4_formulation_ocr": by_pass.get("P4", 0), "P5_strength_ocr": by_pass.get("P5", 0)},
        "only_in_psd": {"total": len(only_psd), "by_so_number": cnt(only_psd, lambda r: r.get("source_order_number")),
                        "by_so_date": cnt(only_psd, lambda r: r.get("source_date"))},
        "only_in_ceiling": {"total": len(only_c), "by_nlem_version": cnt(only_c, lambda r: r.get("nlem_version")),
                            "by_so_number": cnt(only_c, lambda r: r.get("source_order_number"))},
        "conflicting_price": by_pass.get("P6", 0), "conflicting_so": by_pass.get("P7", 0),
        "ceiling_coverage": st["ceiling_coverage"], "psd_coverage": st["psd_coverage"],
        "ocr_field_accuracy": o["accuracy"], "mean_psd_record_confidence": st["mean_confidence"],
        "psd_blocking_share": st["blocking_share"], "serial_gaps": len(serial_gaps),
        "ceiling_units_completed_via_psd": n_completed,
        "dosage_form_from_compact": sum(1 for r in recs["pharma_sahi_daam"] if "dosage_form_from_compact" in r["reasons"]),
        "candidate_disposition_counts": dict(sorted(cand.items())), "disposition_counts": dict(sorted(fin.items())),
        "rule_fired": o["rules"], "rule_inputs": st, "source_role": o["source_role"],
        "recommendation": o["recommendation"], "ceiling_newest_so_date": o["ceiling_newest_so_date"],
        "working_hypothesis": hyp, "hypothesis_confirmed": o["recommendation"] == hyp,
        "unmatched_ceiling_records": [{"page": r["source_page"], "row": r["source_row"], "sl_no": r["source_serial"],
                                       "formulation": r.get("formulation"), "dosage_strength": r.get("dosage_strength")}
                                      for r in only_c] if o["rules"].get("R2") != "fired" else None,
    }
    write_json(R / "pharma_sahi_daam_overlap.json", orep)
    pair_by_psd = {p["psd"]["source_record_id"]: p for p in o["pairs"]}
    orows = []
    for r in sorted(recs["pharma_sahi_daam"], key=lambda r: int(r["source_serial"])):
        p = pair_by_psd.get(r["source_record_id"])
        c = p["ceiling"] if p else None
        orows.append({"psd_page": r["source_page"], "psd_row": r["source_row"], "psd_serial": r["source_serial"],
                      "ceiling_page": c["source_page"] if c else None, "ceiling_row": c["source_row"] if c else None,
                      "ceiling_sl_no": c["source_serial"] if c else None, "pass": p["pass"] if p else None,
                      "classification": p["classification"] if p else "only_in_psd",
                      "differing_fields": p["differing_fields"] if p else [],
                      "candidate_disposition": r["psd_candidate_disposition"], "disposition": r["psd_disposition"],
                      "formulation": r.get("formulation"), "dosage_strength": r.get("dosage_strength"),
                      "price": r.get("price"), "so_number": r.get("source_order_number"), "so_date": r.get("source_date")})
    write_csv(R / "pharma_sahi_daam_overlap.csv", list(orows[0].keys()) if orows else ["psd_page"], orows)

    # OCR review
    ocr_rows = []
    for r in recs["pharma_sahi_daam"]:
        for x in r.get("ocr_reasons", []):
            col = x["field"]
            ocr_rows.append({"source": "pharma_sahi_daam", "page": r["source_page"], "row": r["source_row"],
                             "serial": r["source_serial"], "field": col,
                             "raw_text": (r["raw_record"].get(col) if col in r["raw_record"] else None),
                             "parsed_text": r["ocr_clean"].get(col), "ocr_confidence":
                                 (r["raw_record"].get("cell_confidence") or {}).get(col),
                             "reason": x["reason"],
                             "action": "inferred_from_sequence" if col == "S.No." and x["reason"].startswith("serial")
                             else "none"})
        for rr in ("psd_only_current_so", "psd_only_not_loaded"):
            if rr in r["reasons"] and r["psd_disposition"] == "review_only":
                ocr_rows.append({"source": "pharma_sahi_daam", "page": r["source_page"], "row": r["source_row"],
                                 "serial": r["source_serial"], "field": "record", "raw_text": r.get("raw_text"),
                                 "parsed_text": r.get("canonical_key"), "ocr_confidence": r.get("ocr_confidence"),
                                 "reason": rr, "action": "none"})
    for g in serial_gaps:
        for s_ in g["missing"]:
            ocr_rows.append({"source": "pharma_sahi_daam", "page": g["page"], "row": None, "serial": s_,
                             "field": "record", "raw_text": None, "parsed_text": None, "ocr_confidence": None,
                             "reason": "row_missing", "action": "none"})
    ocols = ["source", "page", "row", "serial", "field", "raw_text", "parsed_text", "ocr_confidence", "reason", "action"]
    write_csv(R / "ocr_review_required.csv", ocols, ocr_rows)

    # review queue
    rq = []
    for s in config.SOURCE_ORDER:
        for r in recs[s]:
            if r["_bucket"] in ("review_only", "review_loaded", "rejected"):
                rr = sorted(set(r["reasons"]) | set(r["_blocking"]))
                excerpt = (r.get("raw_text") or json.dumps(r["raw_record"], ensure_ascii=False))[:240]
                rq.append({"source": s, "page": r.get("source_page"), "row": r["source_row"], "serial": r["source_serial"],
                           "bucket": r["_bucket"], "blocking": "|".join(r["_blocking"]), "reasons": "|".join(rr),
                           "raw_excerpt": db_safe_text(excerpt)[0]})
    write_csv(R / "review_queue.csv", ["source", "page", "row", "serial", "bucket", "blocking", "reasons", "raw_excerpt"], rq)

    # duplicate report
    dup = []
    for s in config.SOURCE_ORDER:
        for r in recs[s]:
            if r.get("duplicate_status") in ("exact_duplicate", "probable_duplicate", "cross_source_duplicate"):
                dup.append({"record_id": r["source_record_id"], "source": s, "page": r.get("source_page"),
                            "row": r["source_row"], "serial": r["source_serial"], "status": r["duplicate_status"],
                            "duplicate_of": r.get("duplicate_of"), "group_key": r.get("record_hash"),
                            "differing_fields": ""})
    for p in prices:
        if p["history_status"] == "conflicting":
            dup.append({"record_id": p["source_record_id"], "source": p["_rec"]["source_code"],
                        "page": p.get("source_page"), "row": p["source_row"], "serial": p["source_serial"],
                        "status": "conflicting_record", "duplicate_of": None, "group_key": p["history_group_key"],
                        "differing_fields": "price"})
    write_csv(R / "duplicate_report.csv", ["record_id", "source", "page", "row", "serial", "status", "duplicate_of",
                                           "group_key", "differing_fields"], dup)

    # spelling variants (suggestions only, never applied) and company variants
    names = sorted({c["base_ingredient_name"] for s in config.SOURCE_ORDER for r in recs[s]
                    for c in r.get("components", []) if c.get("is_active") and len(c["base_ingredient_name"]) >= 5})
    sv = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if b[:3] != a[:3]:
                break
            if abs(len(a) - len(b)) <= 2 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.90:
                sv.append({"name_a": a, "name_b": b, "ratio": round(difflib.SequenceMatcher(None, a, b).ratio(), 3),
                           "applied": False})
    write_csv(R / "possible_spelling_variants.csv", ["name_a", "name_b", "ratio", "applied"], sv)
    comp: dict[str, set] = {}
    for p in products:
        for k in ("manufacturer_key", "marketing_company_key"):
            if p.get(k):
                comp.setdefault(legal_form_free(p[k]), set()).add(p[k])
    cv = [{"legal_form_free_key": k, "variants": "|".join(sorted(v)), "count": len(v)}
          for k, v in sorted(comp.items()) if len(v) > 1]
    write_csv(R / "company_variants.csv", ["legal_form_free_key", "variants", "count"], cv)
    return {"normalization": nrep, "overlap": orep, "ocr_review_rows": ocr_rows, "review_queue": rq}


def summary_stats(recs, products, prices, links, n_completed) -> dict:
    def c(it):
        d: dict = {}
        for x in it:
            d[str(x)] = d.get(str(x), 0) + 1
        return dict(sorted(d.items()))
    ja = recs["jan_aushadhi"]
    retail = recs["nppa_retail"]
    ceil = recs["nppa_ceiling"]
    return {
        "jan_aushadhi": {
            "unique_drug_codes": len({r.get("drug_code") for r in ja}),
            "unique_normalized_names": len({r.get("normalized_name") for r in ja}),
            "raw_group_names": len({r.get("raw_group_name") for r in ja}),
            "case_unified_group_names": len({r.get("group_name") for r in ja}),
            "product_category": c(r.get("product_category") for r in ja),
            "zero_mrp": sum(1 for r in ja if "zero_mrp" in r["reasons"]),
            "repeated_generic_names": {k: v for k, v in c(r["raw_record"]["Generic Name"] for r in ja).items() if v > 1},
        },
        "nppa_ceiling": {
            "price_basis": c(r.get("price_basis") for r in ceil), "price_unit": c(r.get("price_unit") for r in ceil),
            "truncated_units": sum(1 for r in ceil if r.get("price_unit_truncated")),
            "completion_source": c(r.get("price_unit_completion_source") for r in ceil if r.get("price_unit_truncated")),
            "unresolved_units": sum(1 for r in ceil if "price_unit_truncated_unresolved" in r["reasons"]),
            "completed_via_psd": n_completed,
            "so_x_date": c(f"{r.get('source_order_number')} {r.get('source_date')}" for r in ceil),
            "nlem_version": c(r.get("nlem_version") for r in ceil),
        },
        "nppa_retail": {
            "raw_manufacturers": len({r.get("raw_manufacturer") for r in retail}),
            "manufacturer_keys": len({r.get("manufacturer_key") for r in retail}),
            "raw_marketing_companies": len({r.get("raw_marketing_company") for r in retail}),
            "marketing_company_keys": len({r.get("marketing_company_key") for r in retail}),
            "so_date_year": c((r.get("source_date") or "none")[:4] for r in retail),
            "price_basis": c(r.get("price_basis") for r in retail),
            "withdrawn": sum(1 for r in retail if r.get("price_status") == "withdrawn"),
            "column_shift": sum(1 for r in retail if "column_shift_suspected" in r["reasons"]),
        },
        "combined": {
            "price_rows_by_type": c(p["price_type"] for p in prices),
            "price_rows_by_history_status": c(f"{p['price_type']}:{p['history_status']}" for p in prices),
            "links_by_type": c(lk["link_type"] for lk in links),
            "unique_products_by_source": {s: len({p["product_identity_key"] for p in products
                                                  if p["_rec"]["source_code"] == s}) for s in ("jan_aushadhi", "nppa_retail")},
            "product_listings_by_source": c(p["_rec"]["source_code"] for p in products),
        },
    }


def print_summary(recs, buckets, reports):
    tot = [0, 0, 0]
    for s in config.SOURCE_ORDER:
        n = reports["normalization"]["sources"][s]
        x, y, z = n["rows_extracted"], n["records_review"], n["duplicates"]["exact"] + n["duplicates"]["probable"]
        tot = [tot[0] + x, tot[1] + y, tot[2] + z]
        log.info("%s: Records extracted: %d | Records requiring review: %d | Duplicates: %d", s, x, y, z)
    log.info("TOTAL: Records extracted: %d", tot[0])
    log.info("TOTAL: Records requiring review: %d", tot[1])
    log.info("TOTAL: Duplicates: %d", tot[2])


def promote(st: Path, dver: str, pver: str, entries: dict, counts: dict, records: dict) -> None:
    P = config.PROCESSED
    P.mkdir(parents=True, exist_ok=True)
    mp = P / "manifest.json"
    if mp.exists():
        import os
        for n in range(5):
            try:
                os.replace(mp, P / "manifest.prev.json")
                break
            except PermissionError:
                import time
                time.sleep(0.1 * 2 ** n)
    outputs = []
    files = [f"{n}.csv" for n in PROMOTE_ORDER] + [f"import/medicine_import_{dver}.sql"]
    for f in files:
        data = (st / f).read_bytes()
        atomic_write(P / f, data)
        outputs.append({"file": f, "kind": "sql" if f.endswith(".sql") else "csv",
                        "rows": counts.get(f[:-4]) if f.endswith(".csv") else None,
                        "sha256": sha256_file(P / f), "sha256_content": content_hash(P / f)})
    manifest = {"dataset_version": dver, "pipeline_version": pver, "generated_at": config.RUN_TS, "run_ts": config.RUN_TS,
                "sources": [{"source_code": s, "file": config.SOURCES[s]["file"], "sha256": e["sha256"], "size": e["size"],
                             "pages": e.get("page_count"), "records": records.get(s)} for s, e in entries.items()],
                "outputs": outputs}
    atomic_write(mp, to_json_bytes(manifest))
    # the manifest is committed: import SQL of earlier dataset versions is no longer referenced
    for old in (P / "import").glob("medicine_import_*.sql"):
        if old.name != f"medicine_import_{dver}.sql":
            old.unlink(missing_ok=True)
    shutil.rmtree(st, ignore_errors=True)


def run_export_only() -> int:
    """Debug: regenerate .staging/import from the staged CSVs and parse it; never promotes."""
    st = staging()
    if not (st / "data_sources.csv").exists():
        log.error("no staging data; run build")
        return 1
    from . import export_sql
    out = {n: read_csv(st / f"{n}.csv") for n in TABLES}
    for n, rows in out.items():
        export_sql.coerce_csv_rows(n, rows)
    ds = out["data_sources"][0]
    path, _n = export_sql.export(out, ds["dataset_version"], ds["pipeline_version"], st / "import")
    return 0 if export_sql.parse_ok(path) else 1
