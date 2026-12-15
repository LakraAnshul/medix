"""Canonical keys, strict keys, display names, search fields and product identity (plan §4.6, §5.5a)."""
from __future__ import annotations

from .names import name_key
from .strength import fmt_dec, render_strength, strength_key_part


def _sort_key(c: dict):
    v = c.get("strength_value")
    return (c.get("base_ingredient_name") or "", v if v is not None else -1, c.get("strength_unit") or "")


def _component_part(c: dict, strict: bool) -> str:
    name = c["normalized_ingredient_name"] if strict else c["base_ingredient_name"]
    if c.get("strength_value") is None and c.get("strength_unit") != "ratio":
        raw = c.get("raw_strength_unassigned")
        return f"{name}|raw:{raw}" if raw else f"{name}||"
    return f"{name}|{strength_key_part(c, stated=strict)}"


def active_components(components: list[dict]) -> list[dict]:
    return [c for c in components if c.get("is_active")]


def build_canonical_key(components: list[dict], dosage_form: str, release_type: str, category: str,
                        normalized_name: str) -> str:
    if category != "medicine":
        return f"{category}|{normalized_name}"
    act = sorted(active_components(components), key=_sort_key)
    if not act:
        return f"unknown|{normalized_name}"
    key = " + ".join(_component_part(c, False) for c in act) + f"|{dosage_form}"
    if release_type and release_type != "not_specified":
        key += f"|{release_type}"
    return key


def build_strict_key(components: list[dict], dosage_form: str, release_type: str, category: str,
                     normalized_name: str) -> str:
    if category != "medicine":
        return f"{category}|{normalized_name}"
    act = sorted(active_components(components), key=lambda c: (c.get("normalized_ingredient_name") or "",) + _sort_key(c)[1:])
    if not act:
        return f"unknown|{normalized_name}"
    key = " + ".join(_component_part(c, True) for c in act) + f"|{dosage_form}"
    if release_type and release_type != "not_specified":
        key += f"|{release_type}"
    return key


def _title(s: str) -> str:
    return " ".join(w if any(ch.isdigit() for ch in w) else w[:1].upper() + w[1:] for w in s.split())


def render_canonical_name(components: list[dict], dosage_form: str, release_type: str, category: str,
                          display_name: str) -> str:
    if category != "medicine":
        return display_name
    act = sorted(active_components(components), key=_sort_key)
    if not act:
        return display_name
    parts = []
    for c in act:
        s = render_strength(c) if c.get("strength_value") is not None else ""
        parts.append(f"{_title(c['base_ingredient_name'])} {s}".strip())
    name = " + ".join(parts) + " " + _title(dosage_form.replace("_", " "))
    if release_type and release_type != "not_specified":
        name += f" ({release_type.replace('_', ' ').capitalize()})"
    return name


def search_fields(components: list[dict], dosage_form: str, release_type: str, canonical_name: str) -> dict:
    act = sorted(active_components(components), key=_sort_key)
    from .text import ascii_fold
    return {
        "search_name": ascii_fold(canonical_name).lower(),
        "search_ingredients": " + ".join(sorted({c["base_ingredient_name"] for c in act})),
        "search_formulation": " + ".join(
            f"{c['base_ingredient_name']} {render_strength(c) if c.get('strength_value') is not None else ''}".strip()
            for c in act),
        "search_strength": " + ".join(render_strength(c) for c in act if c.get("strength_value") is not None),
        "search_dosage_form": dosage_form + (f" {release_type}" if release_type and release_type != "not_specified" else ""),
    }


def build_product_identity_key(source_code: str, canonical_key: str, *, manufacturer_key=None,
                               marketing_company_key=None, brand_name=None, price_unit=None,
                               price_unit_quantity=None, raw_units=None, product_name=None, pack_quantity=None,
                               pack_unit=None, raw_pack_description=None) -> str:
    """One function for products and retail/JA history grouping (plan §5.5a)."""
    if source_code == "nppa_retail":
        unit_part = price_unit if price_unit else "raw:" + name_key(raw_units or "")
        return "|".join([canonical_key, manufacturer_key or "", marketing_company_key or "",
                         name_key(brand_name) if brand_name else "", unit_part,
                         fmt_dec(price_unit_quantity) if price_unit_quantity is not None else ""])
    if pack_quantity is None:
        tail = ["raw:" + name_key(raw_pack_description or ""), ""]
    else:
        tail = [fmt_dec(pack_quantity), pack_unit or ""]
    return "|".join([canonical_key, name_key(product_name or "")] + tail)
