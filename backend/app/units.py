"""Deterministic unit, dosage-form and release-type normalisation.

Everything here is a plain lookup or regex. The vocabularies mirror the Phase 1 database
(`medicines.dosage_form`, `medicines.release_type`, `medicine_ingredients.strength_unit`), and are
deliberately strict: a synonym only maps to a database value when the two words mean the same thing
on a medicine label. Nothing here states that two different database values are interchangeable.
"""
from __future__ import annotations

import re
from decimal import Decimal

from .domain import Strength

# --------------------------------------------------------------------------- dosage forms

# Longest / most specific patterns first: "eye drops" must win over "drops".
_FORM_PATTERNS: list[tuple[str, str]] = [
    (r"powder\s+for\s+(?:injection|inj)", "powder_for_injection"),
    (r"eye\s*drops?|ophthalmic\s+drops?", "eye_drops"),
    (r"ear\s*drops?", "ear_drops"),
    (r"nasal\s*spray", "nasal_spray"),
    (r"nebuli[sz]er\s+solution", "nebuliser_solution"),
    (r"oral\s+liquid", "oral_liquid"),
    (r"oral\s+suspension|suspension|susp", "suspension"),
    (r"syrup|syp", "syrup"),
    (r"injections?|injectable|inj", "injection"),
    (r"infusion", "infusion"),
    (r"tablets?|tabs?", "tablet"),
    (r"capsules?|caps?", "capsule"),
    (r"creams?", "cream"),
    (r"ointments?", "ointment"),
    (r"gels?", "gel"),
    (r"lotions?", "lotion"),
    (r"drops?", "drops"),
    (r"sprays?", "spray"),
    (r"inhalers?", "inhaler"),
    (r"suppositor(?:y|ies)", "suppository"),
    (r"sachets?", "sachet"),
    (r"patch(?:es)?", "patch"),
    (r"lozenges?", "lozenge"),
    (r"granules?", "granules"),
    (r"powders?", "powder"),
    (r"solutions?", "solution"),
    (r"mouth\s*wash(?:es)?", "mouthwash"),
    (r"shampoos?", "shampoo"),
    (r"pastes?", "paste"),
    (r"vaccines?", "vaccine"),
    (r"kits?", "kit"),
    (r"pessar(?:y|ies)", "pessary"),
    (r"oral\s+strips?", "oral_strip"),
    (r"chewing\s+gums?", "chewing_gum"),
    (r"medical\s+gas", "medical_gas"),
]
_FORM_RES = [(re.compile(rf"(?<![a-z]){p}(?![a-z])", re.I), v) for p, v in _FORM_PATTERNS]

DOSAGE_FORMS = {v for _, v in _FORM_PATTERNS}


def extract_dosage_form(text: str) -> tuple[str | None, str]:
    """Return (form, text-with-form-words-removed). The first (most specific) pattern that hits wins."""
    for rx, value in _FORM_RES:
        if rx.search(text):
            return value, rx.sub(" ", text)
    return None, text


def normalize_dosage_form(word: str | None) -> str | None:
    """Map a free-text form word (e.g. from the LLM) to the database vocabulary, or None."""
    if not word:
        return None
    w = word.strip().lower().replace("_", " ")
    if w.replace(" ", "_") in DOSAGE_FORMS:
        return w.replace(" ", "_")
    form, rest = extract_dosage_form(f" {w} ")
    return form if form and not rest.strip() else None


def form_present_in_text(form: str, text: str) -> bool:
    """True when `text` itself contains a word that maps to `form` (guards against LLM invention)."""
    found, _ = extract_dosage_form(f" {text.lower()} ")
    if found == form:
        return True
    return any(rx.search(text) for rx, value in _FORM_RES if value == form)


# --------------------------------------------------------------------------- release types

_RELEASE_PATTERNS: list[tuple[str, str]] = [
    (r"sustained[\s-]*release|s\.?r\.?", "sustained_release"),
    (r"extended[\s-]*release|x\.?r\.?|x\.?l\.?|e\.?r\.?", "extended_release"),
    (r"prolonged[\s-]*release", "prolonged_release"),
    (r"controlled[\s-]*release|c\.?r\.?", "controlled_release"),
    (r"modified[\s-]*release", "modified_release"),
    (r"delayed[\s-]*release", "delayed_release"),
    (r"enteric[\s-]*coated", "enteric_coated"),
    (r"gastro[\s-]*resistant", "gastro_resistant"),
    (r"immediate[\s-]*release|i\.?r\.?", "immediate_release"),
]
# Short abbreviations are only accepted as standalone tokens.
_ABBREV = {"s.r.", "sr", "x.r.", "xr", "x.l.", "xl", "e.r.", "er", "c.r.", "cr", "i.r.", "ir"}
_RELEASE_RES = [
    (re.compile(rf"(?<![a-z0-9]){p}(?![a-z0-9])", re.I), v) for p, v in _RELEASE_PATTERNS
]

RELEASE_TYPES = {v for _, v in _RELEASE_PATTERNS} | {"not_specified"}


def extract_release_type(text: str) -> tuple[str | None, str]:
    for rx, value in _RELEASE_RES:
        m = rx.search(text)
        if m:
            token = m.group(0).lower().replace(" ", "")
            if len(token) <= 4 and token not in _ABBREV:
                continue
            return value, rx.sub(" ", text)
    return None, text


def normalize_release_type(word: str | None) -> str | None:
    if not word:
        return None
    w = word.strip().lower()
    if w in {"not_specified", "none", "unspecified", ""}:
        return None
    if w.replace(" ", "_") in RELEASE_TYPES:
        return w.replace(" ", "_")
    rel, rest = extract_release_type(f" {w} ")
    return rel if rel and not rest.strip() else None


def release_present_in_text(release: str, text: str) -> bool:
    for rx, value in _RELEASE_RES:
        if value == release and rx.search(text):
            return True
    return False


# --------------------------------------------------------------------------- strengths

_MASS_TO_MG = {
    "mg": Decimal(1),
    "g": Decimal(1000),
    "gm": Decimal(1000),
    "gram": Decimal(1000),
    "grams": Decimal(1000),
    "mcg": Decimal("0.001"),
    "ug": Decimal("0.001"),
    "µg": Decimal("0.001"),
    "μg": Decimal("0.001"),
}

_PERCENT_BASIS = {"w/w": "w/w", "w/v": "w/v", "v/v": "v/v"}

#: database strength_basis for percent -> the basis label used by this service
DB_PERCENT_BASIS = {
    "percent_w_w": "w/w",
    "percent_w_v": "w/v",
    "percent_v_v": "v/v",
    "percent": None,
}


def normalize_percent_basis(raw: str | None) -> str | None:
    if not raw:
        return None
    return _PERCENT_BASIS.get(re.sub(r"\s+", "", raw.lower()))


def to_strength(value: Decimal, unit: str, *, basis: str | None = None) -> Strength | None:
    """Normalise a (value, unit) pair, or None when the unit is not understood."""
    u = unit.strip().lower().rstrip(".")
    if u in _MASS_TO_MG:
        return Strength(value * _MASS_TO_MG[u], "mg")
    if u == "iu":
        return Strength(value, "iu")
    if u in {"unit", "units"}:
        return Strength(value, "unit")
    if u in {"%", "percent"}:
        return Strength(value, "percent", basis)
    return None


def to_concentration(
    value: Decimal, unit: str, per_value: Decimal | None, per_unit: str
) -> Strength | None:
    """`250 mg per 5 ml` -> 50 mg/ml. Returns None for units we do not model."""
    per_u = per_unit.strip().lower()
    num = to_strength(value, unit)
    if num is None or num.unit not in {"mg", "iu", "unit"}:
        return None
    denom = per_value if per_value is not None else Decimal(1)
    if denom <= 0:
        return None
    if per_u in {"ml", "milliliter", "millilitre"}:
        den_unit = "ml"
    elif per_u == "l":
        den_unit, denom = "ml", denom * 1000
    elif per_u in {"g", "gm"}:
        den_unit = "g"
    else:
        return None
    return Strength((num.value / denom).normalize(), f"{num.unit}/{den_unit}")


def strengths_equal(a: Strength, b: Strength) -> bool:
    return a.unit == b.unit and a.value == b.value and (a.basis or None) == (b.basis or None)


def display_strength(s: Strength) -> str:
    v = s.value.normalize()
    text = f"{v:f}" if v == v.to_integral() else f"{v:f}".rstrip("0").rstrip(".")
    if s.unit == "percent":
        basis = f" {s.basis}" if s.basis else ""
        return f"{text}%{basis}"
    unit = {"iu": "IU", "unit": "units", "million_cfu": "million CFU"}.get(s.unit, s.unit)
    return f"{text} {unit}"
