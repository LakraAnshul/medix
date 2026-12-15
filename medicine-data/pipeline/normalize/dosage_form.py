"""Dosage-form normalization with a controlled vocabulary (plan §4.1), incl. the PSD compact fallback."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from . import vocab
from .release import compact_patterns as release_compact
from .release import release_types_in
from .text import ascii_fold

DETAIL_WORDS = ["orally disintegrating", "mouth dissolving", "film coated", "sugar coated", "soft gelatin",
                "prefilled syringe", "dispersible", "chewable", "effervescent", "bilayered", "bilayer", "uncoated",
                "soluble", "lyophilized", "lyophilised", "coated", "dt"]


@lru_cache(maxsize=1)
def _patterns() -> list[tuple[re.Pattern, dict]]:
    rows = [r for r in vocab.rows("dosage_forms") if r["pattern"].strip()]
    order = {id(r): i for i, r in enumerate(rows)}
    rows = sorted(rows, key=lambda r: (-len(r["pattern"]), order[id(r)]))
    out = []
    for r in rows:
        p = re.escape(r["pattern"].lower()).replace(r"\ ", r"[\s\-]+")
        out.append((re.compile(rf"(?<![a-z]){p}(?![a-z])"), r))
    return out


def _detail(text: str, row_detail: str | None) -> str | None:
    found = [w for w in DETAIL_WORDS if re.search(rf"(?<![a-z]){re.escape(w).replace(r'\ ', r'[\s\-]+')}(?![a-z])", text)]
    if "film coated" in found or "sugar coated" in found:
        found = [w for w in found if w != "coated"]
    if row_detail and row_detail not in found:
        found.insert(0, row_detail)
    return ", ".join(found) if found else None


def normalize_dosage_form(s: str | None, source: str | None = None) -> dict:
    """-> {dosage_form, dosage_form_detail, route, release_type, flags}. Unknown -> 'other' + warning."""
    text = ascii_fold(s or "").lower()
    text = re.sub(r"\s+", " ", text)
    for rx, r in _patterns():
        if rx.search(text):
            return {"dosage_form": r["dosage_form"], "dosage_form_detail": _detail(text, r["detail"] or None),
                    "route": r["route"] or None, "release_type": None, "flags": [], "matched_pattern": r["pattern"]}
    if source == "pharma_sahi_daam":
        res = compact_dosage_form(s or "")
        if res:
            return res
        return {"dosage_form": "other", "dosage_form_detail": None, "route": None, "release_type": None,
                "flags": ["spacing_unresolved"], "matched_pattern": None}
    return {"dosage_form": "other", "dosage_form_detail": None, "route": None, "release_type": None,
            "flags": ["dosage_form_unknown"] if text.strip() else ["dosage_form_missing"], "matched_pattern": None}


def _compact(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


@lru_cache(maxsize=1)
def _compact_vocab() -> list[tuple[str, str, str, int]]:
    """(compact pattern, kind, value, file order) for release, detail and form patterns."""
    out = []
    i = 0
    for c, rt in release_compact():
        out.append((c, "release", rt, i)); i += 1
    for w in DETAIL_WORDS:
        out.append((_compact(w), "detail", w, i)); i += 1
    for r in vocab.rows("dosage_forms"):
        if r["pattern"].strip():
            out.append((_compact(r["pattern"]), "form", r["dosage_form"], i)); i += 1
    return out


def compact_leading_run(s: str) -> tuple[str, str]:
    """Leading alphabetic run L of the de-spaced, uppercased NFKC text (before first digit, %, ( or /)."""
    t = unicodedata.normalize("NFKC", s).upper()
    t = re.sub(r"\s+", "", t)
    m = re.match(r"[A-Z]*", t)
    L = m.group(0)
    return L, t[len(L):]


def compact_dosage_form(s: str) -> dict | None:
    """Greedy full-consumption segmentation of the compact leading run (PSD only, plan §4.1)."""
    L, rest = compact_leading_run(s)
    if not L:
        return None
    vocabl = _compact_vocab()
    pos, forms, releases, details = 0, [], [], []
    while pos < len(L):
        best = None
        for c, kind, val, order in vocabl:
            if c and L.startswith(c, pos):
                if best is None or len(c) > len(best[0]) or (len(c) == len(best[0]) and order < best[3]):
                    best = (c, kind, val, order)
        if best is None:
            return None
        pos += len(best[0])
        {"form": forms, "release": releases, "detail": details}[best[1]].append(best[2])
    if len(forms) != 1:
        return None
    route = next((r["route"] for r in vocab.rows("dosage_forms") if r["dosage_form"] == forms[0] and r["route"]), None)
    rel = releases[0] if len(releases) == 1 else ("mixed_release" if releases else None)
    return {"dosage_form": forms[0], "dosage_form_detail": ", ".join(details) or None, "route": route,
            "release_type": rel, "flags": ["dosage_form_from_compact"], "matched_pattern": L, "strength_text": rest}


def release_from_text(s: str | None) -> list[str]:
    return release_types_in(s)
