"""Pharma Sahi Daam vs NPPA Ceiling overlap analysis (plan §11, §12). Deterministic one-to-one passes."""
from __future__ import annotations

import re
import statistics
import unicodedata
from decimal import Decimal
from functools import lru_cache

from .. import config
from ..normalize import vocab
from ..normalize.strength import fmt_dec, strength_key_part

PSD_BLOCKING = {"price_unparsed", "so_unparsed", "date_unparsed", "suspicious_chars_blocking", "no_active_ingredient",
                "formulation_unparsed", "row_missing", "extraction_failed"}


def compact(s: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", unicodedata.normalize("NFKC", s or "").upper())


@lru_cache(maxsize=1)
def _alias_map() -> dict[str, str]:
    return {compact(r["alias"]): compact(r["normalized_ingredient_name"]) for r in vocab.rows("ingredient_aliases")}


def alias_formulation(s: str | None) -> str:
    """Per-component alias replacement by whole-component equality on compact text (never substring)."""
    t = unicodedata.normalize("NFKC", s or "").upper()
    parts = re.split(r"\+|\(\s*[A-E]\s*\)|,|\bAND\b", t)
    am = _alias_map()
    out = []
    for p in parts:
        c = compact(p)
        if not c:
            continue
        out.append(am.get(c, c))
    return "+".join(out)


def strength_key(rec: dict) -> str:
    comps = rec.get("parsed_components") or []
    parts = []
    for c in comps:
        if not c.get("is_active", True):
            continue
        if c.get("strength_value") is None:
            parts.append("raw:" + (c.get("raw_strength_unassigned") or ""))
        else:
            parts.append(strength_key_part(_dec(c), stated=True))
    return "+".join(parts)


def _dec(c: dict) -> dict:
    out = dict(c)
    for k in ("strength_value", "strength_value_max", "denominator_value", "concentration_value"):
        if out.get(k) is not None and not isinstance(out[k], Decimal):
            out[k] = Decimal(str(out[k]))
    return out


def price2(rec: dict) -> str | None:
    p = rec.get("price")
    if p is None:
        return None
    return str(Decimal(str(p)).quantize(Decimal("0.01")))


def unit_sig(rec: dict):
    if not rec.get("price_unit") and rec.get("price_basis") != "per_pack":
        return None
    q = rec.get("price_unit_quantity")
    pq = rec.get("pack_content_quantity")
    return (rec.get("price_basis"), rec.get("price_unit"), fmt_dec(Decimal(str(q))) if q is not None else "",
            fmt_dec(Decimal(str(pq))) if pq is not None else "", rec.get("pack_content_unit") or "")


def unit_prefix(ceil: dict, psd: dict) -> bool:
    """Truncated ceiling unit text is a prefix of the PSD unit text (compact comparison)."""
    if not ceil.get("price_unit_truncated"):
        return False
    a = compact(ceil.get("raw_price_unit_text"))
    b = compact(psd.get("raw_price_unit_text"))
    return bool(b) and b.startswith(a)


def lev(a: str, b: str, cap: int = 3) -> int:
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def fields(rec: dict) -> dict:
    return {"cf": compact(rec.get("formulation")), "af": alias_formulation(rec.get("formulation")),
            "df": rec.get("dosage_form"), "sk": strength_key(rec), "so": rec.get("source_order_number"),
            "sd": rec.get("source_date"), "pr": price2(rec), "us": unit_sig(rec),
            "st": compact(rec.get("dosage_strength"))}


def _serial(rec):
    try:
        return int(rec.get("source_serial") or 0)
    except ValueError:
        return 0


def match_passes(ceiling: list[dict], psd: list[dict]) -> list[dict]:
    """Seven one-to-one passes; returns pair dicts {ceiling, psd, pass, classification, differing_fields}."""
    cf = {r["source_record_id"]: fields(r) for r in ceiling}
    pf = {r["source_record_id"]: fields(r) for r in psd}
    c_left = sorted(ceiling, key=_serial)
    p_left = sorted(psd, key=_serial)
    used_c: set[str] = set()
    used_p: set[str] = set()
    pairs: list[dict] = []

    def run(pass_id, block, cond, classification, differing):
        blocks: dict = {}
        for p in p_left:
            if p["source_record_id"] in used_p:
                continue
            blocks.setdefault(block(pf[p["source_record_id"]]), []).append(p)
        for c in c_left:
            if c["source_record_id"] in used_c:
                continue
            k = block(cf[c["source_record_id"]])
            cands = blocks.get(k)
            if not cands:
                continue
            for p in cands:
                if p["source_record_id"] in used_p:
                    continue
                if cond(c, p, cf[c["source_record_id"]], pf[p["source_record_id"]]):
                    used_c.add(c["source_record_id"])
                    used_p.add(p["source_record_id"])
                    pairs.append({"ceiling": c, "psd": p, "pass": pass_id, "classification": classification,
                                  "differing_fields": differing(c, p) if callable(differing) else differing})
                    break

    b1 = lambda f: (f["cf"], f["df"], f["sk"], f["so"], f["sd"])  # noqa: E731
    run("P1", b1, lambda c, p, a, b: a["pr"] is not None and a["pr"] == b["pr"] and a["us"] is not None and a["us"] == b["us"],
        "exact", [])
    run("P2", b1, lambda c, p, a, b: a["pr"] is not None and a["pr"] == b["pr"] and a["us"] != b["us"] and unit_prefix(c, p),
        "exact_truncated_unit", [])
    b3 = lambda f: (f["af"], f["df"], f["sk"], f["so"], f["sd"])  # noqa: E731
    run("P3", b3, lambda c, p, a, b: a["pr"] is not None and a["pr"] == b["pr"] and (a["us"] == b["us"] or unit_prefix(c, p)),
        "near", ["formulation_spelling"])
    b4 = lambda f: (f["df"], f["sk"], f["so"], f["sd"], f["pr"])  # noqa: E731
    block4: dict = {}
    for c in c_left:
        block4.setdefault(b4(cf[c["source_record_id"]]), []).append(c)

    def cond4(c, p, a, b):
        if a["pr"] is None or len(a["cf"]) < 8 or len(b["cf"]) < 8 or lev(a["cf"], b["cf"]) > 2:
            return False
        others = [o for o in block4.get(b4(a), []) if o is not c]
        return not any(lev(cf[o["source_record_id"]]["cf"], b["cf"]) <= 2 for o in others)
    run("P4", b4, cond4, "near", ["formulation_ocr"])
    b5 = lambda f: (f["af"], f["so"], f["sd"], f["pr"])  # noqa: E731
    run("P5", b5, lambda c, p, a, b: a["pr"] is not None and a["sk"] != b["sk"] and lev(a["st"], b["st"]) <= 2,
        "near", ["strength_ocr"])
    b6 = lambda f: (f["af"], f["df"], f["sk"], f["so"], f["sd"])  # noqa: E731
    run("P6", b6, lambda c, p, a, b: a["pr"] != b["pr"], "conflicting_price", ["price"])
    b7 = lambda f: (f["af"], f["df"], f["sk"], f["pr"])  # noqa: E731
    run("P7", b7, lambda c, p, a, b: a["pr"] is not None and (a["so"] != b["so"] or a["sd"] != b["sd"]),
        "conflicting_so", lambda c, p: [x for x, k in (("so_number", "so"), ("so_date", "sd"))
                                         if cf[c["source_record_id"]][k] != pf[p["source_record_id"]][k]])
    return pairs


def ocr_field_accuracy(ceiling: list[dict], psd: list[dict]) -> dict:
    def blocks(key):
        b: dict = {}
        for r in ceiling:
            b.setdefault(key(r), [[], []])[0].append(r)
        for r in psd:
            b.setdefault(key(r), [[], []])[1].append(r)
        return [(v[0][0], v[1][0]) for v in b.values() if len(v[0]) == 1 and len(v[1]) == 1]

    pairs = blocks(lambda r: (compact(r.get("formulation")), r.get("source_order_number")))
    per = {"strength_key": [0, 0], "price": [0, 0], "so_date": [0, 0]}
    for c, p in pairs:
        for name, fn in (("strength_key", strength_key), ("price", price2), ("so_date", lambda r: r.get("source_date"))):
            per[name][1] += 1
            per[name][0] += int(fn(c) == fn(p))
    matched = sum(v[0] for v in per.values())
    compared = sum(v[1] for v in per.values())
    so_pairs = blocks(lambda r: (compact(r.get("formulation")), r.get("source_date")))
    so_ok = sum(1 for c, p in so_pairs if c.get("source_order_number") == p.get("source_order_number"))
    return {"ocr_field_accuracy": round(matched / compared, 4) if compared else None,
            "ocr_field_accuracy_pairs": len(pairs),
            "per_field": {k: {"matched": v[0], "compared": v[1]} for k, v in per.items()},
            "so_number_accuracy": round(so_ok / len(so_pairs), 4) if so_pairs else None,
            "so_number_accuracy_pairs": len(so_pairs)}


def psd_blocking(rec: dict) -> list[str]:
    return sorted(set(rec.get("reasons", [])) & PSD_BLOCKING)


def evaluate_rules(stats: dict) -> dict:
    """Pre-registered decision rules R1-R4 (plan §11). Returns {R1..R4: fired|not_fired|not_evaluated}."""
    r1 = (stats["mean_confidence"] is None or stats["mean_confidence"] < 0.90
          or stats["blocking_share"] > 0.10
          or stats["ocr_field_accuracy"] is None or stats["ocr_field_accuracy"] < 0.95
          or stats["ocr_field_accuracy_pairs"] < 100 or stats["serial_gaps"] > 0)
    if r1:
        return {"R1": "fired", "R2": "not_evaluated", "R3": "not_evaluated", "R4": "not_evaluated"}
    r2 = stats["ceiling_coverage"] >= 0.95
    r3 = stats["loaded_historical_candidates"] > 0
    r4 = stats["ceiling_coverage"] >= 0.95 and stats["total_ceiling"] > 0 and \
        stats["current_psd_only"] / stats["total_ceiling"] > 0.05
    f = lambda b: "fired" if b else "not_fired"  # noqa: E731
    return {"R1": "not_fired", "R2": f(r2), "R3": f(r3), "R4": f(r4)}


ROLE_LABEL = {"secondary_validation": "SECONDARY VALIDATION SOURCE", "historical": "HISTORICAL SOURCE",
              "primary": "KEEP AS PRIMARY"}


def psd_role(rules: dict) -> tuple[list[str], str]:
    """Single outcome -> (source_role, recommendation) mapping (plan §11). Never empty."""
    if rules.get("R1") == "fired":
        return ["provenance_only"], "DO NOT LOAD INTO MASTER MEDICINE TABLE"
    roles = []
    if rules.get("R2") == "fired":
        roles.append("secondary_validation")
    if rules.get("R3") == "fired":
        roles.append("historical")
    if rules.get("R4") == "fired":
        roles.append("primary")
    if not roles:
        return ["provenance_only"], "DO NOT LOAD INTO MASTER MEDICINE TABLE"
    return roles, " + ".join(ROLE_LABEL[r] for r in roles)


def final_disposition(candidate: str, rules: dict) -> tuple[str, str | None]:
    if candidate == "loaded_historical":
        if rules.get("R1") != "fired" and rules.get("R3") == "fired":
            return "loaded_historical", None
        return "review_only", "psd_only_not_loaded"
    if candidate == "loaded_supplementary":
        if rules.get("R4") == "fired":
            return "loaded_supplementary", "psd_only_current_so"
        return "review_only", "psd_only_current_so"
    return candidate, None


def run_overlap(ceiling: list[dict], psd: list[dict], serial_gaps: int) -> dict:
    pairs = match_passes(ceiling, psd)
    by_psd = {p["psd"]["source_record_id"]: p for p in pairs}
    newest = max((c["source_date"] for c in ceiling if c.get("source_date")), default=None)
    candidates: dict[str, str] = {}
    for p in psd:
        rid = p["source_record_id"]
        m = by_psd.get(rid)
        if m:
            candidates[rid] = {"P1": "validation_only", "P2": "validation_only", "P3": "validation_only",
                               "P4": "review_near", "P5": "review_near", "P6": "conflict", "P7": "conflict"}[m["pass"]]
        elif psd_blocking(p) or p.get("price") is None or not p.get("source_date"):
            candidates[rid] = "review_only"
        elif newest and p["source_date"] < newest:
            candidates[rid] = "loaded_historical"
        else:
            candidates[rid] = "loaded_supplementary"
    acc = ocr_field_accuracy(ceiling, psd)
    confs = [float(p["ocr_confidence"]) for p in psd if p.get("ocr_confidence") not in (None, "")]
    n_exact = sum(1 for p in pairs if p["pass"] in ("P1", "P2", "P3"))
    only_psd = [p for p in psd if p["source_record_id"] not in by_psd]
    stats = {
        "total_psd": len(psd), "total_ceiling": len(ceiling),
        "mean_confidence": round(statistics.fmean(confs), 4) if confs else None,
        "blocking_share": round(sum(1 for p in psd if psd_blocking(p)) / len(psd), 4) if psd else 1.0,
        "ocr_field_accuracy": acc["ocr_field_accuracy"], "ocr_field_accuracy_pairs": acc["ocr_field_accuracy_pairs"],
        "serial_gaps": serial_gaps,
        "ceiling_coverage": round(n_exact / len(ceiling), 4) if ceiling else 0.0,
        "psd_coverage": round(n_exact / len(psd), 4) if psd else 0.0,
        "loaded_historical_candidates": sum(1 for v in candidates.values() if v == "loaded_historical"),
        "current_psd_only": sum(1 for p in only_psd if newest and p.get("source_date") and p["source_date"] >= newest),
    }
    rules = evaluate_rules(stats)
    role, rec_text = psd_role(rules)
    finals: dict[str, tuple[str, str | None]] = {rid: final_disposition(c, rules) for rid, c in candidates.items()}
    return {"pairs": pairs, "candidates": candidates, "finals": finals, "stats": stats, "rules": rules,
            "source_role": role, "recommendation": rec_text, "accuracy": acc, "ceiling_newest_so_date": newest}
