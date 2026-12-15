"""Strength normalization (plan §4.1). Mass canonical unit is mg; concentration context is never dropped."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from .units import DENOMINATOR_UNITS, STRENGTH_KINDS, normalize_unit, unit_regex

NUM = r"(?:\d+(?:\.\d+)?|\.\d+)"


def dec(s: str | None) -> Decimal | None:
    if s is None or s == "":
        return None
    try:
        return Decimal(s.replace(",", ""))
    except InvalidOperation:
        return None


def fmt_dec(d: Decimal | None) -> str:
    """Render a Decimal without exponent or trailing zeros (used in keys)."""
    if d is None:
        return ""
    d = d.normalize()
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _strength_re():
    U = unit_regex(STRENGTH_KINDS)
    D = unit_regex(None, DENOMINATOR_UNITS)
    return re.compile(
        rf"(?<![\d.])(?P<v>{NUM})(?:\s*(?:-|to)\s*(?P<vmax>{NUM}))?\s*(?P<u>{U})"
        rf"(?:\s*(?:/|per)\s*(?P<dv>{NUM})?\s*(?P<du>{D}))?"
        rf"(?:\s*(?P<pb>w\s*/\s*w|w\s*/\s*v|v\s*/\s*v))?",
        re.I)


_SRE = None


def strength_re():
    global _SRE
    if _SRE is None:
        _SRE = _strength_re()
    return _SRE


RATIO = re.compile(r"(\d+)\s*:\s*(\d[\d,]*)")


def _empty(raw):
    return {"strength_value": None, "strength_value_max": None, "strength_unit": None, "strength_basis": "unspecified",
            "denominator_value": None, "denominator_unit": None, "concentration_value": None,
            "concentration_unit": None, "raw_strength": raw, "warnings": []}


def build_strength(v, vmax, u, dv, du, pb, raw) -> dict:
    out = _empty(raw)
    un = normalize_unit(u)
    if un is None:
        out["warnings"].append("strength_unparsed")
        return out
    val, vmx = dec(v), dec(vmax)
    if val is not None and vmx is not None and vmx <= val:
        # "Polyethylene Glycol 400 - 0.4% w/v": not a range; the stated strength is the second number.
        val, vmx = vmx, None
        out["warnings"].append("range_rejected")
    if val is None:
        out["warnings"].append("strength_unparsed")
        return out
    f = un["factor"]
    out["strength_value"] = val * f
    out["strength_value_max"] = vmx * f if vmx is not None else None
    out["strength_unit"] = un["unit"]
    if un["unit"] == "percent":
        p = re.sub(r"\s", "", (pb or "").lower())
        out["strength_basis"] = {"w/w": "percent_w_w", "w/v": "percent_w_v", "v/v": "percent_v_v"}.get(p, "percent")
        return out
    if du:
        dn = normalize_unit(du)
        if dn is None:
            out["warnings"].append("strength_unparsed")
            return out
        dval = dec(dv) if dv else Decimal(1)
        dval = dval * dn["factor"]
        out["denominator_value"] = dval
        out["denominator_unit"] = dn["unit"]
        out["strength_basis"] = {"ml": "per_volume", "mg": "per_mass", "dose": "per_dose"}.get(dn["unit"], "per_unit_dose")
        if dval and dval != 0:
            out["concentration_value"] = (out["strength_value"] / dval).quantize(Decimal("0.000001")).normalize()
            out["concentration_unit"] = f"{un['unit']}/{dn['unit']}"
    else:
        out["strength_basis"] = "per_unit_dose" if un["kind"] in ("mass", "activity", "count", "amount") else "unspecified"
    return out


def normalize_strength(s: str | None) -> dict:
    """Parse the first strength expression in `s`. Ranges -> value/max; ratios -> unit ratio, value null."""
    raw = s
    if not s:
        return _empty(raw)
    t = re.sub(r"(?<=\d),(?=\d)", "", s)
    t = t.replace("μ", "µ")
    m = strength_re().search(t)
    if m:
        return build_strength(m.group("v"), m.group("vmax"), m.group("u"), m.group("dv"), m.group("du"),
                              m.group("pb"), raw)
    r = RATIO.search(t)
    if r:
        out = _empty(raw)
        out["strength_unit"] = "ratio"
        out["warnings"].append("strength_ratio")
        return out
    out = _empty(raw)
    if re.search(r"\d", t):
        out["warnings"].append("strength_unparsed")
    return out


def find_strengths(s: str) -> list[tuple[int, int, dict]]:
    """All strength expressions in s with their spans."""
    t = s.replace("μ", "µ")
    out = []
    for m in strength_re().finditer(t):
        st = build_strength(m.group("v"), m.group("vmax"), m.group("u"), m.group("dv"), m.group("du"),
                            m.group("pb"), m.group(0))
        out.append((m.start(), m.end(), st))
    return out


def strength_key_part(st: dict, stated: bool = False) -> str:
    """`value|unit` for keys. Concentrations render per-1 denominator (`50|mg/ml`) unless stated=True."""
    if st.get("strength_value") is None:
        if st.get("strength_unit") == "ratio":
            return "ratio|" + re.sub(r"\s+", "", st.get("raw_strength") or "")
        return "|"
    v = fmt_dec(st["strength_value"])
    if st.get("strength_value_max") is not None:
        v = f"{v}-{fmt_dec(st['strength_value_max'])}"
    u = st["strength_unit"]
    if u == "percent":
        basis = {"percent_w_w": "%w/w", "percent_w_v": "%w/v", "percent_v_v": "%v/v"}.get(st["strength_basis"], "%")
        return f"{v}|{basis}"
    if st.get("denominator_unit"):
        if stated:
            return f"{v}|{u}/{fmt_dec(st['denominator_value'])}{st['denominator_unit']}"
        if st.get("concentration_value") is not None and st.get("strength_value_max") is None:
            return f"{fmt_dec(st['concentration_value'])}|{st['concentration_unit']}"
    return f"{v}|{u}"


def render_strength(st: dict) -> str:
    """Display text: mg >= 1000 rendered as g (display only, keys stay mg)."""
    if st.get("strength_value") is None:
        return st.get("raw_strength") or ""
    v, u = st["strength_value"], st["strength_unit"]
    if u == "mg" and v >= 1000 and not st.get("denominator_unit"):
        txt = f"{fmt_dec(v / 1000)} g"
    elif u == "mg" and v < 1 and not st.get("denominator_unit"):
        txt = f"{fmt_dec(v * 1000)} mcg"
    elif u == "percent":
        txt = f"{fmt_dec(v)}%"
    else:
        txt = f"{fmt_dec(v)} {u}"
    if st.get("strength_value_max") is not None:
        txt = f"{fmt_dec(v)}-{fmt_dec(st['strength_value_max'])} {u}"
    if st.get("denominator_unit"):
        dv = st["denominator_value"]
        txt += f"/{fmt_dec(dv) + ' ' if dv != 1 else ''}{st['denominator_unit']}"
    return txt
