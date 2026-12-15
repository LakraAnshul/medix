"""Public API models (request/response). The frontend mirrors these in src/lib/medicineApi.ts."""
from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

MatchStatus = Literal[
    "exact",  # ingredient set, strengths, dosage form and release type all equal
    "needs_confirmation",  # something is missing or unverified: choose an option to continue
    "ambiguous",  # more than one candidate fits: choose one
    "related_only",  # same ingredients exist, but not at this strength / form / release type
    "no_match",
    "invalid_input",
]


class RecommendRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    # Set when the user picked one of the options returned earlier: resolves that exact formulation
    # without re-parsing text. Must be a UUID; access is still enforced by the database's RLS.
    medicine_id: UUID | None = None


class IngredientOut(BaseModel):
    name: str
    strength: str | None = None
    strength_value: float | None = None
    strength_unit: str | None = None


class MedicineOut(BaseModel):
    id: str
    name: str
    canonical_key: str
    ingredients: list[IngredientOut]
    dosage_form: str
    release_type: str
    is_combination: bool
    strength_summary: str
    data_quality_flag: bool = False


class SourceRef(BaseModel):
    source_code: str
    source_name: str
    source_file: str
    page: int | None = None
    serial: str | None = None
    order_number: str | None = None
    order_date: str | None = None
    drug_code: str | None = None


class PriceOut(BaseModel):
    label: str
    price_type: str
    price_type_label: str
    price: float
    basis: str
    price_unit: str | None = None
    unit_price: float | None = None
    unit: str | None = None
    pack_description: str | None = None
    pack_quantity: float | None = None
    tax_status: str
    tax_label: str
    brand_name: str | None = None
    manufacturer: str | None = None
    marketing_company: str | None = None
    history_status: str
    source: SourceRef


class ComparisonSide(BaseModel):
    kind: str
    label: str
    unit_price: float
    unit: str
    date: str | None = None
    source_name: str


class ComparisonOut(BaseModel):
    status: Literal["saving", "no_saving", "not_comparable"]
    unit: str | None = None
    reference: ComparisonSide | None = None
    alternative: ComparisonSide | None = None
    saving_per_unit: float | None = None
    saving_percent: float | None = None
    pack_quantity: float | None = None
    saving_per_pack: float | None = None
    notes: list[str] = Field(default_factory=list)


class OptionOut(BaseModel):
    label: str
    query: str
    medicine_id: str | None = None  # present for database formulations; absent for AI-suggested text
    detail: str | None = None


class RelatedOut(BaseModel):
    medicine: MedicineOut
    difference: Literal["strength", "dosage_form", "release_type", "strength_and_form"]
    difference_text: str
    has_jan_aushadhi: bool
    has_nppa_ceiling: bool
    query: str
    medicine_id: str


class ParsedIngredientOut(BaseModel):
    name: str
    strength: str | None = None


class ParsedOut(BaseModel):
    ingredients: list[ParsedIngredientOut] = Field(default_factory=list)
    dosage_form: str | None = None
    release_type: str | None = None
    brand: str | None = None


class AiHintOut(BaseModel):
    """What the AI *thinks* a brand contains. Unverified: never used to match, only offered as a chip."""

    ingredients: list[str]
    note: str


class ItemResult(BaseModel):
    input_text: str
    status: MatchStatus
    message: str
    parsed: ParsedOut
    matched_medicine: MedicineOut | None = None
    your_product: PriceOut | None = None
    jan_aushadhi: list[PriceOut] = Field(default_factory=list)
    nppa_ceiling: list[PriceOut] = Field(default_factory=list)
    nppa_retail: list[PriceOut] = Field(default_factory=list)
    retail_listing_count: int = 0
    comparison: ComparisonOut | None = None
    related: list[RelatedOut] = Field(default_factory=list)
    options: list[OptionOut] = Field(default_factory=list)
    ai_hint: AiHintOut | None = None
    assumptions: list[str] = Field(default_factory=list)


class Interpretation(BaseModel):
    method: Literal["rules", "ai"]
    provider: str | None = None
    model: str | None = None
    notes: list[str] = Field(default_factory=list)


class RecommendResponse(BaseModel):
    query: str
    interpretation: Interpretation
    results: list[ItemResult]
    data_notes: list[str]
    disclaimer: str
    dataset_version: str | None = None
