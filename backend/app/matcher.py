"""Deterministic formulation matching.

Two medicines "match" here only when ALL of these are equal:
  * the set of active ingredients (so Paracetamol != Paracetamol + Caffeine)
  * the strength of every ingredient (unit-normalised: 1 g == 1000 mg)
  * the dosage form (tablet != capsule != syrup ...)
  * the release type (plain != sustained release != enteric coated ...)

This module never calls an LLM and never states that different formulations are interchangeable.
Anything that is not an exact match is reported as a *related* product with the single reason it
differs, so a person (or a later, safety-reviewed phase) decides what to do with it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .domain import DbIngredient, DbMedicine, Strength
from .units import DB_PERCENT_BASIS, display_strength, strengths_equal


@dataclass
class SpecIngredient:
    name: str
    strength: Strength | None


@dataclass
class Spec:
    ingredients: list[SpecIngredient]
    dosage_form: str | None = None
    release_type: str | None = None  # None = not stated

    @property
    def names(self) -> list[str]:
        return sorted(i.name for i in self.ingredients)

    @property
    def strengths_known(self) -> bool:
        return all(i.strength is not None for i in self.ingredients)


def db_strengths(ing: DbIngredient) -> list[Strength]:
    """All comparable representations of a stored strength (absolute and, for liquids, concentration)."""
    out: list[Strength] = []
    if ing.concentration_value is not None and ing.concentration_unit:
        out.append(Strength(ing.concentration_value, ing.concentration_unit.lower()))
    if ing.strength_value is not None and ing.strength_unit:
        unit = ing.strength_unit.lower()
        if unit == "percent":
            out.append(Strength(ing.strength_value, "percent", DB_PERCENT_BASIS.get(ing.strength_basis or "percent")))
        else:
            out.append(Strength(ing.strength_value, unit))
    return out


def ingredient_matches(spec: Strength, ing: DbIngredient) -> bool:
    """True when the stored ingredient has a strength equal to `spec` in the same kind (absolute vs concentration)."""
    if "/" in spec.unit:  # concentration, e.g. mg/ml
        return any(strengths_equal(spec, s) for s in db_strengths(ing) if "/" in s.unit)
    return any(strengths_equal(spec, s) for s in db_strengths(ing) if "/" not in s.unit)


def same_ingredient_set(spec: Spec, med: DbMedicine) -> bool:
    active = med.active_ingredients
    return len(active) == len(spec.ingredients) and sorted(i.base_name for i in active) == spec.names


def strengths_match(spec: Spec, med: DbMedicine) -> bool:
    """True when every spec ingredient has a stored ingredient of the same name with an equal strength."""
    remaining = list(med.active_ingredients)
    for want in spec.ingredients:
        if want.strength is None:
            return False
        hit = next((d for d in remaining if d.base_name == want.name and ingredient_matches(want.strength, d)), None)
        if hit is None:
            return False
        remaining.remove(hit)
    return True


Difference = Literal["strength", "dosage_form", "release_type", "strength_and_form"]


@dataclass
class Related:
    medicine: DbMedicine
    difference: Difference
    text: str


@dataclass
class Decision:
    kind: Literal["exact", "ambiguous", "need_strength", "need_form", "need_release", "related_only", "none"]
    exact: list[DbMedicine] = field(default_factory=list)
    options: list[DbMedicine] = field(default_factory=list)
    related: list[Related] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    reason: str = ""


def pretty(value: str) -> str:
    return value.replace("_", " ")


def strength_summary(med: DbMedicine) -> str:
    parts = []
    for ing in med.active_ingredients:
        pick = primary_strength(ing)
        parts.append(display_strength(pick) if pick else "strength n/a")
    return " + ".join(parts)


def describe_release(release: str) -> str:
    return "standard release" if release == "not_specified" else pretty(release)


def _related(spec: Spec, med: DbMedicine) -> Related:
    s_ok = spec.strengths_known and strengths_match(spec, med)
    f_ok = spec.dosage_form is None or med.dosage_form == spec.dosage_form
    want_release = spec.release_type or "not_specified"
    r_ok = med.release_type == want_release
    if s_ok and f_ok and not r_ok:
        return Related(
            med,
            "release_type",
            f"Same ingredients, strength and form, but {describe_release(med.release_type)} "
            f"(you asked for {describe_release(want_release)}).",
        )
    if s_ok and not f_ok:
        return Related(med, "dosage_form", f"Same ingredients and strength, but a {pretty(med.dosage_form)}.")
    if not s_ok and f_ok:
        return Related(med, "strength", f"Same ingredients, different strength: {strength_summary(med)}.")
    return Related(
        med, "strength_and_form", f"Same ingredients; {strength_summary(med)} {pretty(med.dosage_form)}."
    )


def classify_related(spec: Spec, candidates: list[DbMedicine], exclude: set[str]) -> list[Related]:
    out = [_related(spec, m) for m in candidates if m.id not in exclude]
    order = {"release_type": 0, "dosage_form": 1, "strength": 2, "strength_and_form": 3}
    return sorted(out, key=lambda r: (order[r.difference], r.medicine.canonical_key))


def decide(spec: Spec, candidates: list[DbMedicine]) -> Decision:
    """Pick the exact match(es) for `spec` among `candidates` (medicines containing a pivot ingredient)."""
    same = [m for m in candidates if m.product_category == "medicine" and same_ingredient_set(spec, m)]
    if not same:
        return Decision("none", reason="No medicine with exactly this set of active ingredients.")

    if not spec.strengths_known:
        return Decision("need_strength", options=same, related=classify_related(spec, same, set()))

    by_strength = [m for m in same if strengths_match(spec, m)]
    if not by_strength:
        return Decision(
            "related_only",
            related=classify_related(spec, same, set()),
            reason="These ingredients exist in the data, but not at this strength.",
        )

    assumptions: list[str] = []
    if spec.dosage_form:
        pool = [m for m in by_strength if m.dosage_form == spec.dosage_form]
        if not pool:
            return Decision(
                "related_only",
                related=classify_related(spec, same, set()),
                reason="This ingredient and strength exist, but not in this dosage form.",
            )
    else:
        forms = sorted({m.dosage_form for m in by_strength})
        if len(forms) > 1:
            return Decision("need_form", options=by_strength, related=classify_related(spec, same, set()))
        pool = by_strength
        assumptions.append(
            f"Dosage form was not stated; {pretty(forms[0])} is the only form in the data for this strength."
        )

    want_release = spec.release_type or "not_specified"
    exact = [m for m in pool if m.release_type == want_release]
    if not exact:
        if spec.release_type is None:
            # e.g. pantoprazole 40 mg tablet exists only as enteric-coated / gastro-resistant
            return Decision("need_release", options=pool, related=classify_related(spec, same, set()))
        return Decision(
            "related_only",
            related=classify_related(spec, same, set()),
            reason=f"This exists in the data, but not as {pretty(want_release)}.",
        )

    if len(exact) > 1:
        return Decision("ambiguous", options=exact, related=classify_related(spec, same, {m.id for m in exact}))
    return Decision(
        "exact",
        exact=exact,
        related=classify_related(spec, same, {m.id for m in exact}),
        assumptions=assumptions,
    )


# --------------------------------------------------------------------------- query text for chips

_FORM_WORDS = {"oral_strip": "oral strip", "chewing_gum": "chewing gum"}
_SKIP_FORMS = {"other", "device", "consumable"}


def medicine_query_text(med: DbMedicine) -> str | None:
    """A query string that this service parses back to exactly this medicine (used for option chips)."""
    if med.dosage_form in _SKIP_FORMS:
        return None
    parts = []
    for ing in med.active_ingredients:
        pick = primary_strength(ing)
        if pick is None or pick.unit not in {"mg", "iu", "unit", "percent", "mg/ml", "iu/ml", "unit/ml", "mg/g"}:
            return None
        parts.append(f"{ing.base_name} {display_strength(pick)}")
    form = _FORM_WORDS.get(med.dosage_form, pretty(med.dosage_form))
    release = "" if med.release_type == "not_specified" else f" {pretty(med.release_type)}"
    return f"{' + '.join(parts)} {form}{release}".strip()


def primary_strength(ing: DbIngredient) -> Strength | None:
    """The strength a label would print: concentration for liquids, otherwise the absolute strength."""
    shown = db_strengths(ing)
    conc = next((s for s in shown if "/" in s.unit), None)
    return conc or (shown[-1] if shown else None)


def medicine_label(med: DbMedicine) -> str:
    ings = " + ".join(
        f"{i.base_name.title()} {display_strength(s) if (s := primary_strength(i)) else ''}".strip()
        for i in med.active_ingredients
    )
    release = "" if med.release_type == "not_specified" else f" ({pretty(med.release_type)})"
    return f"{ings} {pretty(med.dosage_form)}{release}"


def spec_from_medicine(med: DbMedicine) -> Spec:
    return Spec(
        ingredients=[SpecIngredient(i.base_name, primary_strength(i)) for i in med.active_ingredients],
        dosage_form=med.dosage_form,
        release_type=None if med.release_type == "not_specified" else med.release_type,
    )


def related_for(med: DbMedicine, candidates: list[DbMedicine]) -> list[Related]:
    """Other formulations with the same ingredient set, each tagged with how it differs."""
    spec = spec_from_medicine(med)
    same = [c for c in candidates if c.id != med.id and same_ingredient_set(spec, c)]
    return classify_related(spec, same, set())
