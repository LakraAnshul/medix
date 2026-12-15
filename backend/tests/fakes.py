"""In-memory stand-in for the Supabase repository, shaped like the real Phase 1 data."""
from __future__ import annotations

from decimal import Decimal

from app.domain import DbIngredient, DbMedicine, DbPrice, DbProduct
from app.vocabulary import Vocabulary


def D(v) -> Decimal:
    return Decimal(str(v))


def ing(order, base, value=None, unit="mg", *, basis="per_unit_dose", conc=None, conc_unit=None, active=True):
    return DbIngredient(
        component_order=order,
        ingredient_name=base.upper(),
        base_name=base,
        is_active=active,
        strength_value=D(value) if value is not None else None,
        strength_unit=unit if value is not None else None,
        strength_basis=basis if value is not None else "unspecified",
        concentration_value=D(conc) if conc is not None else None,
        concentration_unit=conc_unit,
    )


def med(mid, key, ingredients, form="tablet", release="not_specified", reasons=None):
    return DbMedicine(
        id=mid,
        canonical_key=key,
        canonical_name=key,
        dosage_form=form,
        release_type=release,
        product_category="medicine",
        ingredient_count=len(ingredients),
        is_combination=len(ingredients) > 1,
        needs_review=bool(reasons),
        review_reasons=reasons or [],
        ingredients=ingredients,
    )


def product(pid, mid, *, brand=None, name="", drug_code=None, pack_q=None, pack_unit=None, pack_desc=None, source="nppa_retail"):
    return DbProduct(
        id=pid,
        medicine_id=mid,
        drug_code=drug_code,
        brand_name=brand,
        product_name=name or brand or "",
        raw_product_name=name or brand or "",
        manufacturer="Acme Labs" if source == "nppa_retail" else None,
        marketing_company="Acme Pharma" if source == "nppa_retail" else None,
        pack_quantity=D(pack_q) if pack_q is not None else None,
        pack_unit=pack_unit,
        raw_pack_description=pack_desc,
        source_code=source,
    )


SOURCES = {
    "jan_aushadhi": ("Jan Aushadhi Product Price List", "Jan_Aushadhi_Price.csv"),
    "nppa_ceiling": ("NPPA All Drugs Ceiling Prices", "NPPA_CEILING_PRICE.pdf"),
    "nppa_retail": ("NPPA Retail Price Information", "NPPA_RETAIL_PRICE.pdf"),
}
PRICE_TYPES = {
    "jan_aushadhi": ("jan_aushadhi_mrp", "per_pack", "not_stated"),
    "nppa_ceiling": ("nppa_ceiling_price", "per_unit", "excluding_taxes"),
    "nppa_retail": ("nppa_retail_price", "per_unit", "excluding_local_taxes_gst"),
}


def price(pid, mid, source, amount, unit_price, unit="tablet", *, prod=None, date=None, order=None, page=1, history="single"):
    ptype, basis, tax = PRICE_TYPES[source]
    name, file = SOURCES[source]
    return DbPrice(
        id=pid,
        medicine_id=mid,
        product_id=prod.id if prod else None,
        price=D(amount),
        price_type=ptype,
        price_basis=basis,
        price_unit="pack" if basis == "per_pack" else unit,
        normalized_unit_price=D(unit_price) if unit_price is not None else None,
        normalized_unit=unit if unit_price is not None else None,
        tax_status=tax,
        price_status="listed",
        history_status=history,
        nlem_version=None,
        source_order_number=order,
        source_date=date,
        source_page=page,
        source_serial="1",
        source_code=source,
        source_name=name,
        source_file=file,
        needs_review=False,
        review_reasons=[],
        product=prod,
    )


class FakeRepository:
    def __init__(self, medicines, prices=None, products=None):
        self.medicines = {m.id: m for m in medicines}
        self._prices: dict[str, list[DbPrice]] = {}
        for p in prices or []:
            self._prices.setdefault(p.medicine_id, []).append(p)
        self.products = products or []
        self.calls: list[str] = []

    async def validate_session(self) -> str:
        return "user-1"

    async def dataset_version(self):
        return "p1-test"

    async def ingredient_bases(self):
        return sorted({i.base_name for m in self.medicines.values() for i in m.ingredients if i.is_active})

    async def ingredient_aliases(self):
        return {"amoxycillin": "amoxicillin", "cetrizine": "cetirizine", "acetaminophen": "paracetamol"}

    async def count_with_ingredient(self, base_name):
        return sum(1 for m in self.medicines.values() if any(i.base_name == base_name and i.is_active for i in m.ingredients))

    async def medicines_with_ingredient(self, base_name):
        self.calls.append(f"with:{base_name}")
        return [m for m in self.medicines.values() if any(i.base_name == base_name and i.is_active for i in m.ingredients)]

    async def medicines_by_ids(self, ids):
        return [self.medicines[i] for i in ids if i in self.medicines]

    async def prices_for(self, medicine_ids):
        return {mid: list(self._prices.get(mid, [])) for mid in medicine_ids}

    async def find_brand_products(self, tokens):
        toks = [t.lower() for t in tokens]
        return [p for p in self.products if p.brand_name and all(t in p.brand_name.lower() for t in toks)]


def build_catalogue() -> FakeRepository:
    """Paracetamol / amoxicillin / metformin / pantoprazole / cetirizine / azithromycin, like the real data."""
    meds = [
        med("m-pcm650", "paracetamol|650|mg|tablet", [ing(1, "paracetamol", 650)]),
        med("m-pcm500", "paracetamol|500|mg|tablet", [ing(1, "paracetamol", 500)]),
        med("m-pcm650-caf", "caffeine|50|mg + paracetamol|650|mg|tablet", [ing(1, "paracetamol", 650), ing(2, "caffeine", 50)]),
        med("m-pcm125-sup", "paracetamol|125|mg|suppository", [ing(1, "paracetamol", 125)], form="suppository"),
        med(
            "m-pcm-susp",
            "paracetamol|50|mg/ml|suspension",
            [ing(1, "paracetamol", 250, basis="per_volume", conc=50, conc_unit="mg/ml")],
            form="suspension",
        ),
        med("m-amx500cap", "amoxicillin|500|mg|capsule", [ing(1, "amoxicillin", 500)], form="capsule"),
        med(
            "m-amxclav",
            "amoxicillin|500|mg + clavulanic acid|125|mg|tablet",
            [ing(1, "amoxicillin", 500), ing(2, "clavulanic acid", 125)],
        ),
        med("m-met500", "metformin|500|mg|tablet", [ing(1, "metformin", 500)], reasons=["price_unit_completed"]),
        med("m-met500sr", "metformin|500|mg|tablet|sustained_release", [ing(1, "metformin", 500)], release="sustained_release"),
        med("m-met500ir", "metformin|500|mg|tablet|immediate_release", [ing(1, "metformin", 500)], release="immediate_release"),
        med("m-pan40ec", "pantoprazole|40|mg|tablet|enteric_coated", [ing(1, "pantoprazole", 40)], release="enteric_coated"),
        med("m-pan40gr", "pantoprazole|40|mg|tablet|gastro_resistant", [ing(1, "pantoprazole", 40)], release="gastro_resistant"),
        med("m-pan40inj", "pantoprazole|40|mg|injection", [ing(1, "pantoprazole", 40)], form="injection"),
        med("m-cet10", "cetirizine|10|mg|tablet", [ing(1, "cetirizine", 10)]),
        med("m-cet10cap", "cetirizine|10|mg|capsule", [ing(1, "cetirizine", 10)], form="capsule"),
        med("m-levocet5", "levocetirizine|5|mg|tablet", [ing(1, "levocetirizine", 5)]),
        med("m-azi500", "azithromycin|500|mg|tablet", [ing(1, "azithromycin", 500)]),
        med(
            "m-cream1",
            "clotrimazole|1|%w/w|cream",
            [ing(1, "clotrimazole", 1, "percent", basis="percent_w_w")],
            form="cream",
        ),
        med(
            "m-cream1x",
            "clotrimazole|1|%|cream",
            [ing(1, "clotrimazole", 1, "percent", basis="percent")],
            form="cream",
        ),
        med("m-omep20", "omeprazole|20|mg|capsule", [ing(1, "omeprazole", 20)], form="capsule"),
        med("m-esomep40", "esomeprazole|40|mg|tablet", [ing(1, "esomeprazole", 40)]),
    ]

    leemol = product("p-leemol", "m-pcm650", brand="Leemol", name="Leemol -650 tablet")
    glyco = product("p-gly", "m-met500", brand="Glycomet 500", name="Glycomet 500 Tablet")
    ja_pcm = product("p-ja-pcm650", "m-pcm650", name="Paracetamol Tablets IP 650 mg", drug_code="511", pack_q=15, pack_unit="tablet", pack_desc="15's", source="jan_aushadhi")
    ja_cet = product("p-ja-cet", "m-cet10", name="Cetrizine Hydrochloride Tablets IP 10mg", drug_code="240", pack_q=10, pack_unit="tablet", pack_desc="10's", source="jan_aushadhi")
    ja_met = product("p-ja-met", "m-met500", name="Metformin Hydrochloride Tablets IP 500mg", drug_code="145", pack_q=10, pack_unit="tablet", pack_desc="10's", source="jan_aushadhi")
    ja_azi = product("p-ja-azi", "m-azi500", name="Azithromycin Tablets IP 500 mg", drug_code="72", pack_q=3, pack_unit="tablet", pack_desc="3's", source="jan_aushadhi")
    ja_amxclav = product("p-ja-ac", "m-amxclav", name="Amoxicillin 500mg and Clavulanic Acid 125mg Tablets", drug_code="90", pack_q=10, pack_unit="tablet", pack_desc="10's", source="jan_aushadhi")
    ja_pan = product("p-ja-pan", "m-pan40gr", name="Pantoprazole gastro-resistant Tablets IP 40 mg", drug_code="300", pack_q=10, pack_unit="tablet", pack_desc="10's", source="jan_aushadhi")

    prices = [
        price("pr1", "m-pcm650", "jan_aushadhi", "15.47", "1.031333", prod=ja_pcm),
        price("pr2", "m-pcm650", "nppa_ceiling", "2.01", "2.01", date="2024-03-26", order="1547(E)", page=29),
        price("pr3", "m-pcm650", "nppa_retail", "1.62", "1.62", prod=leemol, date="2015-07-13", order="1897(E)", page=30),
        price("pr4", "m-cet10", "jan_aushadhi", "5.68", "0.568", prod=ja_cet),
        price("pr5", "m-cet10", "nppa_ceiling", "1.88", "1.88", date="2024-03-26", order="1547(E)"),
        price("pr6", "m-met500", "jan_aushadhi", "6.81", "0.681", prod=ja_met),
        price("pr7", "m-met500", "nppa_ceiling", "2.02", "2.02", date="2024-03-26", order="1547(E)"),
        price("pr8", "m-met500", "nppa_retail", "3.5", "3.5", prod=glyco, date="2016-01-10", order="100(E)"),
        price("pr9", "m-azi500", "jan_aushadhi", "39.38", "13.126667", prod=ja_azi),
        price("pr10", "m-azi500", "nppa_ceiling", "23.57", "23.57", date="2024-03-26", order="1547(E)"),
        price("pr11", "m-amxclav", "jan_aushadhi", "57.85", "5.785", prod=ja_amxclav),
        price("pr12", "m-amxclav", "nppa_ceiling", "18.3", "18.3", date="2024-03-26", order="1547(E)"),
        price("pr13", "m-pan40gr", "jan_aushadhi", "40", "4", prod=ja_pan),
        price("pr14", "m-pcm500", "nppa_ceiling", "0.9", "0.9", date="2024-03-26", order="1547(E)"),
        price("pr15", "m-amx500cap", "nppa_ceiling", "7.36", "7.36", unit="capsule", date="2024-03-26", order="1547(E)"),
        # a Jan Aushadhi price that is dearer than the ceiling: must be reported as "no saving"
        price("pr16", "m-pcm500", "jan_aushadhi", "60", "6.56", prod=product("p-ja-500", "m-pcm500", name="Paracetamol Tablets IP 500 mg", drug_code="510", pack_q=10, pack_unit="tablet", pack_desc="10's", source="jan_aushadhi")),
    ]
    return FakeRepository(meds, prices, products=[leemol, glyco])
