"""Unit alias normalization (plan §4.1 normalize_unit)."""
from __future__ import annotations

import re
from decimal import Decimal
from functools import lru_cache

from . import vocab


@lru_cache(maxsize=1)
def _aliases() -> dict[str, tuple[str, str, Decimal]]:
    return {r["alias"].lower(): (r["unit"], r["kind"], Decimal(r["factor"])) for r in vocab.rows("unit_aliases")}


def normalize_unit(s: str | None) -> dict | None:
    """alias -> {unit, kind, factor}; None when not a known unit. Factor converts to the canonical unit."""
    if s is None:
        return None
    k = re.sub(r"\s+", " ", s.strip().lower().replace("μ", "µ"))
    k = k.rstrip(".") if k not in ("i.u.",) else k
    a = _aliases()
    if k in a:
        u, kind, f = a[k]
        return {"unit": u, "kind": kind, "factor": f}
    return None


STRENGTH_KINDS = ("mass", "volume", "activity", "percent", "amount")
DENOMINATOR_UNITS = ("mg", "ml", "dose", "tablet", "capsule", "vial", "sachet")


@lru_cache(maxsize=None)
def unit_regex(kinds: tuple | None = None, units: tuple | None = None) -> str:
    """Alternation of aliases (longest first) for embedding in strength regexes, optionally filtered."""
    a = _aliases()
    al = [k for k, v in a.items()
          if (kinds is None or v[1] in kinds or v[0] == "million_cfu") and (units is None or v[0] in units)]
    al = sorted(al, key=lambda x: (-len(x), x))
    parts = []
    for a in al:
        if a == "%":
            parts.append("%")
        else:
            parts.append(re.escape(a).replace(r"\ ", r"\s*") + r"(?![a-z])")
    return "(?:" + "|".join(parts) + ")"


def known_units() -> set[str]:
    return {v[0] for v in _aliases().values()} | set(_aliases().keys())
