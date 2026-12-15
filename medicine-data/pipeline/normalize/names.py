"""Name normalization and retail brand extraction (plan §4.1, §4.2). Never merges by similarity."""
from __future__ import annotations

import re

from .text import ascii_fold, collapse

PHARMACOPOEIA = re.compile(r"\b(I\.?P\.?|B\.?P\.?|U\.?S\.?P\.?|Ph\.?\s?Eur\.?|NF)(?=\W|$)", re.I)


def normalize_name(s: str | None) -> dict:
    """Return {display, normalized_name, pharmacopoeia}.

    normalized_name: lowercase, ASCII-folded, pharmacopoeia tags removed, punctuation -> space, collapsed.
    `%`, `+`, `/` and `.` inside numbers are kept because they carry meaning in strengths.
    """
    if not s:
        return {"display": "", "normalized_name": "", "pharmacopoeia": []}
    display = collapse(s.replace("\n", " "))
    tags = sorted({re.sub(r"[\s.]", "", m.group(1)).upper() for m in PHARMACOPOEIA.finditer(display)})
    t = PHARMACOPOEIA.sub(" ", display) if tags else display
    t = ascii_fold(t).lower()
    t = re.sub(r"(?<=\d)\.(?=\d)", "<dot>", t)
    t = re.sub(r"[^a-z0-9%+/<>]+", " ", t).replace("<dot>", ".")
    t = re.sub(r"\s*([+/])\s*", r" \1 ", t)
    return {"display": display, "normalized_name": collapse(t), "pharmacopoeia": tags}


def name_key(s: str | None) -> str:
    return normalize_name(s)["normalized_name"]


FORM_WORDS = re.compile(
    r"\b(tablets?|tabs?|capsules?|caps?|injections?|inj|syrup|suspension|drops?|cream|ointment|gel|lotion|"
    r"solution|spray|inhaler|powder|sachets?|kit|infusion|vial|ampoule|respules?|rotacaps?|lozenges?|"
    r"film\s*coated|dispersible|chewable|sr|er|xr|mr|cr|dr|ip|bp|usp|for|oral|eye|ear|nasal|and|with)\b", re.I)


def extract_brand_name(medicines_text: str, ingredient_tokens: set[str]) -> tuple[str | None, str | None]:
    """Retail-only brand extraction: last parenthetical, else a leading non-generic token run (plan §4.2)."""
    text = collapse((medicines_text or "").replace("\n", " "))
    if not text:
        return None, None
    toks_of = lambda s: set(re.findall(r"[a-z]+", ascii_fold(s).lower()))  # noqa: E731
    parens = re.findall(r"\(([^()]*)\)", text)
    if parens:
        inner = collapse(FORM_WORDS.sub(" ", parens[-1]))
        inner = collapse(re.sub(r"[-–,:;]+$", "", inner))
        if inner and re.search(r"[A-Za-z]{2,}", inner) and not re.search(r"\d+\s*(mg|ml|mcg|g|%|iu)\b", inner, re.I) \
                and not (toks_of(inner) & ingredient_tokens):
            return inner, "parenthetical"
    m = re.match(r"^([A-Za-z][A-Za-z'\-]*(?:\s+[A-Za-z][A-Za-z'\-]*)*)", text)
    if m:
        run = m.group(1)
        cut = FORM_WORDS.search(run)
        if cut:
            run = run[:cut.start()]
        run = collapse(re.sub(r"[-–]+\s*$", "", run))
        letters = re.sub(r"[^A-Za-z]", "", run)
        if len(letters) >= 3 and not (toks_of(run) & ingredient_tokens):
            return run, "name_not_generic"
    return None, None
