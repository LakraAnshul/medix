"""Internal domain types. Plain dataclasses: no I/O, no framework imports."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class Strength:
    """A normalised strength. Mass units are stored in mg so 1 g == 1000 mg compares equal.

    unit is one of: mg, iu, unit, percent, million_cfu, or a concentration such as mg/ml.
    basis is only meaningful for percent (w/w, w/v, v/v) and may be None when not stated.
    """

    value: Decimal
    unit: str
    basis: str | None = None


@dataclass
class QueryIngredient:
    raw: str
    name: str | None  # canonical base ingredient name, None when unresolved
    strength: Strength | None = None
    bare_number: Decimal | None = None  # a number with no unit next to it
    resolution: str = "none"  # exact | alias | salt_stripped | spelling | none


@dataclass
class ParsedItem:
    """One medicine mention, after extraction. Nothing here has been matched to the database yet."""

    mention: str
    ingredients: list[QueryIngredient] = field(default_factory=list)
    dosage_form: str | None = None
    release_type: str | None = None
    brand_term: str | None = None
    strengths: list[Strength] = field(default_factory=list)  # every strength found in the text
    bare_numbers: list[Decimal] = field(default_factory=list)
    hint_ingredients: list[str] = field(default_factory=list)  # LLM guess for a brand: UNVERIFIED
    ambiguous_split: bool = False  # "A and B": one combination product or two medicines?
    unresolved: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def resolved(self) -> bool:
        return bool(self.ingredients) and all(i.name for i in self.ingredients) and not self.unresolved

    @property
    def complete(self) -> bool:
        """Enough to match without asking anything: every ingredient resolved and given a strength."""
        return (
            self.resolved
            and not self.ambiguous_split
            and all(i.strength is not None for i in self.ingredients)
        )


@dataclass
class DbIngredient:
    component_order: int
    ingredient_name: str
    base_name: str
    is_active: bool
    strength_value: Decimal | None
    strength_unit: str | None
    strength_basis: str | None
    concentration_value: Decimal | None
    concentration_unit: str | None
    release_type: str | None = None
    raw_strength: str | None = None


@dataclass
class DbMedicine:
    id: str
    canonical_key: str
    canonical_name: str
    dosage_form: str
    release_type: str
    product_category: str
    ingredient_count: int
    is_combination: bool
    needs_review: bool
    review_reasons: list[str]
    ingredients: list[DbIngredient] = field(default_factory=list)

    @property
    def active_ingredients(self) -> list[DbIngredient]:
        return sorted((i for i in self.ingredients if i.is_active), key=lambda i: i.component_order)


@dataclass
class DbProduct:
    id: str
    medicine_id: str
    drug_code: str | None
    brand_name: str | None
    product_name: str
    raw_product_name: str
    manufacturer: str | None
    marketing_company: str | None
    pack_quantity: Decimal | None
    pack_unit: str | None
    raw_pack_description: str | None
    source_code: str | None = None


@dataclass
class DbPrice:
    id: str
    medicine_id: str
    product_id: str | None
    price: Decimal
    price_type: str
    price_basis: str
    price_unit: str | None
    normalized_unit_price: Decimal | None
    normalized_unit: str | None
    tax_status: str
    price_status: str
    history_status: str
    nlem_version: str | None
    source_order_number: str | None
    source_date: str | None
    source_page: int | None
    source_serial: str | None
    source_code: str
    source_name: str
    source_file: str
    needs_review: bool
    review_reasons: list[str]
    product: DbProduct | None = None
