"""normalize stage: sidecar freshness check, then per-record normalization -> intermediate/normalized/*.jsonl."""
from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal

from .. import config, hashing, ids
from ..checkpoint import read_progress
from ..io_utils import read_csv, read_json, sha256_file, write_csv, write_json
from ..log import get_logger
from ..normalize import vocab
from ..normalize.canonical import build_canonical_key, build_strict_key, render_canonical_name, search_fields
from ..normalize.category import classify_product_category, non_medicine_dosage_form
from ..normalize.company import normalize_company_name
from ..normalize.dates import parse_so_date
from ..normalize.dosage_form import normalize_dosage_form
from ..normalize.ingredients import parse_ceiling_composition, parse_free_composition
from ..normalize.names import extract_brand_name, normalize_name
from ..normalize.ocr_checks import ocr_clean, suspicious
from ..normalize.pack import normalize_pack_size
from ..normalize.price import (ceiling_unit_text, complete_truncated_unit, parse_price, parse_price_unit)
from ..normalize.release import combine_release, release_types_in
from ..normalize.so import pair_orders, parse_so_number
from ..normalize.text import clean_cell_text, rejoin_wrapped_lines

log = get_logger("normalize")


class IntermediateStale(Exception):
    pass


def check_sidecars(manifest_entries: dict) -> None:
    for s in config.SOURCE_ORDER:
        csv_p = config.INTERMEDIATE / f"{s}_raw.csv"
        meta_p = config.INTERMEDIATE / f"{s}_raw.meta.json"
        if not meta_p.exists() or not csv_p.exists():
            raise IntermediateStale(f"intermediate_stale: {s} sidecar or CSV missing")
        meta = read_json(meta_p)
        cur = manifest_entries.get(s)
        if not cur or meta["file_sha256"] != cur["sha256"]:
            raise IntermediateStale(f"intermediate_stale: {s} file_sha256")
        if meta["extractor_version"] != hashing.extractor_version(s):
            raise IntermediateStale(f"intermediate_stale: {s} extractor_version")
        if meta["csv_sha256"] != sha256_file(csv_p):
            raise IntermediateStale(f"intermediate_stale: {s} csv_sha256")
        prog = read_progress(s)
        if prog is None or prog.get("pending", 1) != 0:
            raise IntermediateStale(f"intermediate_stale: {s} pending pages")


def record_hash(raw: dict) -> str:
    """SHA-256 of canonical JSON of raw_record minus the printed serial (Level-1 duplicate detection)."""
    r = {k: v for k, v in raw.items() if k not in ("Sr No", "SL No", "S.No", "S.No.", "cell_confidence")}
    return hashlib.sha256(json.dumps(r, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _lines(s: str | None) -> list[str]:
    t, _f = clean_cell_text(s)
    return t.split("\n") if t else []


def _jsonable(o):
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    return o


# ------------------------------------------------------------------------------------------ lexicons

def build_lexicons(raw_rows: dict[str, list[dict]]) -> tuple[frozenset, frozenset]:
    """(rejoin lexicon, ingredient base lexicon). Built only from clean text (JA, ceiling interior tokens, vocab)."""
    words: set[str] = set()
    for r in raw_rows["jan_aushadhi"]:
        rec = json.loads(r["raw_record"])
        words |= set(re.findall(r"[a-z]{2,}", (rec.get("Generic Name") or "").lower()))
    for r in raw_rows["nppa_ceiling"]:
        rec = json.loads(r["raw_record"])
        for col in ("Formulation", "Dosage & Strength"):
            for ln in (rec.get(col) or "").split("\n"):
                toks = re.findall(r"[A-Za-z]+", ln)
                for t in toks[1:-1]:          # tokens that do not touch a line edge
                    if len(t) >= 2:
                        words.add(t.lower())
    for name in ("company_tokens", "stopwords"):
        words |= set(vocab.column_set(name, list(vocab.rows(name)[0].keys())[0]))
    for r in vocab.rows("dosage_forms"):
        words |= set(re.findall(r"[a-z]+", r["pattern"].lower()))
    for r in vocab.rows("release_types"):
        words |= set(re.findall(r"[a-z]+", r["pattern"].lower()))
    rejoin = frozenset(words)
    # ingredient base lexicon: single words + bigrams of clean names (ceiling + JA)
    base: set[str] = set()
    for r in raw_rows["nppa_ceiling"]:
        rec = json.loads(r["raw_record"])
        f = rejoin_wrapped_lines(_lines(rec.get("Formulation")), rejoin)
        for part in re.split(r"\+|\([A-E]\)|,", f):
            n = re.sub(r"[^a-z0-9\- ]", " ", part.lower()).strip()
            n = re.sub(r"\s+", " ", n)
            if n:
                base.add(n)
    for w in words:
        base.add(w)
    return rejoin, frozenset(base)


# ------------------------------------------------------------------------------------------ per source

def _common(r: dict) -> dict:
    raw = json.loads(r["raw_record"])
    page = int(r["source_page"]) if r["source_page"] else None
    row = int(r["source_row"])
    rid = ids.source_record_id(r["file_sha256"], page, row)
    return {"source_record_id": rid, "source_code": r["source_code"], "file_sha256": r["file_sha256"],
            "source_page": page, "source_row": row, "source_serial": r["source_serial"], "raw_record": raw,
            "raw_text": r["raw_text"] or None, "record_hash": record_hash(raw),
            "extraction_method": r["extraction_method"],
            "ocr_confidence": r["ocr_confidence"] or None, "extraction_status": r["extraction_status"],
            "extraction_warnings": json.loads(r["extraction_warnings"] or "[]"), "extracted_at": r["extracted_at"],
            "reasons": [], "flags": []}


def _finish_identity(out: dict, comps: list[dict], df: dict, release: str, display_name: str, group=None):
    nn = normalize_name(display_name)["normalized_name"]
    cat = classify_product_category(nn, group, comps, df["dosage_form"])
    category = cat["product_category"]
    form = df["dosage_form"]
    if category != "medicine":
        form = non_medicine_dosage_form(category, form if form != "other" else None)
        release = "not_specified"
    else:
        if form in ("other",):
            out["reasons"].append("dosage_form_missing" if "dosage_form_missing" in df["flags"] else "dosage_form_unknown")
    out.update(product_category=category, product_subcategory=cat["product_subcategory"],
               category_rule_id=cat["rule_id"], dosage_form=form, dosage_form_detail=df.get("dosage_form_detail"),
               route=df.get("route") if category == "medicine" else None, release_type=release,
               normalized_name=nn)
    if category == "unknown":
        out["reasons"].append("category_unknown")
    if category == "medicine" and not any(c["is_active"] for c in comps):
        out["reasons"].append("no_active_ingredient")
    out["components"] = comps if category == "medicine" else []
    out["parsed_components"] = comps
    out["canonical_key"] = build_canonical_key(comps, form, release, category, nn)
    out["strict_key"] = build_strict_key(comps, form, release, category, nn)
    out["canonical_name"] = render_canonical_name(comps, form, release, category, display_name)
    out.update(search_fields(out["components"], form, release, out["canonical_name"]))
    for c in comps:
        if c.get("alias_applied"):
            out["reasons"].append("alias_applied")
            break


def _apply_unassigned_raw(comps: list[dict], raw_strength_text: str, flags: list[str]):
    """When strengths could not be assigned, put the compact raw strength text into the key (never merge)."""
    if "strength_count_mismatch" in flags or "strength_unparsed" in flags:
        compact = re.sub(r"[^a-z0-9.%/]", "", (raw_strength_text or "").lower())
        for c in comps:
            if c["strength_value"] is None:
                c["raw_strength_unassigned"] = compact


def norm_ja(r: dict, lex, base_lex) -> dict:
    out = _common(r)
    rec = out["raw_record"]
    name, _f = clean_cell_text(rec.get("Generic Name"))
    name = re.sub(r"\s+", " ", name)
    group = re.sub(r"\s+", " ", rec.get("Group Name") or "").strip()
    out.update(drug_code=rec.get("Drug Code"), raw_product_name=rec.get("Generic Name"),
               raw_composition=rec.get("Generic Name"), raw_mrp=rec.get("MRP"),
               raw_pack_description=rec.get("Unit Size"), raw_group_name=rec.get("Group Name"),
               group_name=group.lower(), product_name=name)
    if out["extraction_status"] == "failed":
        out["reasons"].append("extraction_failed")
        return out
    parsed = parse_free_composition(name, base_lex)
    comps = parsed["components"]
    _apply_unassigned_raw(comps, name, parsed["flags"])
    out["reasons"] += [f for f in parsed["flags"] if f in config.REASON_FAMILY]
    df = normalize_dosage_form(name)
    release = combine_release([c["release_type"] for c in comps]) if comps else "not_specified"
    if release == "not_specified":
        release = _medicine_release(name)
    _finish_identity(out, comps, df, release, name, group)
    pk = normalize_pack_size(rec.get("Unit Size"), out["dosage_form"])
    out.update(pack_quantity=pk["pack_quantity"], pack_unit=pk["pack_unit"], pack_container=pk["pack_container"],
               pack_flags=pk["flags"])
    for f in pk["flags"]:
        if f in ("pack_unparsed", "implicit_quantity_1"):
            out["reasons"].append(f)
    pr = parse_price(rec.get("MRP"), "jan_aushadhi")
    out.update(price=pr["price"], price_status=pr["price_status"], raw_price_text=rec.get("MRP"),
               price_basis="per_pack", price_unit="pack", price_unit_quantity=Decimal(1),
               pack_content_quantity=pk["pack_quantity"], pack_content_unit=pk["pack_unit"],
               raw_price_unit_text=rec.get("Unit Size"))
    out["reasons"] += [f for f in pr["flags"] if f in ("zero_mrp", "price_unparsed")]
    out["group_name"] = group.lower()
    return out


def _medicine_release(text: str) -> str:
    r = release_types_in(text)
    return r[0] if len(r) == 1 else ("mixed_release" if r else "not_specified")


def _so_and_dates(out: dict, so_raw: str | None, date_raw: str | None, upper):
    so = parse_so_number(so_raw)
    dt = parse_so_date(date_raw, upper)
    po = pair_orders(so["so_numbers"], dt["dates"])
    out.update(raw_so_number=so_raw, raw_so_date=date_raw, so_numbers=so["so_numbers"], so_dates=dt["dates"],
               order_refs=po["order_refs"], source_order_number=po["primary_so"], source_date=po["primary_date"])
    for f in so["flags"] + dt["flags"] + po["flags"]:
        out["reasons"].append(f)
    if not dt["dates"] or all(d is None for d in dt["dates"]):
        if "date_missing" not in out["reasons"]:
            out["reasons"].append("unparseable_date" if date_raw and date_raw.strip() else "date_missing")
        out["date_blocking"] = True


def _ceiling_price_unit(out: dict, cell: str | None, source: str):
    pr = parse_price(cell, source)
    out.update(price=pr["price"], price_status=pr["price_status"], raw_price_text=cell)
    out["reasons"] += [f for f in pr["flags"] if f in ("price_unparsed", "price_withdrawn")]
    unit_text, truncated = ceiling_unit_text(cell)
    unit_text = re.sub(r"^(e|ea|eac)\b\.?", "Each", unit_text, flags=re.I)
    out["raw_price_unit_text"] = unit_text
    out["price_unit_truncated"] = truncated
    out["price_unit_completed"] = False
    out["price_unit_completion_source"] = None
    if truncated:
        comp = complete_truncated_unit(unit_text)
        if comp["completed"]:
            out.update(price_basis="per_unit", price_unit=comp["unit"], price_unit_quantity=comp["quantity"],
                       pack_content_quantity=None, pack_content_unit=None, price_unit_completed=True,
                       price_unit_completion_source="prefix_vocab")
            out["reasons"].append("price_unit_completed")
        else:
            out.update(price_basis="unspecified", price_unit=None, price_unit_quantity=None,
                       pack_content_quantity=None, pack_content_unit=None, truncation_reason=comp["reason"])
            out["reasons"].append("price_unit_truncated_unresolved")
    else:
        pu = parse_price_unit(unit_text, source)
        out.update(price_basis=pu["price_basis"], price_unit=pu["price_unit"],
                   price_unit_quantity=pu["price_unit_quantity"], pack_content_quantity=pu["pack_content_quantity"],
                   pack_content_unit=pu["pack_content_unit"])
        out["reasons"] += [f for f in pu["flags"] if f in config.REASON_FAMILY]


def norm_ceiling(r: dict, lex, base_lex, doc_date) -> dict:
    out = _common(r)
    rec = out["raw_record"]
    audit: list = []
    F = rejoin_wrapped_lines(_lines(rec.get("Formulation")), lex, audit)
    D = rejoin_wrapped_lines(_lines(rec.get("Dosage & Strength")), lex, audit)
    out["rejoin_audit"] = audit
    out.update(raw_formulation=rec.get("Formulation"), raw_dosage_strength=rec.get("Dosage & Strength"),
               formulation=F, dosage_strength=D, nlem_version=(rec.get("NLEM Version") or "").strip() or None)
    parsed = parse_ceiling_composition(F, D, base_lex)
    comps = parsed["components"]
    _apply_unassigned_raw(comps, D, parsed["flags"])
    out["reasons"] += [f for f in parsed["flags"] if f in config.REASON_FAMILY]
    df = normalize_dosage_form(D)
    if df["dosage_form"] == "other":
        df2 = normalize_dosage_form(F)
        if df2["dosage_form"] != "other":
            df = df2
    release = combine_release([c["release_type"] for c in comps]) if comps else "not_specified"
    if release == "not_specified":
        release = _medicine_release(D + " " + F)
    _finish_identity(out, comps, df, release, F)
    _ceiling_price_unit(out, rec.get("Ceiling Price (Excluding Taxes) (Rs.)(Per Unit)"), "nppa_ceiling")
    _so_and_dates(out, rec.get("SO Number"), rec.get("SO Date"), doc_date)
    return out


def norm_retail(r: dict, lex, base_lex, doc_date, ingredient_tokens) -> dict:
    out = _common(r)
    rec = out["raw_record"]
    audit: list = []
    med = rejoin_wrapped_lines(_lines(rec.get("Medicines")), lex, audit)
    comp_text = rejoin_wrapped_lines(_lines(rec.get("Formulations")), lex, audit)
    out["rejoin_audit"] = audit
    flags_text = clean_cell_text(rec.get("Formulations"))[1]
    if flags_text.get("pdf_text_overflow") or clean_cell_text(rec.get("Medicines"))[1].get("pdf_text_overflow"):
        out["reasons"].append("pdf_text_overflow")
    out.update(raw_product_name=rec.get("Medicines"), raw_composition=rec.get("Formulations"), product_name=med,
               composition=comp_text)
    if out["extraction_status"] == "partial":
        out["reasons"].append("column_shift_suspected")
    manu = normalize_company_name(rec.get("Manufacturer Name"), lex, audit)
    mkt = normalize_company_name(rec.get("Marketing Company"), lex, audit)
    out.update(raw_manufacturer=rec.get("Manufacturer Name"), manufacturer=manu["company_name"],
               manufacturer_key=manu["company_key"], raw_marketing_company=rec.get("Marketing Company"),
               marketing_company=mkt["company_name"], marketing_company_key=mkt["company_key"])
    for f in set(manu["flags"] + mkt["flags"]):
        if f in ("company_missing", "company_line_rejoined"):
            out["reasons"].append(f)
    parsed = parse_free_composition(comp_text, base_lex)
    if not any(c["is_active"] for c in parsed["components"]):
        alt = parse_free_composition(med, base_lex)
        if any(c["is_active"] for c in alt["components"]):
            parsed = alt
    comps = parsed["components"]
    _apply_unassigned_raw(comps, comp_text, parsed["flags"])
    out["reasons"] += [f for f in parsed["flags"] if f in config.REASON_FAMILY]
    # dosage-form evidence precedence: lead-in, Medicines cell, countable Units
    cands = []
    if parsed.get("lead_form"):
        cands.append(normalize_dosage_form(parsed["lead_form"]))
    cands.append(normalize_dosage_form(med))
    units_df = normalize_dosage_form(rec.get("Units") or "")
    if units_df["dosage_form"] in ("tablet", "capsule", "suppository", "pessary", "lozenge", "sachet") or \
            re.search(r"\bvial|ampoule\b", (rec.get("Units") or "").lower()):
        cands.append(units_df if units_df["dosage_form"] != "other" else {**units_df, "dosage_form": "injection"})
    found = [c for c in cands if c["dosage_form"] != "other"]
    df = found[0] if found else cands[0]
    if len({c["dosage_form"] for c in found}) > 1:
        out["reasons"].append("dosage_form_conflict")
    release = combine_release([c["release_type"] for c in comps]) if comps else "not_specified"
    if release == "not_specified":
        release = _medicine_release(med + " " + comp_text)
    _finish_identity(out, comps, df, release, med)
    brand, basis = extract_brand_name(med, ingredient_tokens | {t for c in comps for t in
                                                                c["normalized_ingredient_name"].split()})
    out.update(brand_name=brand, brand_name_basis=basis)
    pr = parse_price(rec.get("Retail Prices (Rs.) (Exclusive Local Taxes/GST)"), "nppa_retail")
    out.update(price=pr["price"], price_status=pr["price_status"],
               raw_price_text=rec.get("Retail Prices (Rs.) (Exclusive Local Taxes/GST)"),
               price_embedded_unit_text=pr["embedded_unit_text"])
    out["reasons"] += [f for f in pr["flags"] if f in config.REASON_FAMILY]
    pu = parse_price_unit(rec.get("Units"), "nppa_retail")
    out.update(price_basis=pu["price_basis"], price_unit=pu["price_unit"], price_unit_quantity=pu["price_unit_quantity"],
               pack_content_quantity=pu["pack_content_quantity"], pack_content_unit=pu["pack_content_unit"],
               raw_price_unit_text=rec.get("Units"), price_unit_completed=False, price_unit_completion_source=None)
    out["reasons"] += [f for f in pu["flags"] if f in config.REASON_FAMILY]
    _so_and_dates(out, rec.get("SO NO"), rec.get("SO Date"), doc_date)
    return out


def norm_psd(r: dict, lex, base_lex, doc_date, ceiling_names: dict) -> dict:
    out = _common(r)
    rec = out["raw_record"]
    cells = {c: ocr_clean(rec.get(c)) for c in config.PSD_COLUMNS}
    out["ocr_clean"] = cells
    conf = rec.get("cell_confidence") or {}
    ocr_reasons: list[dict] = []
    for c in config.PSD_COLUMNS[1:]:
        v = conf.get(c)
        if v is not None and v < config.OCR_LOW_CONF:
            ocr_reasons.append({"field": c, "reason": "low_confidence"})
    for w in out["extraction_warnings"]:
        if w in ("serial_not_detected", "serial_low_confidence", "serial_ocr_mismatch", "row_segmentation_fallback"):
            ocr_reasons.append({"field": "S.No.", "reason": w})
    for field, col in (("strength", "Dosage Form & Strength"), ("price", "Ceiling Price"), ("so", "SO Number"),
                       ("date", "SO Date"), ("formulation", "Formulation")):
        for reason in suspicious(field, cells[col]):
            ocr_reasons.append({"field": col, "reason": reason, "blocking": field in ("strength", "price")})
    F, D = cells["Formulation"], cells["Dosage Form & Strength"]
    out.update(raw_formulation=rec.get("Formulation"), raw_dosage_strength=rec.get("Dosage Form & Strength"),
               formulation=F, dosage_strength=D, nlem_version=None)
    parsed = parse_ceiling_composition(F, D, base_lex)
    comps = parsed["components"]
    reconstructed = False
    for c in comps:
        key = re.sub(r"[^a-z0-9]", "", c["normalized_ingredient_name"])
        if key in ceiling_names and ceiling_names[key] != c["normalized_ingredient_name"]:
            from ..normalize.ingredients import normalize_ingredient
            ni = normalize_ingredient(ceiling_names[key], base_lex)
            c.update({k: ni[k] for k in ("normalized_ingredient_name", "base_ingredient_name", "salt_form")})
            reconstructed = True
        elif key not in ceiling_names and " " not in c["normalized_ingredient_name"] and len(key) > 14:
            ocr_reasons.append({"field": "Formulation", "reason": "spacing_unresolved"})
    if reconstructed:
        out["flags"].append("ocr_text_reconstructed_from=nppa_ceiling")
        out["reasons"].append("ocr_text_reconstructed")
    _apply_unassigned_raw(comps, D, parsed["flags"])
    out["reasons"] += [f for f in parsed["flags"] if f in config.REASON_FAMILY]
    df = normalize_dosage_form(D, source="pharma_sahi_daam")
    if "dosage_form_from_compact" in df["flags"]:
        out["reasons"].append("dosage_form_from_compact")
    if "spacing_unresolved" in df["flags"]:
        ocr_reasons.append({"field": "Dosage Form & Strength", "reason": "spacing_unresolved"})
    release = combine_release([c["release_type"] for c in comps]) if comps else "not_specified"
    if release == "not_specified" and df.get("release_type"):
        release = df["release_type"]
    if release == "not_specified":
        release = _medicine_release(D)
    _finish_identity(out, comps, df, release, F)
    _ceiling_price_unit(out, cells["Ceiling Price"], "pharma_sahi_daam")
    if out["price"] is None:
        ocr_reasons.append({"field": "Ceiling Price", "reason": "price_unparsed", "blocking": True})
    _so_and_dates(out, cells["SO Number"], cells["SO Date"], doc_date)
    if not out["so_numbers"]:
        ocr_reasons.append({"field": "SO Number", "reason": "so_unparsed", "blocking": True})
    if out.get("date_blocking"):
        ocr_reasons.append({"field": "SO Date", "reason": "date_unparsed", "blocking": True})
    out["ocr_reasons"] = ocr_reasons
    for o in ocr_reasons:
        rr = o["reason"]
        if rr == "suspicious_chars" and o.get("blocking"):
            rr = "suspicious_chars_blocking"
        out["reasons"].append(rr)
    return out


def _doc_dates() -> dict:
    rep_p = config.REPORTS / "ingestion_report.json"
    rep = read_json(rep_p) if rep_p.exists() else {"sources": {}}
    return {s: (rep["sources"].get(s) or {}).get("document_date") for s in config.SOURCE_ORDER}


def run() -> int:
    m = hashing.load_manifest()
    entries = {s: hashing.current_entry(m, s) for s in config.SOURCE_ORDER}
    try:
        check_sidecars(entries)
    except IntermediateStale as e:
        log.error("%s", e)
        return 2
    raw_rows = {s: read_csv(config.INTERMEDIATE / f"{s}_raw.csv") for s in config.SOURCE_ORDER}
    lex, base_lex = build_lexicons(raw_rows)
    docd = _doc_dates()
    outdir = config.INTERMEDIATE / "normalized"
    results: dict[str, list[dict]] = {}
    results["jan_aushadhi"] = [norm_ja(r, lex, base_lex) for r in raw_rows["jan_aushadhi"]]
    results["nppa_ceiling"] = [norm_ceiling(r, lex, base_lex, docd["nppa_ceiling"]) for r in raw_rows["nppa_ceiling"]]
    ingredient_tokens = set()
    for s in ("jan_aushadhi", "nppa_ceiling"):
        for o in results[s]:
            for c in o.get("components", []):
                ingredient_tokens |= set(c["normalized_ingredient_name"].split())
    ingredient_tokens -= {"acid", "and", "with", "of", "b", "d", "d3", "c", "e", "k"}
    results["nppa_retail"] = [norm_retail(r, lex, base_lex, docd["nppa_retail"], ingredient_tokens)
                              for r in raw_rows["nppa_retail"]]
    ceiling_names = {}
    for o in results["nppa_ceiling"]:
        for c in o.get("parsed_components", []):
            ceiling_names.setdefault(re.sub(r"[^a-z0-9]", "", c["normalized_ingredient_name"]),
                                     c["normalized_ingredient_name"])
    results["pharma_sahi_daam"] = [norm_psd(r, lex, base_lex, docd["pharma_sahi_daam"], ceiling_names)
                                   for r in raw_rows["pharma_sahi_daam"]]
    audit_rows = []
    for s, recs in results.items():
        lines = []
        for o in recs:
            o["reasons"] = sorted(set(o["reasons"]))
            for a in o.pop("rejoin_audit", []) or []:
                audit_rows.append({"source": s, "page": o["source_page"], "row": o["source_row"],
                                   "serial": o["source_serial"], "a": a["a"], "b": a["b"], "rule": a["rule"]})
            lines.append(json.dumps(_jsonable(o), ensure_ascii=False, sort_keys=True))
        outdir.mkdir(parents=True, exist_ok=True)
        from ..io_utils import atomic_write
        atomic_write(outdir / f"{s}.jsonl", ("\n".join(lines) + "\n").encode("utf-8"))
        log.info("normalized %s: %d records", s, len(recs))
    write_csv(config.REPORTS / "line_rejoin_audit.csv", ["source", "page", "row", "serial", "a", "b", "rule"],
              audit_rows)
    write_json(config.INTERMEDIATE / "normalized" / "_meta.json",
               {"manifest_entries": entries, "pipeline_version": config.pipeline_version(),
                "generated_at": config.RUN_TS})
    unmapped = sorted({rr for recs in results.values() for o in recs for rr in o["reasons"]
                       if rr not in config.REASON_FAMILY})
    if unmapped:
        log.warning("reasons without issue family: %s", unmapped)
    log.info("Normalization complete")
    return 0
