"""SO-number parsing and SO/date pairing (plan §4.1)."""
from __future__ import annotations

import re

SO_ITEM = re.compile(r"(?:S\.?\s*O\.?\s*)?(\d{1,5})\s*(\(\s*E\s*\)|E\s*\)|\(\s*E\b|\bE\b)", re.I)


def parse_so_number(s: str | None) -> dict:
    """-> {so_numbers: ['1547(E)', ...], flags}. Accepts `5493 (E)`, `999E)`, `S.O.` prefix, & / and lists."""
    flags: list[str] = []
    if not s or not s.strip():
        return {"so_numbers": [], "flags": ["so_missing"]}
    t = s.replace("\x00", "")
    lines = t.split("\n")
    kept = []
    for ln in lines:
        if SO_ITEM.search(ln) or re.search(r"\d", ln):
            kept.append(ln)
        elif ln.strip():
            flags.append("so_garbage_stripped")
    t = " ".join(kept)
    out = []
    for m in SO_ITEM.finditer(t):
        tail = re.sub(r"\s", "", m.group(2)).upper()
        if tail != "(E)":
            flags.append("so_paren_repaired")
        n = f"{int(m.group(1))}(E)"
        if n not in out:
            out.append(n)
    rest = SO_ITEM.sub(" ", t)
    rest = re.sub(r"(?i)\b(and|&)\b|[&,;]", " ", rest).strip()
    if re.search(r"[A-Za-z0-9]", rest):
        flags.append("so_garbage_stripped")
    if not out:
        flags.append("so_unparsed")
    return {"so_numbers": out, "flags": sorted(set(flags))}


def pair_orders(so_list: list[str], date_list: list[str | None]) -> dict:
    """Pair SO numbers with dates by position; primary = the pair with the latest date."""
    flags: list[str] = []
    refs = []
    if len(so_list) == len(date_list):
        refs = [{"so_number": s, "so_date": d} for s, d in zip(so_list, date_list)]
    else:
        if so_list and date_list:
            flags.append("so_date_count_mismatch")
        if len(so_list) == 1 and len(date_list) > 1:
            refs = [{"so_number": so_list[0], "so_date": d} for d in date_list]
        elif len(date_list) == 1 and len(so_list) > 1:
            refs = [{"so_number": s, "so_date": date_list[0]} for s in so_list]
        else:
            refs = [{"so_number": s, "so_date": None} for s in so_list] + \
                   [{"so_number": None, "so_date": d} for d in date_list if not so_list]
    dated = [r for r in refs if r["so_date"]]
    primary = max(dated, key=lambda r: r["so_date"]) if dated else (refs[0] if refs else None)
    return {"order_refs": refs, "primary_so": primary["so_number"] if primary else None,
            "primary_date": primary["so_date"] if primary else None, "flags": flags}
