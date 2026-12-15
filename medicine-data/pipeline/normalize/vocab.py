"""Loaders for the curated vocabulary CSVs (cached, read-only)."""
from __future__ import annotations

import csv
from functools import lru_cache

from .. import config


@lru_cache(maxsize=None)
def rows(name: str) -> tuple[dict, ...]:
    with open(config.VOCAB / f"{name}.csv", "r", encoding="utf-8", newline="") as f:
        return tuple(csv.DictReader(f))


@lru_cache(maxsize=None)
def column_set(name: str, col: str) -> frozenset:
    return frozenset(r[col].strip().lower() for r in rows(name) if r[col].strip())


def dosage_form_values() -> list[str]:
    seen: list[str] = []
    for r in rows("dosage_forms"):
        if r["dosage_form"] not in seen:
            seen.append(r["dosage_form"])
    return seen


RELEASE_TYPES = ["not_specified", "immediate_release", "sustained_release", "extended_release", "prolonged_release",
                 "controlled_release", "modified_release", "delayed_release", "enteric_coated", "gastro_resistant",
                 "mixed_release"]
PRODUCT_CATEGORIES = ["medicine", "medical_device", "surgical_consumable", "other", "unknown"]
STRENGTH_BASES = ["per_unit_dose", "per_volume", "per_mass", "percent_w_w", "percent_w_v", "percent_v_v", "percent",
                  "per_dose", "unspecified"]
PRICE_BASES = ["per_unit", "per_pack", "unspecified"]
TAX_STATUSES = ["excluding_taxes", "excluding_local_taxes_gst", "not_stated"]
PRICE_TYPES = ["jan_aushadhi_mrp", "nppa_ceiling_price", "nppa_retail_price"]
HISTORY_STATUSES = ["latest", "historical", "conflicting", "probable_duplicate", "single"]
LINK_TYPES = ["exact_overlap", "near_overlap", "conflicting_price", "conflicting_so", "exact_duplicate",
              "probable_duplicate", "historical_version"]
