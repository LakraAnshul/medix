"""Pack size normalization (plan §4.1, spec §14). Never infers a pack the source does not state."""
from __future__ import annotations

import re
from decimal import Decimal

COUNTABLE_FORMS = {"tablet": "tablet", "capsule": "capsule", "suppository": "suppository", "sachet": "sachet",
                   "lozenge": "lozenge", "pessary": "pessary", "oral_strip": "strip", "patch": "patch",
                   "chewing_gum": "piece"}
CONTAINERS = ("bottle", "strip", "jar", "tube", "box", "blister", "pouch", "can", "container", "monopack",
              "mono-pack", "packet", "vial", "ampoule")
WORD_UNITS = {"tablet": "tablet", "tablets": "tablet", "tab": "tablet", "tabs": "tablet", "capsule": "capsule",
              "capsules": "capsule", "caps": "capsule", "sachet": "sachet", "sachets": "sachet",
              "suppository": "suppository", "suppositories": "suppository", "lozenges": "lozenge",
              "lozenge": "lozenge", "strips": "strip", "pessary": "pessary", "pessaries": "pessary",
              "patch": "patch", "patches": "patch", "piece": "piece", "pieces": "piece", "pcs": "piece",
              "napkins": "piece", "sanitary napkins": "piece", "pads": "piece", "diapers": "piece", "gloves": "pair",
              "pairs": "pair", "pair": "pair", "kit": "kit", "kits": "kit", "vials": "vial", "ampoules": "ampoule",
              "units": "unit", "unit": "unit"}


def _result(q, unit, container, desc, flags):
    return {"pack_quantity": Decimal(q) if q is not None else None, "pack_unit": unit, "pack_container": container,
            "pack_description": desc, "flags": flags}


def normalize_pack_size(s: str | None, dosage_form: str | None = None) -> dict:
    desc = re.sub(r"\s+", " ", (s or "").replace("\u00a0", " ")).strip()
    t = desc.lower().replace("’", "'")
    flags: list[str] = []
    if not t:
        return _result(None, None, None, desc, ["pack_unparsed"])
    container = next((c.replace("-", "") for c in CONTAINERS if re.search(rf"\b{re.escape(c)}\b", t)), None)
    # 10's / 10's Tablets / 30's Bottle / 10 's
    m = re.match(r"^(\d+)\s*'?\s*s\b\s*(.*)$", t)
    if m:
        q, rest = m.group(1), m.group(2).strip()
        unit = None
        for w in sorted(WORD_UNITS, key=len, reverse=True):
            if re.search(rf"\b{re.escape(w)}\b", rest):
                unit = WORD_UNITS[w]
                break
        if unit is None and dosage_form in COUNTABLE_FORMS:
            unit = COUNTABLE_FORMS[dosage_form]
        if unit is None:
            unit = "unit"
            flags.append("pack_unit_from_count")
        if Decimal(q) <= 0:
            return _result(None, None, container, desc, ["pack_unparsed"])
        return _result(q, unit, container, desc, flags)
    # Pack of 4 Sanitary Napkins
    m = re.match(r"^pack of (\d+)\s*(.*)$", t)
    if m:
        rest = m.group(2)
        unit = next((WORD_UNITS[w] for w in sorted(WORD_UNITS, key=len, reverse=True)
                     if re.search(rf"\b{re.escape(w)}\b", rest)), "unit")
        return _result(m.group(1), unit, "pack", desc, flags)
    # dimensions (5 cm X 3 m ...)
    if re.search(r"\d+(\.\d+)?\s*(cm|mm|m|inch|in)\b\s*[x×]\s*\d", t):
        return _result("1", "piece", container, desc, ["pack_dimensions"])
    # volume / mass
    m = re.match(r"^(\d+(?:\.\d+)?)\s*(ml|l|ltr|litre|liter|g|gm|gms|gram|grams|kg|mg)\b", t)
    if m:
        q, u = Decimal(m.group(1)), m.group(2)
        if u in ("l", "ltr", "litre", "liter"):
            q, u = q * 1000, "ml"
        elif u in ("g", "gm", "gms", "gram", "grams"):
            u = "g"
        elif u == "kg":
            q, u = q * 1000, "g"
        if q <= 0:
            return _result(None, None, container, desc, ["pack_unparsed"])
        return _result(str(q), u, container, desc, flags)
    # doses: 200 MDI / 120 MD / 200 metered doses
    m = re.match(r"^(\d+)\s*(mdi|md|metered doses?|metred doses?|doses?|actuations?|puffs?)\b", t)
    if m:
        return _result(m.group(1), "dose", container, desc, flags)
    # vial / ampoule / bottle / tube with optional count
    m = re.match(r"^(?:(\d+)\s*)?(vials?|ampoules?|ampules?|bottles?|tubes?|pairs?|kits?|pieces?|pcs|sachets?|strips?)\b(.*)$", t)
    if m:
        q = m.group(1)
        word = m.group(2).rstrip("s") if m.group(2) not in ("pcs",) else "piece"
        word = {"ampule": "ampoule", "piece": "piece", "pc": "piece"}.get(word, word)
        if q is None:
            q = "1"
            flags.append("implicit_quantity_1")
        if re.search(r"\b(wfi|diluent|water for injection)\b", t):
            flags.append("with_diluent")
        return _result(q, word, container, desc, flags)
    # bare count with a unit word: "10 Tablets", "1 Kit"
    m = re.match(r"^(\d+)\s+([a-z ]+)$", t)
    if m:
        rest = m.group(2).strip()
        unit = next((WORD_UNITS[w] for w in sorted(WORD_UNITS, key=len, reverse=True)
                     if re.fullmatch(rf"{re.escape(w)}", rest)), None)
        if unit:
            return _result(m.group(1), unit, container, desc, flags)
    return _result(None, None, container, desc, ["pack_unparsed"])
