"""Service-level behaviour against the in-memory catalogue, including every LLM guard."""
from decimal import Decimal

import pytest

from app.llm import LLMError, LLMItem, LLMIngredient, LLMResult
from app.service import recommend

pytestmark = pytest.mark.anyio


class FakeLLM:
    configured = True

    def __init__(self, result: LLMResult | None = None, error: Exception | None = None):
        self.result, self.error, self.calls = result, error, []

    async def extract(self, text):
        self.calls.append(text)
        if self.error:
            raise self.error
        return self.result, "groq", "fake-model"


async def run(repo, cache, query, llm=None, medicine_id=None):
    return await recommend(query, medicine_id, repo, cache, llm)


# ----------------------------------------------------------------------------- deterministic path


async def test_exact_match_with_jan_aushadhi_saving(repo, cache):
    r = await run(repo, cache, "Paracetamol 650 mg tablet")
    item = r.results[0]
    assert r.interpretation.method == "rules"
    assert item.status == "exact"
    assert item.matched_medicine.name == "Paracetamol 650 mg tablet"
    assert [i.name for i in item.matched_medicine.ingredients] == ["paracetamol"]
    assert item.matched_medicine.dosage_form == "tablet"
    assert item.jan_aushadhi[0].price == 15.47 and item.jan_aushadhi[0].unit_price == pytest.approx(1.0313, abs=1e-4)
    assert item.jan_aushadhi[0].source.drug_code == "511"
    assert item.nppa_ceiling[0].price == 2.01 and item.nppa_ceiling[0].source.order_number == "1547(E)"
    assert item.nppa_retail[0].brand_name == "Leemol" and item.retail_listing_count == 1
    assert item.comparison.status == "saving" and item.comparison.reference.kind == "nppa_ceiling"
    assert item.your_product is None


async def test_llm_is_not_called_when_rules_can_finish(repo, cache):
    llm = FakeLLM(LLMResult())
    await run(repo, cache, "cetirizine 10 mg tablet", llm)
    assert llm.calls == []


async def test_strength_and_form_decide_the_match(repo, cache):
    wrong_strength = (await run(repo, cache, "paracetamol 700 mg tablet")).results[0]
    assert wrong_strength.status == "related_only" and wrong_strength.matched_medicine is None
    wrong_form = (await run(repo, cache, "paracetamol 650 mg capsule")).results[0]
    assert wrong_form.status == "related_only" and wrong_form.jan_aushadhi == []


async def test_combination_is_matched_as_a_set(repo, cache):
    r = (await run(repo, cache, "Amoxicillin 500 mg + Clavulanic Acid 125 mg tablet")).results[0]
    assert r.status == "exact" and r.matched_medicine.is_combination
    assert [i.name for i in r.matched_medicine.ingredients] == ["amoxicillin", "clavulanic acid"]
    assert r.jan_aushadhi[0].source.drug_code == "90"
    alone = (await run(repo, cache, "Amoxicillin 500 mg tablet")).results[0]
    assert alone.status == "related_only"  # only the capsule is amoxicillin alone
    assert [x.medicine.id for x in alone.related] == ["m-amx500cap"]  # the combination is not even related


async def test_release_type_is_respected(repo, cache):
    plain = (await run(repo, cache, "metformin 500 mg tablet")).results[0]
    assert plain.status == "exact" and plain.matched_medicine.release_type == "not_specified"
    assert {x.medicine.release_type for x in plain.related} == {"sustained_release", "immediate_release"}
    assert all(x.difference == "release_type" for x in plain.related)
    sr = (await run(repo, cache, "Metformin SR 500 mg tablet")).results[0]
    assert sr.status == "exact" and sr.matched_medicine.release_type == "sustained_release"
    assert sr.jan_aushadhi == []  # the Jan Aushadhi price belongs to the plain tablet only


async def test_pantoprazole_asks_which_release_type(repo, cache):
    r = (await run(repo, cache, "pantoprazole 40 mg tablet")).results[0]
    assert r.status == "needs_confirmation" and r.matched_medicine is None
    assert {o.label for o in r.options} == {
        "Pantoprazole 40 mg tablet (enteric coated)",
        "Pantoprazole 40 mg tablet (gastro resistant)",
    }
    assert all(o.medicine_id for o in r.options)


async def test_no_jan_aushadhi_product_is_stated_plainly(repo, cache):
    r = (await run(repo, cache, "amoxicillin 500 mg capsule")).results[0]
    assert r.status == "exact" and r.jan_aushadhi == [] and r.comparison is None
    assert "No Jan Aushadhi product" in r.message


async def test_no_saving_case(repo, cache):
    r = (await run(repo, cache, "paracetamol 500 mg tablet")).results[0]
    assert r.status == "exact" and r.comparison.status == "no_saving"


async def test_missing_strength_offers_options_not_a_guess(repo, cache):
    r = (await run(repo, cache, "paracetamol tablet")).results[0]
    assert r.status == "needs_confirmation" and r.matched_medicine is None
    assert "Paracetamol 650 mg tablet" in [o.label for o in r.options]
    assert r.comparison is None


async def test_bare_number_requires_a_unit(repo, cache):
    r = (await run(repo, cache, "metformin 500")).results[0]
    assert r.status == "needs_confirmation" and r.matched_medicine is None
    assert "unit" in r.message.lower()
    assert any(o.medicine_id == "m-met500" for o in r.options)


async def test_spelling_fix_is_disclosed(repo, cache):
    r = await run(repo, cache, "paracetmol 650mg tab")
    assert r.results[0].status == "exact"
    assert any("paracetmol" in n and "paracetamol" in n for n in r.interpretation.notes)


async def test_unknown_word_is_reported_not_dropped(repo, cache):
    r = (await run(repo, cache, "paracetamol zorbix 650 mg")).results[0]
    assert r.status == "needs_confirmation" and "zorbix" in r.message


async def test_similar_medicines_are_not_merged(repo, cache):
    r = (await run(repo, cache, "levocetirizine 10 mg tablet")).results[0]
    assert r.status == "related_only"  # levocetirizine exists (5 mg); it is not cetirizine
    assert all(x.medicine.ingredients[0].name == "levocetirizine" for x in r.related)


async def test_invalid_inputs(repo, cache):
    for text in ["650", "   ", "!!!", "x"]:
        r = (await run(repo, cache, text)).results[0]
        assert r.status == "invalid_input", text
    unknown = (await run(repo, cache, "qwertyuiop 10 mg")).results[0]
    assert unknown.status == "no_match"


async def test_hostile_text_is_inert(repo, cache):
    r = (await run(repo, cache, "'; drop table medicines; -- 650")).results[0]
    assert r.status in {"no_match", "invalid_input"}
    assert r.matched_medicine is None


# ----------------------------------------------------------------------------- brands


async def test_brand_in_the_database_is_resolved_from_its_record(repo, cache):
    r = (await run(repo, cache, "Leemol 650")).results[0]
    assert r.status == "exact" and r.matched_medicine.canonical_key == "paracetamol|650|mg|tablet"
    assert r.your_product.brand_name == "Leemol" and r.your_product.price == 1.62
    assert r.comparison.reference.kind == "your_product"
    assert "found in the NPPA retail price data" in r.assumptions[0]


async def test_brand_with_a_conflicting_strength_is_not_matched(repo, cache):
    r = (await run(repo, cache, "Leemol 500 mg")).results[0]
    assert r.status == "ambiguous" and r.matched_medicine is None
    assert r.options and r.options[0].medicine_id == "m-pcm650"


async def test_a_brand_in_the_data_never_reaches_the_llm(repo, cache):
    llm = FakeLLM(LLMResult())
    r = await run(repo, cache, "Leemol 650", llm)
    assert llm.calls == [] and r.interpretation.method == "rules"
    assert r.results[0].status == "exact" and r.results[0].your_product.brand_name == "Leemol"


async def test_sentences_do_not_turn_into_junk_brand_matches(repo, cache):
    r = (await run(repo, cache, "my tummy hurts")).results[0]
    assert r.status == "no_match" and r.options == []


async def test_unknown_brand_without_llm_is_a_clear_no_match(repo, cache):
    r = (await run(repo, cache, "Crocin 650")).results[0]
    assert r.status == "no_match" and r.ai_hint is None
    assert "generic name" in r.message


# ----------------------------------------------------------------------------- LLM guards


def llm_item(**kw):
    base = dict(mention="", kind="generic", ingredients=[], dosage_form=None, release_type=None, brand_name=None)
    base.update(kw)
    return LLMItem(**base)


async def test_unknown_brand_hint_is_offered_but_never_used_to_match(repo, cache):
    llm = FakeLLM(
        LLMResult(items=[llm_item(mention="Crocin 650", kind="brand", brand_name="Crocin", likely_ingredients_if_brand=["Paracetamol"])])
    )
    r = await run(repo, cache, "Crocin 650", llm)
    item = r.results[0]
    assert r.interpretation.method == "ai" and r.interpretation.provider == "groq"
    assert item.status == "needs_confirmation"
    assert item.matched_medicine is None and item.jan_aushadhi == [] and item.comparison is None
    assert item.ai_hint.ingredients == ["paracetamol"] and "guess" in item.ai_hint.note
    assert item.options[0].query == "paracetamol 650 mg" and item.options[0].medicine_id is None
    assert "unverified" in item.options[0].detail


async def test_hint_not_in_database_vocabulary_is_discarded(repo, cache):
    llm = FakeLLM(LLMResult(items=[llm_item(mention="Zorbix", kind="brand", brand_name="Zorbix", likely_ingredients_if_brand=["Madeupamine"])]))
    item = (await run(repo, cache, "Zorbix 10", llm)).results[0]
    assert item.ai_hint is None and item.status == "no_match"


async def test_llm_strength_not_in_the_text_is_dropped(repo, cache):
    llm = FakeLLM(
        LLMResult(
            items=[
                llm_item(
                    mention="paracetamol and tablets please",
                    ingredients=[LLMIngredient(name="paracetamol", strength_value=650, strength_unit="mg")],
                    dosage_form="tablet",
                )
            ]
        )
    )
    item = (await run(repo, cache, "paracetamol and tablets please", llm)).results[0]
    assert item.status == "needs_confirmation"  # 650 was invented by the model: not used
    assert item.matched_medicine is None


async def test_llm_dosage_form_not_in_the_text_is_ignored(repo, cache):
    llm = FakeLLM(
        LLMResult(
            items=[
                llm_item(
                    mention="my azithromycin 500 mg please",
                    ingredients=[LLMIngredient(name="azithromycin", strength_value=500, strength_unit="mg")],
                    dosage_form="injection",
                )
            ]
        )
    )
    item = (await run(repo, cache, "my azithromycin 500 mg please", llm)).results[0]
    assert item.parsed.dosage_form is None
    assert item.status == "exact" and item.matched_medicine.dosage_form == "tablet"  # unique form, disclosed
    assert item.assumptions


async def test_llm_ingredient_outside_the_database_stays_unresolved(repo, cache):
    llm = FakeLLM(
        LLMResult(items=[llm_item(mention="take flurbiprofenx 50 mg", ingredients=[LLMIngredient(name="flurbiprofenx", strength_value=50, strength_unit="mg")])])
    )
    item = (await run(repo, cache, "take flurbiprofenx 50 mg", llm)).results[0]
    assert item.status == "needs_confirmation" and item.matched_medicine is None


async def test_natural_language_with_two_medicines(repo, cache):
    text = "I take Paracetamol 650 mg tablet and Cetrizine 10 mg tablet daily"
    llm = FakeLLM(
        LLMResult(
            items=[
                llm_item(
                    mention="Paracetamol 650 mg tablet",
                    ingredients=[LLMIngredient(name="Paracetamol", strength_value=650, strength_unit="mg")],
                    dosage_form="tablet",
                ),
                llm_item(
                    mention="Cetrizine 10 mg tablet",
                    ingredients=[LLMIngredient(name="Cetrizine", strength_value=10, strength_unit="mg")],
                    dosage_form="tablet",
                ),
            ]
        )
    )
    r = await run(repo, cache, text, llm)
    assert len(r.results) == 2 and [x.status for x in r.results] == ["exact", "exact"]
    assert [x.matched_medicine.canonical_key for x in r.results] == [
        "paracetamol|650|mg|tablet",
        "cetirizine|10|mg|tablet",
    ]


async def test_llm_can_say_two_names_are_one_combination(repo, cache):
    text = "amoxicillin and clavulanic acid 500 mg 125 mg tablet"
    llm = FakeLLM(
        LLMResult(
            items=[
                llm_item(
                    mention=text,
                    ingredients=[
                        LLMIngredient(name="amoxicillin", strength_value=500, strength_unit="mg"),
                        LLMIngredient(name="clavulanic acid", strength_value=125, strength_unit="mg"),
                    ],
                    dosage_form="tablet",
                )
            ]
        )
    )
    item = (await run(repo, cache, text, llm)).results[0]
    assert item.status == "exact" and item.matched_medicine.id == "m-amxclav"


async def test_non_medicine_text(repo, cache):
    llm = FakeLLM(LLMResult(is_medicine_query=False, items=[]))
    item = (await run(repo, cache, "what is the weather today", llm)).results[0]
    assert item.status == "invalid_input"


async def test_llm_failure_falls_back_to_rules(repo, cache):
    llm = FakeLLM(error=LLMError("down"))
    r = await run(repo, cache, "Crocin 650", llm)
    assert r.interpretation.method == "rules"
    assert any("unavailable" in n for n in r.interpretation.notes)
    assert r.results[0].status == "no_match"


async def test_ambiguous_and_without_llm_asks(repo, cache):
    r = (await run(repo, cache, "paracetamol 650 mg and cetirizine 10 mg")).results[0]
    assert r.status == "needs_confirmation" and "combination" in r.message.lower()


# ----------------------------------------------------------------------------- selected options


async def test_selected_option_resolves_that_formulation(repo, cache):
    r = (await run(repo, cache, "Pantoprazole 40 mg tablet (gastro resistant)", medicine_id="m-pan40gr")).results[0]
    assert r.status == "exact" and r.matched_medicine.id == "m-pan40gr"
    assert r.jan_aushadhi[0].source.drug_code == "300"
    assert r.assumptions == ["You chose this exact formulation from the list."]


async def test_selected_unknown_medicine_id(repo, cache):
    r = (await run(repo, cache, "whatever", medicine_id="nope")).results[0]
    assert r.status == "no_match"


async def test_responses_carry_disclaimer_and_data_notes(repo, cache):
    r = await run(repo, cache, "paracetamol 650 mg tablet")
    assert "not medical advice" in r.disclaimer
    assert any("not today's prices" in n for n in r.data_notes)
    assert r.dataset_version == "p1-test"
    assert all(Decimal(str(p.price)) >= 0 for p in r.results[0].jan_aushadhi)
