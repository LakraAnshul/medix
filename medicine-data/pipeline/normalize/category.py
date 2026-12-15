"""Medicine vs non-medicine classification (plan §4.5, spec §13). Keyword/group rules run first."""
from __future__ import annotations

import re
from functools import lru_cache

from . import vocab

PHARMA_FORMS = {"tablet", "capsule", "injection", "oral_liquid", "syrup", "suspension", "cream", "ointment", "gel",
                "lotion", "drops", "eye_drops", "ear_drops", "nasal_spray", "inhaler", "powder_for_injection",
                "suppository", "patch", "infusion", "solution", "powder", "granules", "sachet", "lozenge", "oral_strip",
                "chewing_gum", "pessary", "vaccine", "spray", "shampoo", "mouthwash", "paste", "nebuliser_solution"}


@lru_cache(maxsize=1)
def _rules():
    kw, grp = [], {}
    for r in vocab.rows("category_rules"):
        p = r["pattern"]
        if p.startswith("group:"):
            grp[p[6:].strip().lower()] = r
        else:
            kw.append((re.compile(rf"(?<![a-z]){p}(?![a-z])"), r))
    return kw, grp


def classify_product_category(normalized_name: str, group_name: str | None, components: list[dict],
                              dosage_form: str | None) -> dict:
    """-> {product_category, product_subcategory, rule_id}. First matching rule wins."""
    kw, grp = _rules()
    name = (normalized_name or "").lower()
    for rx, r in kw:
        if rx.search(name):
            return {"product_category": r["product_category"], "product_subcategory": r["product_subcategory"] or None,
                    "rule_id": r["rule_id"]}
    g = (group_name or "").strip().lower()
    if g in grp:
        r = grp[g]
        return {"product_category": r["product_category"], "product_subcategory": r["product_subcategory"] or None,
                "rule_id": r["rule_id"]}
    if dosage_form == "device":
        return {"product_category": "medical_device", "product_subcategory": None, "rule_id": "form_device"}
    if dosage_form == "medical_gas":
        return {"product_category": "medicine", "product_subcategory": "medical_gas", "rule_id": "form_medical_gas"}
    active = [c for c in components if c.get("is_active")]
    if any(c.get("strength_value") is not None for c in active):
        return {"product_category": "medicine", "product_subcategory": None, "rule_id": "parsed_strength"}
    if active and dosage_form in PHARMA_FORMS:
        return {"product_category": "medicine", "product_subcategory": None, "rule_id": "form_and_ingredient"}
    return {"product_category": "unknown", "product_subcategory": None, "rule_id": "unknown"}


def non_medicine_dosage_form(category: str, recognized: str | None) -> str:
    if category == "medical_device":
        return "device"
    if category == "surgical_consumable":
        return "consumable"
    return recognized or "other"
