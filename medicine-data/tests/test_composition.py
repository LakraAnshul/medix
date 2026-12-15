"""Composition parsing, categories and canonical keys (spec §9, §10, §13, §28, §33, §35)."""
from decimal import Decimal

from pipeline.normalize.canonical import build_canonical_key, build_strict_key
from pipeline.normalize.category import classify_product_category
from pipeline.normalize.dosage_form import normalize_dosage_form
from pipeline.normalize.ingredients import parse_ceiling_composition, parse_free_composition
from pipeline.normalize.names import name_key
from pipeline.normalize.release import combine_release


def _key(text, form=None):
    p = parse_free_composition(text)
    df = form or normalize_dosage_form(text)["dosage_form"]
    rel = combine_release([c["release_type"] for c in p["components"]])
    return build_canonical_key(p["components"], df, rel, "medicine", name_key(text)), p


def test_amoxicillin_clavulanic_structural():
    k, p = _key("Amoxycillin 500mg and Potassium Clavulanate 125mg Tablets IP")
    comps = [(c["base_ingredient_name"], c["strength_value"], c["strength_unit"]) for c in p["components"]]
    assert comps == [("amoxicillin", Decimal("500"), "mg"), ("clavulanic acid", Decimal("125"), "mg")]
    assert k == "amoxicillin|500|mg + clavulanic acid|125|mg|tablet"
    single, _ = _key("Amoxicillin Capsules IP 500 mg")
    assert single == "amoxicillin|500|mg|capsule"
    assert single != k


def test_paracetamol_vs_paracetamol_caffeine():
    k1, _ = _key("Paracetamol Tablets IP 650 mg")
    k2, p2 = _key("Paracetamol 650mg and Caffeine 50mg Tablets IP")
    assert k1 == "paracetamol|650|mg|tablet"
    assert k2 == "caffeine|50|mg + paracetamol|650|mg|tablet"
    assert len(p2["components"]) == 2


def test_metformin_vs_metformin_sr():
    k1, _ = _key("Metformin Hydrochloride Tablets IP 500 mg")
    k2, _ = _key("Metformin Hydrochloride Sustained Release Tablets IP 500 mg")
    assert k1 == "metformin|500|mg|tablet"
    assert k2 == "metformin|500|mg|tablet|sustained_release"
    assert k1 != k2


def test_azithromycin_cetirizine_pantoprazole():
    assert _key("Azithromycin Tablets IP 500 mg")[0] == "azithromycin|500|mg|tablet"
    assert _key("Cetirizine Tablets IP 10mg")[0] == "cetirizine|10|mg|tablet"
    k, _ = _key("Pantoprazole Gastro-resistant Tablets IP 40 mg")
    assert k == "pantoprazole|40|mg|tablet|gastro_resistant"


def test_syrup_concentration_key():
    k, p = _key("Paracetamol Syrup IP 125mg/5ml")
    assert k == "paracetamol|25|mg/ml|syrup"
    assert p["components"][0]["denominator_value"] == Decimal("5")


def test_injection_cream_drops():
    assert _key("Ondansetron Injection IP 2mg/ml")[0] == "ondansetron|2|mg/ml|injection"
    assert _key("Clotrimazole Cream IP 1% w/w")[0] == "clotrimazole|1|%w/w|cream"
    k, _ = _key("Ciprofloxacin Eye Drops 0.3% w/v")
    assert k == "ciprofloxacin|0.3|%w/v|eye_drops"


def test_retail_lead_in_and_denominator():
    p = parse_free_composition("Each 5 ml contains: Paracetamol IP 250 mg,Mefenamic Acid IP 100 mg")
    c = {x["base_ingredient_name"]: x for x in p["components"]}
    assert c["paracetamol"]["denominator_value"] == Decimal("5") and c["paracetamol"]["concentration_value"] == Decimal("50")
    assert c["mefenamic acid"]["concentration_value"] == Decimal("20")


def test_retail_equivalence_kept():
    p = parse_free_composition("Each film coated tablet contains: Amoxycillin Trihydrate eq. to Amoxycillin 875mg")
    a = [c for c in p["components"] if c["is_active"]]
    assert len(a) == 1 and a[0]["base_ingredient_name"] == "amoxicillin" and a[0]["strength_value"] == Decimal("875")
    assert "Amoxycillin Trihydrate" in a[0]["equivalent_of"]
    q = parse_free_composition("Metoprolol succinate - 47.50 mg eq. to Metoprolol Tartrate - 50 mg (as extended release form)")
    act = [c for c in q["components"] if c["is_active"]]
    assert len(act) == 1
    assert act[0]["normalized_ingredient_name"] == "metoprolol tartrate" and act[0]["base_ingredient_name"] == "metoprolol"
    assert act[0]["strength_value"] == Decimal("50") and "succinate" in act[0]["equivalent_of"].lower()
    assert act[0]["release_type"] == "extended_release"


def test_excipient_inactive():
    p = parse_free_composition("Beclomethasone Dipropionate IP 0.025% w/w Praservative: Chlorocresol IP 0.1% w/w")
    act = [c["base_ingredient_name"] for c in p["components"] if c["is_active"]]
    inact = [c["base_ingredient_name"] for c in p["components"] if not c["is_active"]]
    assert act == ["beclomethasone"] and inact == ["chlorocresol"]


def test_ceiling_letter_mapping_and_unit_inheritance():
    p = parse_ceiling_composition("Abacavir (A)+Lamivudine (B)", "Tablet 60 (A) + 30 mg (B)")
    comps = [(c["base_ingredient_name"], c["strength_value"], c["strength_unit"]) for c in p["components"]]
    assert comps == [("abacavir", Decimal("60"), "mg"), ("lamivudine", Decimal("30"), "mg")]
    assert "unit_inherited" in p["flags"]


def test_ceiling_combination_pack_flagged():
    p = parse_ceiling_composition("Artesunate (A) + Sulphadoxine -Pyrimethamine (B)",
                                  "Tablet 25 mg(A) + 1 Tablet (250 mg+ 12.5 mg) (B)")
    assert "combination_pack" in p["flags"]
    assert [c["base_ingredient_name"] for c in p["components"]] == ["artesunate", "sulphadoxine", "pyrimethamine"]


def test_ja_slash_list():
    p = parse_free_composition("Gliclazide + Pioglitazone + Metformin Tablet (30/15/500 Mg)")
    assert [(c["base_ingredient_name"], c["strength_value"]) for c in p["components"]] == [
        ("gliclazide", Decimal("30")), ("pioglitazone", Decimal("15")), ("metformin", Decimal("500"))]


def test_combination_key_ordering_stable():
    a = parse_free_composition("Paracetamol 325mg and Ibuprofen 400mg Tablets")["components"]
    b = parse_free_composition("Ibuprofen 400mg and Paracetamol 325mg Tablets")["components"]
    assert build_canonical_key(a, "tablet", "not_specified", "medicine", "x") == \
        build_canonical_key(b, "tablet", "not_specified", "medicine", "y")
    assert build_strict_key(a, "tablet", "not_specified", "medicine", "x").count(" + ") == 1


def test_non_medicines_not_medicine():
    for name, group in [("3-way stopcock with 10 cm extension line", "Surgical & Medical Consumables"),
                        ("Abdominal Belt Velcro, Cream color (Large)", "Surgical & Medical Consumables"),
                        ("3-way stopcock with 10 cm extension line", None),
                        ("Abdominal Belt Velcro, Cream color (Large)", "Derma Care")]:
        p = parse_free_composition(name)
        df = normalize_dosage_form(name)["dosage_form"]
        cat = classify_product_category(name_key(name), group, p["components"], df)
        assert cat["product_category"] != "medicine", (name, group, cat)
        assert cat["product_category"] == "medical_device"


def test_medicine_category():
    p = parse_free_composition("Paracetamol Tablets IP 650 mg")
    cat = classify_product_category(name_key("Paracetamol Tablets IP 650 mg"), "Analgesic", p["components"], "tablet")
    assert cat["product_category"] == "medicine"
