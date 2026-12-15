"""OCR cleaning and suspicious-pattern detectors (plan §3.4 step 5, §12, spec §23). Never auto-corrects."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from . import vocab


def ocr_clean(s: str | None) -> str:
    """Information-preserving transforms only: NFKC, whitespace collapse, space at letter<->digit boundaries."""
    if not s:
        return ""
    t = unicodedata.normalize("NFKC", s)
    t = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", t)
    return re.sub(r"\s+", " ", t).strip()


@lru_cache(maxsize=1)
def _units() -> frozenset:
    return frozenset(r["alias"].lower() for r in vocab.rows("unit_aliases") if " " not in r["alias"])


def _edit1(a: str, b: str) -> bool:
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    if len(a) > len(b):
        a, b = b, a
    for i in range(len(b)):
        if b[:i] + b[i + 1:] == a:
            return True
    return False


def unit_token_confusions(text: str) -> list[str]:
    """Tokens after a number that are not units but within edit distance 1 of one (mca, mcq, rng, m1)."""
    hits = []
    units = _units()
    for m in re.finditer(r"\d\s*([A-Za-z][A-Za-z0-9]{0,3})\b", text or ""):
        tok = m.group(1).lower()
        if tok in units:
            continue
        if tok in ("e", "a", "b", "c", "d"):
            continue
        if any(_edit1(tok, u) for u in units if len(u) >= 2):
            hits.append(tok)
    return hits


def letter_in_number(text: str) -> bool:
    t = text or ""
    return bool(re.search(r"\d[OoIlSB]\d", t) or re.search(r"(?<![A-Za-z])[Ol]\d|\d[Ol](?![A-Za-z])", t)
                or re.search(r"\d\s?[Oo](?:MG|MCG|ML|G|IU)\b", t, re.I))


def element_confusions(text: str) -> bool:
    t = text or ""
    return bool(re.search(r"(?<![A-Za-z])C1(?![0-9])", t) or re.search(r"[A-Za-z]0[A-Za-z]", t)
                or re.search(r"[A-Za-z]{2}1[A-Za-z]{2}", t))


def suspicious(field: str, text: str) -> list[str]:
    reasons = []
    if field in ("strength", "price", "so", "date"):
        if unit_token_confusions(text) or letter_in_number(text):
            reasons.append("suspicious_chars")
    if field == "formulation" and element_confusions(text):
        reasons.append("suspicious_chars")
    return reasons
