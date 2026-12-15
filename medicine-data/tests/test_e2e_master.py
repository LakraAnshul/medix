"""End-to-end checks on the promoted processed/ dataset (spec §35, §36). Gate 10 fails if any is skipped."""
import json
from collections import Counter

import pytest

from pipeline import config
from pipeline.io_utils import ProcessedIncomplete, read_csv, verify_processed

pytestmark = pytest.mark.e2e
P = config.PROCESSED


@pytest.fixture(scope="module")
def data():
    if not (P / "manifest.json").exists() and not any(P.glob("*.csv")):
        pytest.skip("processed/ has never been built (run npm run medicine:build)")
    try:
        verify_processed(P)
    except ProcessedIncomplete as e:
        pytest.fail(str(e))
    d = {n: read_csv(P / f"{n}.csv") for n in ("data_sources", "medicines", "medicine_ingredients",
                                                "medicine_products", "medicine_prices", "source_records",
                                                "source_record_links", "medicine_master_view")}
    d["ds"] = {r["id"]: r for r in d["data_sources"]}
    d["med_by_key"] = {m["canonical_key"]: m for m in d["medicines"]}
    return d


def _src(d, row):
    return d["ds"][row["source_id"]]["source_code"]


def _prices(d, key):
    m = d["med_by_key"].get(key)
    return [] if not m else [p for p in d["medicine_prices"] if p["medicine_id"] == m["id"]]


def _products(d, key):
    m = d["med_by_key"].get(key)
    return [] if not m else [p for p in d["medicine_products"] if p["medicine_id"] == m["id"]]


def test_measured_source_counts(data):
    recs = Counter(_src(data, r) for r in data["source_records"])
    assert recs == {"jan_aushadhi": 2439, "nppa_ceiling": 908, "nppa_retail": 3111, "pharma_sahi_daam": 1042}
    pages = {r["source_code"]: r["page_count"] for r in data["data_sources"]}
    assert pages == {"jan_aushadhi": "", "nppa_ceiling": "37", "nppa_retail": "595", "pharma_sahi_daam": "62"}


def test_paracetamol_650_end_to_end(data):
    key = "paracetamol|650|mg|tablet"
    m = data["med_by_key"][key]
    ing = [i for i in data["medicine_ingredients"] if i["medicine_id"] == m["id"] and i["is_active"] == "true"]
    assert [(i["base_ingredient_name"], i["strength_value"], i["strength_unit"]) for i in ing] == [("paracetamol", "650", "mg")]
    assert m["dosage_form"] == "tablet"
    ceil = [p for p in _prices(data, key) if _src(data, p) == "nppa_ceiling"]
    assert len(ceil) == 1
    c = ceil[0]
    assert (c["price"], c["price_basis"], c["price_unit"], c["source_order_number"], c["source_date"],
            c["source_page"], c["nlem_version"], c["tax_status"]) == \
        ("2.01", "per_unit", "tablet", "1547(E)", "2024-03-26", "29", "2022", "excluding_taxes")
    retail = [p for p in _prices(data, key) if _src(data, p) == "nppa_retail"]
    assert {p["source_page"] for p in retail} >= {"25", "30"}
    assert all(p["price_type"] == "nppa_retail_price" and p["tax_status"] == "excluding_local_taxes_gst" for p in retail)
    # Jan Aushadhi: the single-ingredient product (drug code 511) sits under the key, with its MRP price row
    ja = [p for p in _products(data, key) if _src(data, p) == "jan_aushadhi"]
    ja511 = [p for p in ja if p["drug_code"] == "511"]
    assert len(ja511) == 1
    assert (ja511[0]["raw_product_name"], ja511[0]["raw_mrp"], ja511[0]["raw_pack_description"]) == \
        ("Paracetamol Tablets IP 650 mg", "15.47", "15's")
    ja_price = [p for p in data["medicine_prices"] if p["product_id"] == ja511[0]["id"]]
    assert [(p["price"], p["price_type"]) for p in ja_price] == [("15.47", "jan_aushadhi_mrp")]
    # the JA Paracetamol + Caffeine product must not sit under the single-ingredient key
    assert not any("caffeine" in p["raw_product_name"].lower() for p in ja)
    combo = data["med_by_key"].get("caffeine|50|mg + paracetamol|650|mg|tablet")
    assert combo is not None and combo["id"] != m["id"]
    # Pharma Sahi Daam: page 45 row 12 (S.No 759) is a P1 exact overlap of ceiling SL 710, validation only
    psd = [r for r in data["source_records"] if _src(data, r) == "pharma_sahi_daam"
           and json.loads(r["parsed_record"]).get("canonical_key") == key]
    assert [(r["source_page"], r["source_row"], r["source_serial"]) for r in psd] == [("45", "12", "759")]
    assert json.loads(psd[0]["parsed_record"])["bucket"] == "validation_only"
    assert not any(p["source_record_id"] == psd[0]["id"] for p in data["medicine_prices"])
    links = [lk for lk in data["source_record_links"] if lk["source_record_id"] == psd[0]["id"]]
    assert [(lk["link_type"], json.loads(lk["details"])["pass"]) for lk in links] == [("exact_overlap", "P1")]
    assert links[0]["linked_source_record_id"] == c["source_record_id"]
    ceil_rec = next(r for r in data["source_records"] if r["id"] == c["source_record_id"])
    assert ceil_rec["source_serial"] == "710"


def test_paracetamol_drops_citation(data):
    rows = [p for p in data["medicine_prices"] if _src(data, p) == "nppa_retail" and p["source_page"] == "2"
            and p["source_serial"] == "13"]
    assert len(rows) == 1
    r = rows[0]
    assert r["source_row"] == "5" and r["source_order_number"] == "3389(E)" and r["source_date"] == "2013-11-05"


@pytest.mark.parametrize("key", ["paracetamol|500|mg|tablet", "azithromycin|500|mg|tablet", "cetirizine|10|mg|tablet",
                                 "metformin|500|mg|tablet", "amoxicillin|500|mg|capsule",
                                 "pantoprazole|40|mg|tablet|gastro_resistant"])
def test_spec_35_medicines_present(data, key):
    assert key in data["med_by_key"], key


def test_metformin_vs_sr_distinct(data):
    a = data["med_by_key"]["metformin|500|mg|tablet"]
    srs = [k for k in data["med_by_key"] if k.startswith("metformin|500|mg|tablet|") and "release" in k]
    assert srs and all(data["med_by_key"][k]["id"] != a["id"] for k in srs)


def test_amoxicillin_vs_clavulanic(data):
    combos = [k for k in data["med_by_key"] if k.startswith("amoxicillin|500|mg + clavulanic acid|125|mg|")]
    assert combos
    m = data["med_by_key"][combos[0]]
    assert m["is_combination"] == "true" and m["ingredient_count"] == "2"
    assert data["med_by_key"]["amoxicillin|500|mg|capsule"]["id"] != m["id"]


def test_combination_structure(data):
    by_m = Counter(i["medicine_id"] for i in data["medicine_ingredients"] if i["is_active"] == "true")
    for m in data["medicines"]:
        if m["product_category"] == "medicine":
            assert by_m.get(m["id"], 0) == int(m["ingredient_count"])


@pytest.mark.parametrize("form", ["syrup", "injection", "cream", "drops", "eye_drops", "suspension"])
def test_forms_present_with_prices(data, form):
    meds = {m["id"] for m in data["medicines"] if m["dosage_form"] == form}
    assert meds and any(p["medicine_id"] in meds for p in data["medicine_prices"])


def test_non_medicines(data):
    rows = [p for p in data["medicine_products"] if "stopcock" in p["raw_product_name"].lower()
            or "abdominal belt" in p["raw_product_name"].lower()]
    assert len(rows) >= 2 and all(p["product_category"] != "medicine" for p in rows)


def test_price_types_never_mixed(data):
    for p in data["medicine_prices"]:
        src = _src(data, p)
        assert p["price_type"] == {"jan_aushadhi": "jan_aushadhi_mrp", "nppa_ceiling": "nppa_ceiling_price",
                                   "nppa_retail": "nppa_retail_price", "pharma_sahi_daam": "nppa_ceiling_price"}[src]


def test_retail_history_preserved(data):
    hs = Counter(p["history_status"] for p in data["medicine_prices"] if p["price_type"] == "nppa_retail_price")
    assert hs["historical"] > 0 and hs["latest"] > 0


def test_zero_mrp_products_without_price(data):
    zero_src = [r for r in data["source_records"] if _src(data, r) == "jan_aushadhi"
                and json.loads(r["raw_record"])["MRP"] in ("0", "0.00")]
    assert len(zero_src) == 344
    zero = [p for p in data["medicine_products"] if _src(data, p) == "jan_aushadhi" and p["raw_mrp"] in ("0", "0.00")]
    priced = {p["source_record_id"] for p in data["medicine_prices"]}
    assert zero and not any(r["id"] in priced for r in zero_src)
    # every zero-MRP record is either a priceless product or kept for review; none is dropped
    loaded = {p["source_record_id"] for p in zero}
    review = {r["id"] for r in zero_src if r["normalization_status"] == "needs_review"}
    assert loaded | review == {r["id"] for r in zero_src}


def test_psd_role_matches_loaded_rows(data):
    psd = next(d for d in data["data_sources"] if d["source_code"] == "pharma_sahi_daam")
    role = json.loads(psd["source_role"])
    rows = [p for p in data["medicine_prices"] if p["source_id"] == psd["id"]]
    if rows:
        assert set(role) & {"historical", "primary"}
    else:
        assert role


def test_adrenaline_history_outcome_reported(data):
    rows = [p for p in data["medicine_prices"] if p["price_type"] == "nppa_ceiling_price"
            and p["raw_formulation"] and "adrenaline" in p["raw_formulation"].lower()]
    assert rows
    # whatever the data produced, each row has a status and an explicit group key or is ungroupable (single)
    for r in rows:
        assert r["history_status"] in ("latest", "historical", "single", "conflicting", "probable_duplicate")
        if not r["history_group_key"]:
            assert r["history_status"] == "single"
    # Data-produced outcome for plain Adrenaline 1 mg injection: the 2024 ceiling row (1547(E), per unit ml) and the
    # 2020 PSD row (1213(E), per pack) are NOT grouped as historical versions. Reason: the price basis/unit differs,
    # so the history_group_key differs after the shared formulation prefix; both rows stay 'single'.
    plain_rows = [r for r in rows if r["raw_formulation"].strip().upper() == "ADRENALINE"]
    plain = {_src(data, r): r for r in plain_rows}
    assert len(plain_rows) == 2 and set(plain) == {"nppa_ceiling", "pharma_sahi_daam"}
    ce, ps = plain["nppa_ceiling"], plain["pharma_sahi_daam"]
    assert (ce["source_order_number"], ce["price_basis"], ps["source_order_number"], ps["price_basis"]) == \
        ("1547(E)", "per_unit", "1213(E)", "per_pack")
    prefix = "adrenaline|1|mg|injection|"
    assert ce["history_group_key"].startswith(prefix) and ps["history_group_key"].startswith(prefix)
    assert ce["history_group_key"] != ps["history_group_key"]
    assert ce["history_status"] == ps["history_status"] == "single"


def test_master_view_rows(data):
    assert len(data["medicine_master_view"]) == len(data["medicine_prices"]) + sum(
        1 for p in data["medicine_products"] if p["id"] not in {x["product_id"] for x in data["medicine_prices"]})
