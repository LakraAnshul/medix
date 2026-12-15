"""Release-type normalization (plan §4.1). SR, ER, PR, CR, MR, XR are kept distinct (spec §27)."""
from __future__ import annotations

import re
from functools import lru_cache

from . import vocab


@lru_cache(maxsize=1)
def _patterns() -> list[tuple[re.Pattern, str, str]]:
    out = []
    rows = sorted(vocab.rows("release_types"), key=lambda r: -len(r["pattern"]))
    for r in rows:
        p = re.escape(r["pattern"]).replace(r"\ ", r"[\s\-]*").replace(r"\-", r"[\s\-]*")
        cs = r["case_sensitive"] == "true"
        rx = re.compile(rf"(?<![A-Za-z]){p}(?![A-Za-z])", 0 if cs else re.I)
        out.append((rx, r["release_type"], r["pattern"]))
    return out


def release_types_in(s: str | None) -> list[str]:
    """Distinct release types mentioned in s, in order of first appearance."""
    if not s:
        return []
    hits = []
    taken: list[tuple[int, int]] = []
    for rx, rt, _p in _patterns():
        for m in rx.finditer(s):
            if any(m.start() < b and a < m.end() for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            hits.append((m.start(), rt))
    seen = []
    for _pos, rt in sorted(hits):
        if rt not in seen:
            seen.append(rt)
    return seen


def normalize_release_type(s: str | None) -> str:
    found = release_types_in(s)
    if not found:
        return "not_specified"
    if len(found) == 1:
        return found[0]
    return "mixed_release"


def combine_release(component_types: list[str]) -> str:
    """Medicine-level release: the single value if all agree (ignoring not_specified), else mixed_release."""
    vals = {t for t in component_types if t and t != "not_specified"}
    if not vals:
        return "not_specified"
    if len(vals) == 1:
        return vals.pop()
    return "mixed_release"


def compact_patterns() -> list[tuple[str, str]]:
    """(COMPACT_PATTERN, release_type) for the PSD compact segmentation."""
    return [(re.sub(r"[^A-Z0-9]", "", r["pattern"].upper()), r["release_type"]) for r in vocab.rows("release_types")]
