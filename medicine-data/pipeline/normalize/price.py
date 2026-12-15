"""Price and price-unit parsing (plan §4.1, §4.4, §6). Decimal only, never float."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from . import vocab

CURRENCY = re.compile(r"[\u00b9\u20b9&?#]|Rs\.?|INR", re.I)


def _clean(s: str) -> str:
    t = s.replace("\x00", "").replace("\uff08", "(").replace("\uff09", ")")
    return t


def parse_price(s: str | None, source: str) -> dict:
    """-> {price, price_status, raw_price_text, embedded_unit_text, flags}."""
    out = {"price": None, "price_status": "listed", "raw_price_text": s, "embedded_unit_text": None, "flags": []}
    if s is None or not s.strip():
        out["flags"].append("price_unparsed")
        return out
    t = _clean(s)
    flat = re.sub(r"\s+", " ", t).strip()
    if re.search(r"with\s*d\s*rawal|withdrawn", re.sub(r"\n", "", t), re.I):
        out["price_status"] = "withdrawn"
        out["flags"].append("price_withdrawn")
    lead = CURRENCY.sub(" ", flat).strip()
    # OCR may insert a space inside the number ("48 .59")
    m = re.match(r"^(\d+(?:\s?\.\s?\d+)?)", lead)
    if not m:
        out["flags"].append("price_unparsed")
        return out
    num = re.sub(r"\s", "", m.group(1))
    try:
        p = Decimal(num)
    except InvalidOperation:
        out["flags"].append("price_unparsed")
        return out
    rest = lead[m.end():].strip()
    if rest:
        rest_u = re.sub(r"(?i)with\s*d\s*rawal|withdrawn", "", rest).strip()
        if rest_u:
            out["embedded_unit_text"] = rest_u
            if source == "nppa_retail":
                out["flags"].append("price_embedded_unit")
    if source == "jan_aushadhi" and p == 0:
        out["flags"].append("zero_mrp")
        return out
    out["price"] = p
    return out


@lru_cache(maxsize=1)
def unit_words() -> dict[str, str]:
    return {r["word"].lower(): r["unit"] for r in vocab.rows("price_unit_words")}


_UNIT_MAP = [
    (r"metere?d\s*dose|metred\s*dose|\bmdi\b|\bdose\b|\bdoses\b|actuation|\bpuff", "dose"),
    (r"\btablets?\b|\btab\b", "tablet"), (r"\bcapsules?\b|\bcap\b", "capsule"),
    (r"\bsuppositor", "suppository"), (r"\bpessar", "pessary"), (r"\bsachets?\b", "sachet"),
    (r"\blozenges?\b|\bpastilles?\b", "lozenge"), (r"\bampoules?\b|\bampule\b|\bamp\b", "ampoule"),
    (r"\bvials?\b", "vial"), (r"\bml\b|\bmls\b|\bmilli\s*litre", "ml"), (r"\bgm\b|\bgram|\bgms\b|\bg\b", "g"),
    (r"\bcu\.?\s*met", "cu_m"), (r"\biud\b|\bdevice\b", "device"), (r"\bkit\b", "kit"), (r"\bstrip\b", "strip"),
    (r"\bpiece\b", "piece"), (r"\bpatch\b", "patch"), (r"\bbottle\b", "bottle"), (r"\bsyringe", "syringe"),
]
FORM_ONLY = re.compile(r"^(injection|suspension|cream|gel|ointment|syrup|solution|drops?|lotion|powder|"
                       r"inhaler|spray|infusion|liquid|oral liquid|eye drops?|ear drops?)$", re.I)


def _unit_of(text: str) -> str | None:
    t = text.lower()
    for pat, u in _UNIT_MAP:
        if re.search(pat, t):
            return u
    return None


def parse_price_unit(s: str | None, source: str) -> dict:
    """Interpret a unit text ('1 Tablet', 'Each Pack (3 ml)', 'Per Metered Dose', 'Injection'...).

    -> {price_basis, price_unit, price_unit_quantity, pack_content_quantity, pack_content_unit, flags}
    """
    out = {"price_basis": "unspecified", "price_unit": None, "price_unit_quantity": None,
           "pack_content_quantity": None, "pack_content_unit": None, "flags": []}
    if s is None or not s.strip():
        out["flags"].append("price_unit_missing")
        return out
    t = re.sub(r"\s+", " ", _clean(s)).strip().strip("()").strip()
    t = re.sub(r"^\(+|\)+$", "", t).strip()
    tl = t.lower()
    if FORM_ONLY.match(tl):
        out["flags"].append("price_unit_unspecified")
        return out
    # Pack-based: "Each Pack (3 ml)", "Combi Pack", "Per Pack having 2 prefilled syringe of 1 ML Each", "1 Pack"
    if re.search(r"\bcombi\s*pack\b|\bpack\b|\bkit\b", tl) and not re.search(r"\bper\s+gm\b", tl):
        out["price_basis"] = "per_pack"
        out["price_unit"] = "pack"
        out["price_unit_quantity"] = Decimal(1)
        m = re.search(r"\((\d+(?:\.\d+)?)\s*(ml|gm|g|mg|dose|doses|tablets?|capsules?)\)", tl) or \
            re.search(r"(\d+(?:\.\d+)?)\s*(ml|gm|g)\b", tl)
        if m:
            out["pack_content_quantity"] = Decimal(m.group(1))
            u = m.group(2)
            out["pack_content_unit"] = {"gm": "g", "doses": "dose"}.get(u, u.rstrip("s") if u.endswith("s") and u not in ("ms",) else u)
        if "combi" in tl:
            out["flags"].append("combination_pack")
        return out
    # "Per GM for 25gm Pack" style (per gram) handled as per_unit g
    unit = _unit_of(tl)
    if unit is None:
        out["flags"].append("price_unit_unspecified")
        return out
    out["price_basis"] = "per_unit"
    out["price_unit"] = unit
    m = re.match(r"^(?:per\s+|each\s+)?(\d+(?:\.\d+)?)\s*(?:'s)?", tl)
    if m:
        out["price_unit_quantity"] = Decimal(m.group(1))
    else:
        out["price_unit_quantity"] = Decimal(1)
        if not re.match(r"^(per|each)\b", tl):
            out["flags"].append("implicit_quantity_1")
    m2 = re.search(r"for\s+(\d+(?:\.\d+)?)\s*(ml|gm|g)\b", tl)
    if m2:
        out["pack_content_quantity"] = Decimal(m2.group(1))
        out["pack_content_unit"] = "g" if m2.group(2) in ("gm", "g") else "ml"
    return out


def ceiling_unit_text(price_cell: str | None) -> tuple[str, bool]:
    """Unit text of a ceiling/PSD price cell: everything after the number, parentheses stripped.

    Returns (unit_text, truncated). truncated = the parenthesis was never closed (page-edge clipping).
    """
    if not price_cell:
        return "", True
    t = _clean(price_cell)
    t = CURRENCY.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip()
    m = re.match(r"^\d+(?:\s?\.\s?\d+)?\s*", t)
    rest = t[m.end():] if m else t
    opened = rest.count("(")
    closed = rest.count(")")
    truncated = opened == 0 or closed < opened
    inner = rest.strip()
    if inner.startswith("("):
        inner = inner[1:]
    if inner.endswith(")") and closed >= opened:
        inner = inner[:-1]
    return inner.strip(), truncated


def complete_truncated_unit(unit_text: str) -> dict:
    """Prefix-vocabulary completion of a clipped ceiling unit (plan §4.4 method 1).

    Completed only if every vocabulary word starting with the truncated last token maps to one unit.
    """
    t = unit_text.strip()
    if not t:
        return {"completed": False, "unit": None, "quantity": None, "reason": "empty"}
    m = re.match(r"^(\d+(?:\.\d+)?)?\s*(.*)$", t)
    qty = Decimal(m.group(1)) if m.group(1) else None
    words = m.group(2).split()
    if not words:
        return {"completed": False, "unit": None, "quantity": qty, "reason": "no_unit_token"}
    vw = unit_words()
    # leading complete words (e.g. "Each", "Per") then a truncated last token
    *head, last = words
    head_units = [vw.get(w.lower().strip("()")) for w in head]
    cands = {u for w, u in vw.items() if w.startswith(last.lower().strip("()"))}
    cands.discard("each")
    cands.discard("per")
    if "each" in head_units or "per" in head_units or last.lower() in ("e", "ea", "eac", "each"):
        return {"completed": False, "unit": None, "quantity": qty, "reason": "each_needs_following_word"}
    if len(cands) == 1:
        u = cands.pop()
        return {"completed": True, "unit": u, "quantity": qty or Decimal(1), "reason": None}
    return {"completed": False, "unit": None, "quantity": qty, "reason": "ambiguous_prefix" if cands else "no_match"}
