from decimal import Decimal

import pytest

from app.domain import Strength
from app.rules import brand_token_sets, has_enough_letters, parse_item, sanitize_query
from app.units import (
    extract_dosage_form,
    extract_release_type,
    normalize_dosage_form,
    normalize_release_type,
    to_concentration,
    to_strength,
)
from app.vocabulary import Vocabulary

D = Decimal


@pytest.fixture
def vocab():
    bases = {
        "paracetamol", "caffeine", "amoxicillin", "clavulanic acid", "metformin", "pantoprazole",
        "cetirizine", "levocetirizine", "azithromycin", "omeprazole", "esomeprazole", "clotrimazole",
        "sodium chloride", "vitamin d3",
    }
    return Vocabulary(bases, {"amoxycillin": "amoxicillin", "cetrizine": "cetirizine"})


# ----------------------------------------------------------------------------- units


def test_mass_units_are_normalised_to_mg():
    assert to_strength(D(1), "g") == Strength(D(1000), "mg")
    assert to_strength(D(250), "mcg") == Strength(D("0.250"), "mg")
    assert to_strength(D(650), "mg") == Strength(D(650), "mg")
    assert to_strength(D(5), "parsecs") is None


def test_concentration_keeps_the_denominator_context():
    # 5 mg/5 ml is a concentration of 1 mg/ml, not "1 mg"
    assert to_concentration(D(5), "mg", D(5), "ml") == Strength(D(1), "mg/ml")
    assert to_concentration(D(250), "mg", D(5), "ml") == Strength(D(50), "mg/ml")


@pytest.mark.parametrize(
    "text,form",
    [
        ("tablets", "tablet"),
        ("Tab", "tablet"),
        ("capsule", "capsule"),
        ("eye drops", "eye_drops"),
        ("nasal spray", "nasal_spray"),
        ("powder for injection", "powder_for_injection"),
        ("syp", "syrup"),
        ("inj", "injection"),
    ],
)
def test_dosage_form_vocabulary(text, form):
    assert normalize_dosage_form(text) == form


def test_dosage_form_prefers_the_specific_form():
    assert extract_dosage_form("ciprofloxacin eye drops")[0] == "eye_drops"
    assert extract_dosage_form("ciprofloxacin drops")[0] == "drops"


@pytest.mark.parametrize(
    "text,release",
    [
        ("SR", "sustained_release"),
        ("sustained release", "sustained_release"),
        ("extended-release", "extended_release"),
        ("XR", "extended_release"),
        ("enteric coated", "enteric_coated"),
        ("gastro-resistant", "gastro_resistant"),
        ("prolonged release", "prolonged_release"),
    ],
)
def test_release_type_vocabulary(text, release):
    assert normalize_release_type(text) == release


def test_different_release_words_are_never_merged():
    # sustained / extended / prolonged / controlled are distinct database values
    values = {normalize_release_type(w) for w in ["sustained release", "extended release", "prolonged release", "controlled release"]}
    assert len(values) == 4


def test_no_release_word_means_none():
    assert extract_release_type("metformin 500 mg tablet")[0] is None


# ----------------------------------------------------------------------------- vocabulary


def test_vocabulary_exact_alias_salt_and_spelling(vocab):
    assert vocab.resolve("Paracetamol").method == "exact"
    assert vocab.resolve("amoxycillin").name == "amoxicillin"
    assert vocab.resolve("metformin hydrochloride").name == "metformin"
    r = vocab.resolve("paracetmol")
    assert r.name == "paracetamol" and r.method == "spelling"


def test_vocabulary_does_not_merge_similar_but_different_medicines(vocab):
    assert vocab.resolve("levocetirizine").name == "levocetirizine"
    assert vocab.resolve("cetirizine").name == "cetirizine"
    assert vocab.resolve("esomeprazole").name == "esomeprazole"
    assert vocab.resolve("omeprazole").name == "omeprazole"
    # not in the vocabulary, far from everything: stays unresolved rather than being forced
    assert vocab.resolve("dexlansoprazole").name is None


def test_vocabulary_multiword_segmentation(vocab):
    seg = vocab.segment("paracetamol caffeine")
    assert [r.name for r in seg] == ["paracetamol", "caffeine"]


# ----------------------------------------------------------------------------- rules parser


def test_simple_generic(vocab):
    it = parse_item("Paracetamol 650 mg tablet", vocab)
    assert it.complete
    assert [i.name for i in it.ingredients] == ["paracetamol"]
    assert it.ingredients[0].strength == Strength(D(650), "mg")
    assert it.dosage_form == "tablet" and it.release_type is None


def test_gram_is_converted(vocab):
    it = parse_item("metformin 1 g tablet", vocab)
    assert it.ingredients[0].strength == Strength(D(1000), "mg")


def test_combination_with_plus(vocab):
    it = parse_item("Amoxicillin 500 mg + Clavulanic Acid 125 mg tablet", vocab)
    assert it.complete and not it.ambiguous_split
    assert [(i.name, i.strength.value) for i in it.ingredients] == [("amoxicillin", D(500)), ("clavulanic acid", D(125))]


def test_combination_slash_strength_list(vocab):
    it = parse_item("amoxicillin + clavulanic acid 500/125 mg tablet", vocab)
    assert it.complete
    assert [i.strength.value for i in it.ingredients] == [D(500), D(125)]


def test_and_is_ambiguous_without_a_strength_list(vocab):
    it = parse_item("paracetamol 650 mg and pantoprazole 40 mg", vocab)
    assert it.ambiguous_split and not it.complete


def test_and_is_a_combination_when_the_strengths_say_so(vocab):
    it = parse_item("amoxicillin and clavulanic acid 500/125 mg tablet", vocab)
    assert it.complete and not it.ambiguous_split


def test_release_type_is_read(vocab):
    it = parse_item("Metformin SR 500 mg tablet", vocab)
    assert it.release_type == "sustained_release" and it.dosage_form == "tablet"
    assert it.ingredients[0].strength.value == D(500)


def test_liquid_concentration(vocab):
    it = parse_item("paracetamol 250 mg/5 ml suspension", vocab)
    assert it.ingredients[0].strength == Strength(D(50), "mg/ml")
    assert it.dosage_form == "suspension"


def test_percent_with_basis(vocab):
    it = parse_item("clotrimazole 1% w/w cream", vocab)
    assert it.ingredients[0].strength == Strength(D(1), "percent", "w/w")
    it2 = parse_item("clotrimazole 1% cream", vocab)
    assert it2.ingredients[0].strength == Strength(D(1), "percent", None)


def test_bare_number_is_not_assumed_to_be_mg(vocab):
    it = parse_item("metformin 500", vocab)
    assert it.ingredients[0].strength is None
    assert it.ingredients[0].bare_number == D(500)
    assert not it.complete


def test_thousands_separator(vocab):
    assert parse_item("metformin 1,000 mg tablet", vocab).ingredients[0].strength.value == D(1000)


def test_typo_is_corrected_with_a_note_marker(vocab):
    it = parse_item("paracetmol 650mg tab", vocab)
    assert it.ingredients[0].name == "paracetamol" and it.ingredients[0].resolution == "spelling"


def test_unknown_word_becomes_a_brand_term(vocab):
    it = parse_item("Crocin 650", vocab)
    assert it.ingredients == [] and it.brand_term == "crocin"
    assert it.bare_numbers == [D(650)]


def test_unknown_word_next_to_known_ingredient_is_not_silently_dropped(vocab):
    it = parse_item("paracetamol zorbix 650 mg", vocab)
    assert it.unresolved == ["zorbix"] and not it.complete


def test_brand_token_sets_are_safe_and_ordered(vocab):
    it = parse_item("Glycomet 500 MC", vocab)
    sets = brand_token_sets(it)
    assert sets[0] == (["glycomet", "mc", "500"], True)
    assert sets[1] == (["glycomet", "mc"], True)
    assert sets[-1] == (["glycomet"], False)  # dropping a brand WORD is a loosening
    hostile = parse_item("x'); drop table--", vocab)
    for tokens, _ in brand_token_sets(hostile):
        assert all(t.isalnum() for t in tokens)


def test_brand_family_fallback_never_uses_a_tiny_or_sentence_word(vocab):
    # "my tummy hurts" must not be able to match every brand containing "my"
    sets = brand_token_sets(parse_item("my tummy hurts", vocab))
    assert all(tokens != ["my"] for tokens, _ in sets)
    # a long phrase is not treated as a brand family either
    long_phrase = brand_token_sets(parse_item("please tell me about something strange today", vocab))
    assert all(len(tokens) > 1 for tokens, _ in long_phrase)


def test_sanitize_and_letters():
    assert sanitize_query("  para\x00cetamol \n 650  ") == "para cetamol 650"
    assert not has_enough_letters("650")
    assert has_enough_letters("ab")
