"""Exact ingredient + strength + dosage-form + release-type matching, and the price comparison."""
from decimal import Decimal

import pytest

from app.domain import Strength
from app.matcher import Spec, SpecIngredient, decide, medicine_query_text
from app.pricing import build_comparison, split_sources

D = Decimal


def spec(*items, form=None, release=None):
    return Spec([SpecIngredient(n, Strength(D(v), u, b) if v is not None else None) for n, v, u, b in items], form, release)


def mg(name, value):
    return (name, value, "mg", None)


@pytest.fixture
def catalogue(repo):
    return list(repo.medicines.values())


def test_exact_ingredient_strength_and_form(catalogue):
    d = decide(spec(mg("paracetamol", 650), form="tablet"), catalogue)
    assert d.kind == "exact" and [m.id for m in d.exact] == ["m-pcm650"]


def test_wrong_strength_is_not_exact(catalogue):
    d = decide(spec(mg("paracetamol", 700), form="tablet"), catalogue)
    assert d.kind == "related_only" and d.exact == []
    assert {r.difference for r in d.related} <= {"strength", "strength_and_form"}


def test_wrong_form_is_not_exact(catalogue):
    d = decide(spec(mg("paracetamol", 650), form="capsule"), catalogue)
    assert d.kind == "related_only"
    assert any(r.medicine.id == "m-pcm650" and r.difference == "dosage_form" for r in d.related)


def test_single_ingredient_never_matches_a_combination(catalogue):
    d = decide(spec(mg("paracetamol", 650), form="tablet"), catalogue)
    assert "m-pcm650-caf" not in [m.id for m in d.exact]
    assert "m-pcm650-caf" not in [r.medicine.id for r in d.related]  # different ingredient set: not even related


def test_amoxicillin_alone_does_not_match_amoxicillin_clavulanate(catalogue):
    d = decide(spec(mg("amoxicillin", 500), form="tablet"), catalogue)
    assert d.kind == "related_only"  # the only amoxicillin tablet is the combination: a different set
    assert [r.medicine.id for r in d.related] == ["m-amx500cap"]
    d2 = decide(spec(mg("amoxicillin", 500), form="capsule"), catalogue)
    assert d2.kind == "exact" and d2.exact[0].id == "m-amx500cap"


def test_combination_requires_every_ingredient_and_strength(catalogue):
    ok = decide(spec(mg("amoxicillin", 500), mg("clavulanic acid", 125), form="tablet"), catalogue)
    assert ok.kind == "exact" and ok.exact[0].id == "m-amxclav"
    bad = decide(spec(mg("amoxicillin", 500), mg("clavulanic acid", 62.5), form="tablet"), catalogue)
    assert bad.kind == "related_only"
    order = decide(spec(mg("clavulanic acid", 125), mg("amoxicillin", 500), form="tablet"), catalogue)
    assert order.kind == "exact"  # ingredient order in the query does not matter
    swapped = decide(spec(mg("amoxicillin", 125), mg("clavulanic acid", 500), form="tablet"), catalogue)
    assert swapped.kind == "related_only"  # strengths must stay with the right ingredient


def test_plain_metformin_is_not_the_sustained_release_product(catalogue):
    plain = decide(spec(mg("metformin", 500), form="tablet"), catalogue)
    assert plain.kind == "exact" and plain.exact[0].id == "m-met500"
    assert {r.medicine.id for r in plain.related} == {"m-met500sr", "m-met500ir"}
    assert all(r.difference == "release_type" for r in plain.related)

    sr = decide(spec(mg("metformin", 500), form="tablet", release="sustained_release"), catalogue)
    assert sr.kind == "exact" and sr.exact[0].id == "m-met500sr"


def test_release_type_abbreviations_do_not_cross_match(catalogue):
    d = decide(spec(mg("metformin", 500), form="tablet", release="extended_release"), catalogue)
    assert d.kind == "related_only"  # only sustained / immediate exist in the data


def test_pantoprazole_without_release_type_asks_instead_of_guessing(catalogue):
    d = decide(spec(mg("pantoprazole", 40), form="tablet"), catalogue)
    assert d.kind == "need_release"
    assert {m.id for m in d.options} == {"m-pan40ec", "m-pan40gr"}
    gr = decide(spec(mg("pantoprazole", 40), form="tablet", release="gastro_resistant"), catalogue)
    assert gr.kind == "exact" and gr.exact[0].id == "m-pan40gr"


def test_missing_strength_lists_options(catalogue):
    d = decide(spec(("paracetamol", None, "mg", None), form="tablet"), catalogue)
    assert d.kind == "need_strength"
    assert {m.id for m in d.options} >= {"m-pcm650", "m-pcm500", "m-pcm125-sup"}


def test_missing_form_is_inferred_only_when_unique(catalogue):
    inferred = decide(spec(mg("azithromycin", 500)), catalogue)
    assert inferred.kind == "exact" and inferred.assumptions
    many = decide(spec(mg("cetirizine", 10)), catalogue)
    assert many.kind == "need_form" and {m.id for m in many.options} == {"m-cet10", "m-cet10cap"}
    pan = decide(spec(mg("pantoprazole", 40)), catalogue)
    assert pan.kind == "need_form"  # tablet and injection


def test_unit_conversion_1g_equals_1000mg(catalogue):
    from app.units import to_strength

    s = Spec([SpecIngredient("paracetamol", to_strength(D(650), "mg"))], "tablet")
    assert decide(s, catalogue).kind == "exact"
    half_g = Spec([SpecIngredient("paracetamol", to_strength(D("0.5"), "g"))], "tablet")
    assert decide(half_g, catalogue).exact[0].id == "m-pcm500"  # 0.5 g == 500 mg


def test_liquid_is_matched_on_concentration_not_the_bare_dose(catalogue):
    conc = Spec([SpecIngredient("paracetamol", Strength(D(50), "mg/ml"))], "suspension")
    assert decide(conc, catalogue).kind == "exact"
    one = Spec([SpecIngredient("paracetamol", Strength(D(1), "mg/ml"))], "suspension")
    assert decide(one, catalogue).kind == "related_only"  # 5 mg/5 ml is NOT 250 mg/5 ml


def test_percent_basis_is_part_of_identity(catalogue):
    ww = decide(spec(("clotrimazole", 1, "percent", "w/w"), form="cream"), catalogue)
    assert ww.kind == "exact" and ww.exact[0].id == "m-cream1"
    unstated = decide(spec(("clotrimazole", 1, "percent", None), form="cream"), catalogue)
    assert unstated.kind == "exact" and unstated.exact[0].id == "m-cream1x"


def test_duplicate_exact_candidates_become_ambiguous(repo, catalogue):
    twin = repo.medicines["m-pcm650"]
    import copy

    dup = copy.deepcopy(twin)
    dup.id, dup.canonical_key = "m-pcm650-dup", "paracetamol|650|mg|tablet|dup"
    d = decide(spec(mg("paracetamol", 650), form="tablet"), catalogue + [dup])
    assert d.kind == "ambiguous" and len(d.options) == 2


def test_option_query_text_round_trips_through_the_parser(repo):
    from app.rules import parse_item
    from app.vocabulary import Vocabulary

    vocab = Vocabulary({"paracetamol", "metformin", "amoxicillin", "clavulanic acid", "pantoprazole"})
    for mid in ["m-pcm650", "m-met500sr", "m-amxclav", "m-pan40gr", "m-pcm-susp"]:
        m = repo.medicines[mid]
        q = medicine_query_text(m)
        it = parse_item(q, vocab)
        assert it.complete, q
        s = Spec([SpecIngredient(i.name, i.strength) for i in it.ingredients], it.dosage_form, it.release_type)
        d = decide(s, list(repo.medicines.values()))
        assert d.kind == "exact" and d.exact[0].id == mid, q


# ----------------------------------------------------------------------------- pricing


def _prices(repo, mid):
    import asyncio

    return split_sources(asyncio.run(repo.prices_for([mid]))[mid])


def test_saving_versus_ceiling_price(repo):
    ja, ceiling, retail = _prices(repo, "m-pcm650")
    c = build_comparison(None, ceiling, ja)
    assert c.status == "saving" and c.unit == "tablet"
    assert c.reference.kind == "nppa_ceiling" and c.reference.unit_price == 2.01
    assert c.alternative.unit_price == pytest.approx(1.0313, abs=1e-4)
    assert c.saving_per_unit == pytest.approx(2.01 - 1.031333, abs=1e-4)
    assert c.saving_percent == pytest.approx(48.7, abs=0.1)
    assert c.pack_quantity == 15 and c.saving_per_pack == pytest.approx(15 * (2.01 - 1.031333), abs=0.01)


def test_brand_price_is_preferred_as_reference(repo):
    ja, ceiling, retail = _prices(repo, "m-pcm650")
    c = build_comparison(retail[0], ceiling, ja)
    assert c.reference.kind == "your_product" and c.reference.unit_price == 1.62
    assert any("not today's price" in n for n in c.notes)


def test_no_saving_is_reported_honestly(repo):
    ja, ceiling, retail = _prices(repo, "m-pcm500")
    c = build_comparison(None, ceiling, ja)
    assert c.status == "no_saving" and c.saving_per_unit is None and c.saving_percent is None


def test_no_jan_aushadhi_product_means_no_comparison(repo):
    ja, ceiling, retail = _prices(repo, "m-amx500cap")
    assert ja == [] and build_comparison(None, ceiling, ja) is None


def test_different_units_are_never_compared(repo):
    ja, ceiling, _ = _prices(repo, "m-cet10")
    ceiling[0].normalized_unit = "ml"  # pretend the ceiling were priced per ml
    c = build_comparison(None, ceiling, ja)
    assert c.status == "not_comparable" and c.saving_per_unit is None


def test_pack_price_is_not_compared_with_unit_price_when_unit_is_missing(repo):
    ja, ceiling, _ = _prices(repo, "m-cet10")
    ja[0].normalized_unit_price = None
    assert build_comparison(None, ceiling, ja).status == "not_comparable"
