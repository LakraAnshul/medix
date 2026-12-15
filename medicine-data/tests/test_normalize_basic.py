"""Unit tests for the spec §24 normalization functions (verbatim strings sampled from the sources)."""
from decimal import Decimal

from pipeline.normalize.company import normalize_company_name
from pipeline.normalize.dates import parse_so_date
from pipeline.normalize.dosage_form import normalize_dosage_form
from pipeline.normalize.ingredients import normalize_ingredient
from pipeline.normalize.names import extract_brand_name, normalize_name
from pipeline.normalize.pack import normalize_pack_size
from pipeline.normalize.price import complete_truncated_unit, ceiling_unit_text, parse_price, parse_price_unit
from pipeline.normalize.release import normalize_release_type
from pipeline.normalize.so import pair_orders, parse_so_number
from pipeline.normalize.strength import normalize_strength, strength_key_part
from pipeline.normalize.text import rejoin_wrapped_lines
from pipeline.normalize.units import normalize_unit


# ---------- normalize_name ----------
def test_normalize_name_variants_same_key():
    keys = {normalize_name(s)["normalized_name"] for s in ["PARACETAMOL", "Paracetamol", "paracetamol", " Paracetamol "]}
    assert keys == {"paracetamol"}


def test_normalize_name_strips_pharmacopoeia_and_keeps_numbers():
    n = normalize_name("Azithromycin Tablets IP 500 mg")
    assert n["normalized_name"] == "azithromycin tablets 500 mg"
    assert n["pharmacopoeia"] == ["IP"]
    assert normalize_name("Cream 2.50%")["normalized_name"] == "cream 2.50%"


def test_normalize_name_does_not_merge_similar_names():
    assert normalize_name("Metformin")["normalized_name"] != normalize_name("Metfomon")["normalized_name"]


def test_rejoin_ocr_split_name():
    assert rejoin_wrapped_lines(["Paracetamo", "l"]) == "Paracetamol"


# ---------- normalize_ingredient ----------
def test_normalize_ingredient_alias_and_salt():
    a = normalize_ingredient("Amoxycillin")
    assert a["normalized_ingredient_name"] == "amoxicillin" and a["alias_applied"] == ["amoxycillin"]
    c = normalize_ingredient("Potassium Clavulanate")
    assert c["normalized_ingredient_name"] == "clavulanic acid" and c["salt_form"] == "potassium"
    m = normalize_ingredient("Metformin Hydrochloride IP")
    assert m["normalized_ingredient_name"] == "metformin hydrochloride"
    assert m["base_ingredient_name"] == "metformin" and m["salt_form"] == "hydrochloride"
    h = normalize_ingredient("Metformin HCL")
    assert h["normalized_ingredient_name"] == "metformin hydrochloride"


def test_normalize_ingredient_protected_names_keep_salt():
    assert normalize_ingredient("Sodium Chloride")["base_ingredient_name"] == "sodium chloride"
    assert normalize_ingredient("Ferrous Sulphate")["base_ingredient_name"] == "ferrous sulphate"
    assert normalize_ingredient("Magnesium sulphate")["base_ingredient_name"] == "magnesium sulphate"


def test_normalize_ingredient_lexicon_guard():
    r = normalize_ingredient("Rabeprazole Sodium", lexicon=frozenset({"pantoprazole"}))
    assert r["base_ingredient_name"] == "rabeprazole sodium"
    r = normalize_ingredient("Rabeprazole Sodium", lexicon=frozenset({"rabeprazole"}))
    assert r["base_ingredient_name"] == "rabeprazole"


# ---------- normalize_strength ----------
def test_strength_mass_canonical_mg_and_raw_kept():
    a = normalize_strength("1000 mg")
    b = normalize_strength("1 g")
    assert a["strength_value"] == Decimal("1000") and a["strength_unit"] == "mg" and a["raw_strength"] == "1000 mg"
    assert strength_key_part(a) == strength_key_part(b) == "1000|mg"
    assert normalize_strength("500 mcg")["strength_value"] == Decimal("0.500")


def test_strength_concentration_context_kept():
    s = normalize_strength("ORAL LIQUID 250 MG/ 5 ML")
    assert s["strength_value"] == Decimal("250") and s["denominator_value"] == Decimal("5")
    assert s["denominator_unit"] == "ml" and s["concentration_value"] == Decimal("50")
    assert s["strength_basis"] == "per_volume"
    t = normalize_strength("5 mg/5 ml")
    assert t["strength_value"] == Decimal("5") and t["denominator_value"] == Decimal("5")
    assert strength_key_part(t) == "1|mg/ml"
    assert strength_key_part(t, stated=True) == "5|mg/5ml"


def test_strength_range_ratio_percent_iu():
    r = normalize_strength("Diphenhydramine 13-15mg")
    assert r["strength_value"] == Decimal("13") and r["strength_value_max"] == Decimal("15")
    q = normalize_strength("1:200000")
    assert q["strength_unit"] == "ratio" and q["strength_value"] is None and "strength_ratio" in q["warnings"]
    p = normalize_strength("Chlorocresol 0.1% w/w")
    assert p["strength_unit"] == "percent" and p["strength_basis"] == "percent_w_w"
    i = normalize_strength("INJECTION 2000 IU/ML")
    assert i["strength_unit"] == "iu" and i["denominator_unit"] == "ml"


def test_strength_value_without_unit_flagged():
    s = normalize_strength("Powder For Injection 1000000")
    assert s["strength_value"] is None and "strength_unparsed" in s["warnings"]


# ---------- normalize_unit ----------
def test_normalize_unit_aliases():
    assert normalize_unit("mcg")["unit"] == "mg" and normalize_unit("µg")["factor"] == Decimal("0.001")
    assert normalize_unit("I.U.")["unit"] == "iu"
    assert normalize_unit("units")["unit"] == "unit"
    assert normalize_unit("ML")["unit"] == "ml"
    assert normalize_unit("bogus") is None


# ---------- normalize_dosage_form ----------
def test_dosage_forms_basic():
    assert normalize_dosage_form("TABLET 650 MG")["dosage_form"] == "tablet"
    assert normalize_dosage_form("Paracetamol Syrup 125mg/5ml")["dosage_form"] == "syrup"
    assert normalize_dosage_form("Powder For Injection 50 mg")["dosage_form"] == "powder_for_injection"
    assert normalize_dosage_form("Ciprofloxacin Eye Drops")["dosage_form"] == "eye_drops"
    assert normalize_dosage_form("Clotrimazole Cream 1%")["dosage_form"] == "cream"
    assert normalize_dosage_form("Ondansetron Injection 2mg/ml")["dosage_form"] == "injection"
    assert normalize_dosage_form("Paracetamol Drops")["dosage_form"] == "drops"
    d = normalize_dosage_form("Each film coated tablet contains")
    assert d["dosage_form"] == "tablet" and "film coated" in d["dosage_form_detail"]
    assert normalize_dosage_form("xyz")["dosage_form"] == "other"


def test_psd_compact_fallback():
    a = normalize_dosage_form("POWDERFORINJECTION1000000", source="pharma_sahi_daam")
    assert a["dosage_form"] == "powder_for_injection" and "dosage_form_from_compact" in a["flags"]
    b = normalize_dosage_form("ORALLIQUID250MG/5ML", source="pharma_sahi_daam")
    assert b["dosage_form"] == "oral_liquid" and "dosage_form_from_compact" in b["flags"]
    s = normalize_strength(b["strength_text"])
    assert s["strength_value"] == Decimal("250") and s["denominator_value"] == Decimal("5")
    assert s["concentration_value"] == Decimal("50")
    c = normalize_dosage_form("MODIFIEDRELEASETABLET500MG", source="pharma_sahi_daam")
    assert c["dosage_form"] == "tablet" and c["release_type"] == "modified_release"
    from pipeline.normalize.ocr_checks import ocr_clean
    d = normalize_dosage_form(ocr_clean("TABLET300MG"), source="pharma_sahi_daam")
    assert d["dosage_form"] == "tablet" and "dosage_form_from_compact" not in d["flags"]
    e = normalize_dosage_form("ACETAZOLAMIDESYSTEMIC", source="pharma_sahi_daam")
    assert e["dosage_form"] == "other" and "spacing_unresolved" in e["flags"]


def test_compact_fallback_never_for_other_sources():
    r = normalize_dosage_form("POWDERFORINJECTION1000000", source="nppa_ceiling")
    assert r["dosage_form"] == "other" and "dosage_form_from_compact" not in r["flags"]


# ---------- release ----------
def test_release_types_distinct():
    assert normalize_release_type("Metformin SR 500") == "sustained_release"
    assert normalize_release_type("Metformin ER 500") == "extended_release"
    assert normalize_release_type("SR") != normalize_release_type("ER")
    assert normalize_release_type("Metformin Hydrochloride Sustained Release Tablets") == "sustained_release"
    assert normalize_release_type("Metformin 500 mg tablet") == "not_specified"
    assert normalize_release_type("sustained-relase") == "sustained_release"


# ---------- normalize_pack_size ----------
def test_pack_sizes():
    p = normalize_pack_size("10's", "tablet")
    assert p["pack_quantity"] == Decimal("10") and p["pack_unit"] == "tablet"
    q = normalize_pack_size("30's Bottle", "tablet")
    assert q["pack_quantity"] == Decimal("30") and q["pack_unit"] == "tablet" and q["pack_container"] == "bottle"
    assert normalize_pack_size("500 ml")["pack_unit"] == "ml"
    v = normalize_pack_size("Vial & Wfi", "injection")
    assert v["pack_quantity"] == Decimal("1") and v["pack_unit"] == "vial"
    assert "implicit_quantity_1" in v["flags"] and "with_diluent" in v["flags"]
    d = normalize_pack_size("5 cm X 3 m in Monopack")
    assert d["pack_unit"] == "piece" and "pack_dimensions" in d["flags"]
    assert normalize_pack_size("200 MDI")["pack_unit"] == "dose"
    u = normalize_pack_size("Pair in Mono-Pack")
    assert u["pack_unit"] == "pair"
    x = normalize_pack_size("Assorted")
    assert x["pack_quantity"] is None and "pack_unparsed" in x["flags"]


def test_pack_is_not_strength():
    p = normalize_pack_size("15's", "tablet")
    assert p["pack_unit"] == "tablet" and p["pack_quantity"] == Decimal("15")


# ---------- normalize_company_name ----------
def test_company_names():
    a = normalize_company_name("M/s Windlas Biotech Limited /")
    b = normalize_company_name("Windlas Biotech Pvt. Ltd.")
    assert a["company_name"] == "Windlas Biotech Limited"
    assert a["company_key"] == "windlas biotech limited" and b["company_key"] == "windlas biotech private limited"
    assert a["company_key"] != b["company_key"]
    assert normalize_company_name("Pure & Cure")["company_key"] == normalize_company_name("Pure and Cure")["company_key"]
    g = normalize_company_name("Glenmark P\nharamceutic\nals ltd.")
    assert g["company_name"] == "Glenmark Pharamceuticals ltd." and "company_line_rejoined" in g["flags"]
    assert "company_missing" in normalize_company_name("")["flags"]


# ---------- parse_price ----------
def test_parse_price_ceiling_nul_cell():
    p = parse_price("\x00 \x000\x00.\x002\x008\x00(\x001\x00 \x00T\x00a\x00b", "nppa_ceiling")
    assert p["price"] == Decimal("0.28")
    unit, truncated = ceiling_unit_text("\u00b9\x00 \x000\x00.\x002\x008\x00(\x001\x00 \x00T\x00a")
    assert unit == "1 Ta" and truncated
    assert complete_truncated_unit("1 Ta")["unit"] == "tablet"
    assert complete_truncated_unit("1 G")["unit"] == "g"
    assert complete_truncated_unit("1 M")["completed"] is False


def test_parse_price_retail_and_ja():
    w = parse_price("2.14 WITHD\nRAWAL", "nppa_retail")
    assert w["price"] == Decimal("2.14") and w["price_status"] == "withdrawn"
    e = parse_price("76.19/200\nml pack", "nppa_retail")
    assert e["price"] == Decimal("76.19") and e["embedded_unit_text"]
    assert parse_price("8.007", "nppa_retail")["price"] == Decimal("8.007")
    z = parse_price("0", "jan_aushadhi")
    assert z["price"] is None and "zero_mrp" in z["flags"]
    assert parse_price("abc", "nppa_retail")["price"] is None
    o = parse_price("7.61&", "pharma_sahi_daam")
    assert o["price"] == Decimal("7.61")


def test_parse_price_unit_bases():
    assert parse_price_unit("1 Tablet", "nppa_retail")["price_basis"] == "per_unit"
    t = parse_price_unit("Tablet", "nppa_retail")
    assert t["price_unit"] == "tablet" and "implicit_quantity_1" in t["flags"]
    assert parse_price_unit("10 Tablet(s)", "nppa_retail")["price_unit_quantity"] == Decimal("10")
    assert parse_price_unit("Per Metered Dose", "nppa_ceiling")["price_unit"] == "dose"
    p = parse_price_unit("Each Pack (3 ml)", "nppa_ceiling")
    assert p["price_basis"] == "per_pack" and p["pack_content_quantity"] == Decimal("3")
    u = parse_price_unit("Injection", "nppa_retail")
    assert u["price_basis"] == "unspecified" and u["price_unit"] is None
    assert parse_price_unit("1 ML", "nppa_retail")["price_unit"] == "ml"


# ---------- parse_so_number / parse_so_date ----------
def test_parse_so_number():
    assert parse_so_number("2872(E) and\n1208(E)")["so_numbers"] == ["2872(E)", "1208(E)"]
    assert parse_so_number("5493 (E)")["so_numbers"] == ["5493(E)"]
    r = parse_so_number("999E)")
    assert r["so_numbers"] == ["999(E)"] and "so_paren_repaired" in r["flags"]
    g = parse_so_number("1547(E)\nG\u00ff\u00fd")
    assert g["so_numbers"] == ["1547(E)"] and "so_garbage_stripped" in g["flags"]
    assert "so_unparsed" in parse_so_number("abc")["flags"]


def test_parse_so_date():
    assert parse_so_date("05-Nov-13")["dates"] == ["2013-11-05"]
    assert parse_so_date("26-Mar-2024")["dates"] == ["2024-03-26"]
    assert parse_so_date("2024-12-19", "2025-02-11")["dates"] == ["2024-12-19"]
    assert parse_so_date("20/09/2013\nand\n05/05/2014")["dates"] == ["2013-09-20", "2014-05-05"]
    bad = parse_so_date("23/01/208")
    assert bad["dates"] == [None] and "unparseable_date" in bad["flags"]
    assert parse_so_date("26- Mar- 2024")["dates"] == ["2024-03-26"]
    assert parse_so_date("31/02/2020")["dates"] == [None]
    fut = parse_so_date("01/01/2030", "2025-02-11")
    assert fut["dates"] == [None]


def test_pair_orders_latest_primary():
    p = pair_orders(["2872(E)", "1208(E)"], ["2013-09-20", "2014-05-05"])
    assert p["primary_so"] == "1208(E)" and p["primary_date"] == "2014-05-05" and len(p["order_refs"]) == 2


# ---------- brand ----------
def test_extract_brand_name():
    ing = {"paracetamol", "cefixime", "ofloxacin", "trihydrate"}
    assert extract_brand_name("Cefixime Trihydrate+ Ofloxacin (Cefolac OZ Tablet)", ing) == ("Cefolac OZ", "parenthetical")
    assert extract_brand_name("Leemol \u2013 650 tablet", ing) == ("Leemol", "name_not_generic")
    assert extract_brand_name("Paracetamol 650mg tablet", ing) == (None, None)
    assert extract_brand_name("Paracetamol (500 mg)", ing) == (None, None)
