"""Price presentation and the Jan Aushadhi comparison.

Rules (all arithmetic is Decimal, nothing is converted unless both sides share a normalised unit):
  * Only primary sources are used: Jan Aushadhi MRP, NPPA ceiling price, NPPA retail price.
    Pharma Sahi Daam rows are kept in the database as a historical source and are not shown here.
  * A saving is computed per normalised unit (e.g. per tablet) and only when both prices have the
    same unit. Pack prices are never compared with per-unit prices directly.
  * The reference price is the brand's own notified retail price when the user named a brand that
    is in the data, otherwise the NPPA ceiling price. Retail prices are historical notified prices as
    of their order date, never "today's price".
  * This module reports price differences only. It makes no statement about clinical equivalence.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .domain import DbPrice
from .schemas import ComparisonOut, ComparisonSide, PriceOut, SourceRef

JA, CEILING, RETAIL = "jan_aushadhi", "nppa_ceiling", "nppa_retail"

PRICE_TYPE_LABEL = {
    "jan_aushadhi_mrp": "Jan Aushadhi MRP",
    "nppa_ceiling_price": "NPPA ceiling price",
    "nppa_retail_price": "NPPA notified retail price",
}
TAX_LABEL = {
    "excluding_taxes": "excl. taxes",
    "excluding_local_taxes_gst": "excl. local taxes/GST",
    "not_stated": "tax status not stated in source",
}
MAX_RETAIL_SHOWN = 6


def _q(d: Decimal, places: int = 4) -> float:
    return float(d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _date_key(p: DbPrice) -> str:
    return p.source_date or ""


def split_sources(prices: list[DbPrice]) -> tuple[list[DbPrice], list[DbPrice], list[DbPrice]]:
    ja = [p for p in prices if p.source_code == JA]
    ceiling = [p for p in prices if p.source_code == CEILING]
    retail = [p for p in prices if p.source_code == RETAIL]
    ja.sort(key=lambda p: (p.normalized_unit_price is None, p.normalized_unit_price or Decimal(0)))
    ceiling.sort(key=_date_key, reverse=True)
    retail.sort(key=_date_key, reverse=True)
    return ja, ceiling, retail


def price_label(p: DbPrice) -> str:
    prod = p.product
    if p.source_code == RETAIL and prod:
        return prod.brand_name or prod.product_name or "NPPA retail listing"
    if p.source_code == JA and prod:
        return prod.raw_product_name or prod.product_name
    return "NPPA ceiling price (per formulation)"


def to_price_out(p: DbPrice) -> PriceOut:
    prod = p.product
    pack_q = prod.pack_quantity if prod else None
    pack_desc = prod.raw_pack_description if prod else None
    if p.source_code == JA and prod and prod.pack_quantity and prod.pack_unit and not pack_desc:
        pack_desc = f"{prod.pack_quantity.normalize():f} {prod.pack_unit}"
    return PriceOut(
        label=price_label(p),
        price_type=p.price_type,
        price_type_label=PRICE_TYPE_LABEL.get(p.price_type, p.price_type),
        price=_q(p.price, 2),
        basis=p.price_basis,
        price_unit=p.price_unit,
        unit_price=_q(p.normalized_unit_price) if p.normalized_unit_price is not None else None,
        unit=p.normalized_unit,
        pack_description=pack_desc,
        pack_quantity=float(pack_q) if pack_q is not None else None,
        tax_status=p.tax_status,
        tax_label=TAX_LABEL.get(p.tax_status, p.tax_status),
        brand_name=prod.brand_name if prod else None,
        manufacturer=prod.manufacturer if prod else None,
        marketing_company=prod.marketing_company if prod else None,
        history_status=p.history_status,
        source=SourceRef(
            source_code=p.source_code,
            source_name=p.source_name,
            source_file=p.source_file,
            page=p.source_page,
            serial=p.source_serial,
            order_number=p.source_order_number,
            order_date=p.source_date,
            drug_code=prod.drug_code if prod else None,
        ),
    )


def _side(kind: str, p: DbPrice) -> ComparisonSide:
    assert p.normalized_unit_price is not None and p.normalized_unit
    return ComparisonSide(
        kind=kind,
        label=price_label(p),
        unit_price=_q(p.normalized_unit_price),
        unit=p.normalized_unit,
        date=p.source_date,
        source_name=p.source_name,
    )


def _comparable(p: DbPrice) -> bool:
    return p.normalized_unit_price is not None and bool(p.normalized_unit) and p.normalized_unit_price > 0


def build_comparison(
    your_price: DbPrice | None, ceiling: list[DbPrice], ja: list[DbPrice]
) -> ComparisonOut | None:
    """Jan Aushadhi vs. the best available reference. None when there is no Jan Aushadhi product."""
    if not ja:
        return None
    ja_ok = [p for p in ja if _comparable(p)]
    if not ja_ok:
        return ComparisonOut(
            status="not_comparable",
            notes=["The Jan Aushadhi price could not be converted to a per-unit price."],
        )
    best = min(ja_ok, key=lambda p: p.normalized_unit_price)  # type: ignore[arg-type,return-value]
    unit = best.normalized_unit

    ref: DbPrice | None = None
    kind = ""
    if your_price is not None and _comparable(your_price) and your_price.normalized_unit == unit:
        ref, kind = your_price, "your_product"
    else:
        for c in ceiling:
            if _comparable(c) and c.normalized_unit == unit:
                ref, kind = c, "nppa_ceiling"
                break

    notes: list[str] = []
    if ref is None:
        notes.append(
            "No price in the same unit is available to compare against "
            f"(Jan Aushadhi is priced per {unit})."
        )
        return ComparisonOut(status="not_comparable", unit=unit, alternative=_side("jan_aushadhi", best), notes=notes)

    ref_price, ja_price = ref.normalized_unit_price, best.normalized_unit_price
    assert ref_price is not None and ja_price is not None
    saving = ref_price - ja_price
    pct = (saving / ref_price * 100) if ref_price else Decimal(0)

    pack_q = best.product.pack_quantity if best.product else None
    per_pack = saving * pack_q if (pack_q and saving > 0) else None

    if kind == "nppa_ceiling":
        notes.append(
            "The NPPA ceiling price is the maximum legal price before taxes, not necessarily what a "
            "pharmacy charges; the real saving against a given brand can be smaller or larger."
        )
    else:
        notes.append(
            f"The brand price is the retail price notified on {ref.source_date or 'an earlier date'} "
            f"(order {ref.source_order_number or 'n/a'}); it is not today's price."
        )
    notes.append("Jan Aushadhi MRP does not state whether taxes are included; NPPA prices exclude taxes.")

    return ComparisonOut(
        status="saving" if saving > 0 else "no_saving",
        unit=unit,
        reference=_side(kind, ref),
        alternative=_side("jan_aushadhi", best),
        saving_per_unit=_q(saving) if saving > 0 else None,
        saving_percent=float(pct.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if saving > 0 else None,
        pack_quantity=float(pack_q) if pack_q else None,
        saving_per_pack=_q(per_pack, 2) if per_pack is not None else None,
        notes=notes,
    )


def latest_price_for_product(prices: list[DbPrice], product_id: str) -> DbPrice | None:
    rows = [p for p in prices if p.product_id == product_id]
    return max(rows, key=_date_key) if rows else None
