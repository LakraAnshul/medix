"""PSD vs ceiling overlap: passes, one-to-one matching, rules R1-R4 and role mapping (plan §11)."""
from pipeline.stages import overlap as ov


def rec(rid, serial, form="ABACAVIR", ds="TABLET 300 MG", price="48.59", so="1547(E)", date="2024-03-26",
        unit="tablet", truncated=False, raw_unit="1 Tablet", reasons=None, conf="0.95"):
    return {"source_record_id": rid, "source_serial": str(serial), "formulation": form, "dosage_strength": ds,
            "dosage_form": "tablet", "source_order_number": so, "source_date": date, "price": price,
            "price_basis": "per_unit" if unit else "unspecified", "price_unit": unit,
            "price_unit_quantity": "1" if unit else None, "pack_content_quantity": None, "pack_content_unit": None,
            "price_unit_truncated": truncated, "raw_price_unit_text": raw_unit, "reasons": reasons or [],
            "ocr_confidence": conf,
            "parsed_components": [{"is_active": True,
                                   "strength_value": ds.split()[-2] if ds[-2:] == "MG" and ds.split()[-2].isdigit() else None,
                                   "strength_unit": "mg", "strength_basis": "per_unit_dose",
                                   "raw_strength_unassigned": None}]}


def _passes(c, p):
    return {(x["ceiling"]["source_record_id"], x["psd"]["source_record_id"]): x["pass"] for x in ov.match_passes(c, p)}


def test_p1_exact():
    assert _passes([rec("c1", 1)], [rec("p1", 1)]) == {("c1", "p1"): "P1"}


def test_p2_truncated_unit_prefix():
    c = rec("c1", 1, unit=None, truncated=True, raw_unit="1 M")
    p = rec("p1", 1, unit="ml", raw_unit="1 ML")
    assert _passes([c], [p]) == {("c1", "p1"): "P2"}


def test_p3_alias():
    assert _passes([rec("c1", 1, form="ACICLOVIR")], [rec("p1", 1, form="ACYCLOVIR")]) == {("c1", "p1"): "P3"}


def test_p4_ocr_formulation_with_ambiguity_guard():
    assert _passes([rec("c1", 1, form="AMOXICILLIN")], [rec("p1", 1, form="AMOXICILLLN")]) == {("c1", "p1"): "P4"}
    c = [rec("c1", 1, form="AMOXICILLIN"), rec("c2", 2, form="AMOXICILLIM")]
    assert ("c1", "p1") not in _passes(c, [rec("p1", 1, form="AMOXICILLLN")])


def test_p5_strength_ocr():
    got = _passes([rec("c1", 1, ds="TABLET 300 MG")], [rec("p1", 1, ds="TABLET 30O MG")])
    assert got == {("c1", "p1"): "P5"}


def test_p6_price_and_p7_so_conflicts():
    assert _passes([rec("c1", 1)], [rec("p1", 1, price="49.00")]) == {("c1", "p1"): "P6"}
    assert _passes([rec("c1", 1)], [rec("p1", 1, so="1548(E)")]) == {("c1", "p1"): "P7"}


def test_one_to_one_and_deterministic():
    got = _passes([rec("c1", 1)], [rec("p1", 1), rec("p2", 2)])
    assert got == {("c1", "p1"): "P1"}
    assert _passes([rec("c1", 1)], [rec("p2", 2), rec("p1", 1)]) == got


def test_alias_formulation_per_component_not_substring():
    assert ov.alias_formulation("ACICLOVIR+X") == "ACYCLOVIR+X"
    assert ov.alias_formulation("VALACICLOVIRHCL") == "VALACICLOVIRHCL"


def _stats(**kw):
    base = {"mean_confidence": 0.95, "blocking_share": 0.01, "ocr_field_accuracy": 0.98,
            "ocr_field_accuracy_pairs": 500, "serial_gaps": 0, "ceiling_coverage": 0.97,
            "loaded_historical_candidates": 10, "current_psd_only": 0, "total_ceiling": 908}
    base.update(kw)
    return base


def test_rules_r4_true_false():
    assert ov.evaluate_rules(_stats(current_psd_only=int(908 * 0.08)))["R4"] == "fired"
    assert ov.evaluate_rules(_stats(current_psd_only=int(908 * 0.02)))["R4"] == "not_fired"
    assert ov.evaluate_rules(_stats(ceiling_coverage=0.90, current_psd_only=int(908 * 0.08)))["R4"] == "not_fired"


def test_r1_fails_closed():
    r = ov.evaluate_rules(_stats(ocr_field_accuracy_pairs=50))
    assert r == {"R1": "fired", "R2": "not_evaluated", "R3": "not_evaluated", "R4": "not_evaluated"}
    assert ov.evaluate_rules(_stats(serial_gaps=1))["R1"] == "fired"
    assert ov.psd_role(r) == (["provenance_only"], "DO NOT LOAD INTO MASTER MEDICINE TABLE")


def test_role_mapping():
    none = {"R1": "not_fired", "R2": "not_fired", "R3": "not_fired", "R4": "not_fired"}
    assert ov.psd_role(none)[0] == ["provenance_only"]
    sv = dict(none, R2="fired", R3="fired")
    assert ov.psd_role(sv) == (["secondary_validation", "historical"], "SECONDARY VALIDATION SOURCE + HISTORICAL SOURCE")
    pr = dict(sv, R4="fired")
    assert "primary" in ov.psd_role(pr)[0]
    assert ov.final_disposition("loaded_supplementary", pr) == ("loaded_supplementary", "psd_only_current_so")


def test_dispositions_demoted_when_rules_do_not_fire():
    rules = {"R1": "not_fired", "R2": "fired", "R3": "fired", "R4": "not_fired"}
    assert ov.final_disposition("loaded_supplementary", rules) == ("review_only", "psd_only_current_so")
    assert ov.final_disposition("loaded_historical", rules) == ("loaded_historical", None)
    r1 = {"R1": "fired", "R2": "not_evaluated", "R3": "not_evaluated", "R4": "not_evaluated"}
    assert ov.final_disposition("loaded_historical", r1) == ("review_only", "psd_only_not_loaded")
    assert ov.final_disposition("validation_only", r1) == ("validation_only", None)


def test_ocr_field_accuracy_excludes_many_to_many_blocks():
    c = [rec("c1", 1), rec("c2", 2), rec("c3", 3, form="DAPSONE")]
    p = [rec("p1", 1), rec("p2", 2), rec("p3", 3, form="DAPSONE")]
    acc = ov.ocr_field_accuracy(c, p)
    assert acc["ocr_field_accuracy_pairs"] == 1 and acc["ocr_field_accuracy"] == 1.0
