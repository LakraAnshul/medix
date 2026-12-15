"""Company-name normalization (plan §4.1, spec §25). Conservative: legal form stays in the key."""
from __future__ import annotations

import re

from .text import ascii_fold, clean_cell_text, collapse, rejoin_wrapped_lines

_LEGAL = [
    (r"\bpvt\.?\b", "private"), (r"\bprivate\b", "private"), (r"\bp\.\s*(?=ltd|limited)", "private "),
    (r"\bltd\.?\b", "limited"), (r"\blimited\b", "limited"), (r"\bco\.(?=\s|$)", "company"),
    (r"\bcorp\.?\b", "corporation"), (r"\binc\.?\b", "incorporated"), (r"\bllp\b", "llp"),
    (r"\(\s*i\s*\)", "india"), (r"\(\s*india\s*\)", "india"), (r"\blab\.(?=\s|$)", "laboratories"),
]


def normalize_company_name(s: str | None, lexicon=None, audit: list | None = None) -> dict:
    """-> {company_raw, company_name (display), company_key, flags}."""
    raw = s
    flags: list[str] = []
    if not s or not s.strip():
        return {"company_raw": raw, "company_name": None, "company_key": None, "flags": ["company_missing"]}
    cleaned, cf = clean_cell_text(s)
    if cf.get("pdf_text_overflow"):
        flags.append("pdf_text_overflow")
    lines = cleaned.split("\n")
    local_audit: list = []
    display = rejoin_wrapped_lines(lines, lexicon, local_audit)
    if local_audit:
        flags.append("company_line_rejoined")
        if audit is not None:
            audit.extend(local_audit)
    display = collapse(display)
    display = re.sub(r"^\s*m\s*/\s*s\.?\s*", "", display, flags=re.I)
    display = re.sub(r"[\s/,;:\-]+$", "", display).strip()
    if not display:
        return {"company_raw": raw, "company_name": None, "company_key": None, "flags": flags + ["company_missing"]}
    k = ascii_fold(display).lower()
    k = k.replace("&", " and ")
    for pat, rep in _LEGAL:
        k = re.sub(pat, rep, k)
    k = re.sub(r"[^a-z0-9]+", " ", k)
    k = collapse(k)
    return {"company_raw": raw, "company_name": display, "company_key": k or None, "flags": flags}


def legal_form_free(key: str | None) -> str | None:
    """Key without legal-form words; used only to list curation candidates (company_variants.csv)."""
    if not key:
        return None
    return collapse(re.sub(r"\b(private|limited|company|corporation|incorporated|llp|india)\b", " ", key))
