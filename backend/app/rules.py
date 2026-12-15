"""Deterministic parser for typed medicine text ("Amoxicillin 500 mg + Clavulanic Acid 125 mg tablet").

It never guesses: whatever it cannot read confidently is left in `unresolved` / `brand_term` so the
caller can look a brand up, ask the user, or hand the text to the LLM extractor.
"""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

from .domain import ParsedItem, QueryIngredient, Strength
from .units import (
    extract_dosage_form,
    extract_release_type,
    normalize_percent_basis,
    to_concentration,
    to_strength,
)
from .vocabulary import Vocabulary, clean_name

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")

MAX_INGREDIENTS = 4


def sanitize_query(text: str) -> str:
    """NFKC-normalise, drop control characters and collapse whitespace."""
    t = unicodedata.normalize("NFKC", text or "")
    t = _CONTROL.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def has_enough_letters(text: str) -> bool:
    return len(re.findall(r"[^\W\d_]", text)) >= 2


_NUM = r"\d+(?:\.\d+)?"
_MASS = r"mg|mcg|µg|μg|ug|gm|g|iu|units?"

_STRENGTH_RE = re.compile(
    rf"""
    (?P<conc>(?P<cv>{_NUM})\s*(?P<cu>{_MASS})\s*(?:/|per)\s*(?P<cd>{_NUM})?\s*(?P<cdu>ml|l|g|gm)(?![a-z]))
   |(?P<pct>(?P<pv>{_NUM})\s*%\s*(?P<pb>w\s*/\s*w|w\s*/\s*v|v\s*/\s*v)?)
   |(?P<lst>{_NUM}(?:\s*/\s*{_NUM})+\s*(?P<lu>{_MASS})(?![a-z]))
   |(?P<simple>(?P<sv>{_NUM})\s*(?P<su>{_MASS})(?![a-z]))
   |(?P<bare>(?<![\w.]){_NUM}(?![\w.]))
    """,
    re.I | re.X,
)

_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")

_STOPWORDS = {
    "ip", "bp", "usp", "nf", "i.p", "b.p", "film", "coated", "uncoated", "of", "the", "a", "an",
    "pack", "strip", "bottle", "vial", "ampoule", "tube", "mg", "ml",
}

_MARK = "\u0001"
# "A + B" is always one combination product. "A and B" is not: it may be two separate medicines.
_HARD_SPLIT = re.compile(r"\s*(?:\+|/|\bwith\b|\bplus\b)\s*", re.I)
_SOFT_SPLIT = re.compile(r"\s*(?:&|,|\band\b)\s*", re.I)


def _is_list_strength(text: str) -> bool:
    """`500/125 mg` style: the strengths themselves say it is a combination."""
    return bool(re.search(rf"{_NUM}\s*/\s*{_NUM}\s*(?:{_MASS})", text, re.I))


def _scan(text: str):
    """Yield (kind, payload, span) for each number group, left to right."""
    for m in _STRENGTH_RE.finditer(text):
        if m.group("conc"):
            s = to_concentration(Decimal(m["cv"]), m["cu"], Decimal(m["cd"]) if m["cd"] else None, m["cdu"])
            yield "conc", s, m.span()
        elif m.group("pct"):
            yield "pct", Strength(Decimal(m["pv"]), "percent", normalize_percent_basis(m["pb"])), m.span()
        elif m.group("lst"):
            unit = m["lu"]
            body = m["lst"][: len(m["lst"]) - len(unit)]
            yield "list", [to_strength(Decimal(n), unit) for n in re.findall(_NUM, body)], m.span()
        elif m.group("simple"):
            yield "simple", to_strength(Decimal(m["sv"]), m["su"]), m.span()
        else:
            yield "bare", Decimal(m["bare"]), m.span()


def parse_item(text: str, vocab: Vocabulary) -> ParsedItem:
    """Parse one medicine mention. See the module docstring for the contract."""
    original = sanitize_query(text)
    work = _THOUSANDS.sub("", original)
    item = ParsedItem(mention=original)

    # 1. release type and dosage form words
    item.release_type, work = extract_release_type(work)
    item.dosage_form, work = extract_dosage_form(work)

    # 2. strengths; each matched span becomes a marker so the remaining names keep their order
    strengths: list[Strength] = []
    bare: list[Decimal] = []
    pieces: list[str] = []
    cursor = 0
    unreadable = False
    for kind, payload, (start, end) in _scan(work):
        pieces.append(work[cursor:start])
        pieces.append(f" {_MARK} ")
        cursor = end
        if kind == "bare":
            bare.append(payload)
        elif kind == "list":
            strengths.extend(s for s in payload if s is not None)
            unreadable = unreadable or any(s is None for s in payload)
        elif payload is None:
            unreadable = True
        else:
            strengths.append(payload)
    pieces.append(work[cursor:])
    names_text = "".join(pieces)
    item.strengths, item.bare_numbers = strengths, bare
    if unreadable:
        item.notes.append("Some strength units could not be read.")

    if not re.search(r"[a-z]", names_text.replace(_MARK, ""), re.I):
        item.unresolved.append("no medicine name found")
        return item

    # 3. ingredient phrases
    soft = bool(_SOFT_SPLIT.search(names_text))
    hard = bool(_HARD_SPLIT.search(names_text))
    phrases: list[str] = []
    for chunk in _SOFT_SPLIT.split(names_text):
        for part in _HARD_SPLIT.split(chunk):
            words = [
                w
                for w in re.sub(r"[^\w\s.\-]", " ", part.replace(_MARK, " ")).split()
                if w.lower().strip(".") not in _STOPWORDS
            ]
            if words:
                phrases.append(" ".join(words))

    ingredients: list[QueryIngredient] = []
    leftovers: list[str] = []
    space_split = False
    for phrase in phrases:
        res = vocab.resolve(phrase)
        if res.name:
            ingredients.append(QueryIngredient(raw=phrase, name=res.name, resolution=res.method))
            continue
        seg = vocab.segment(phrase)
        if seg and len(seg) > 1:
            space_split = True
            ingredients.extend(QueryIngredient(raw=r.name or "", name=r.name, resolution=r.method) for r in seg)
            continue
        found, unknown = vocab.partial(phrase)
        if found and unknown:
            ingredients.extend(QueryIngredient(raw=r.name or "", name=r.name, resolution=r.method) for r in found)
            leftovers.extend(unknown)
            continue
        leftovers.append(phrase)

    if len(ingredients) > MAX_INGREDIENTS:
        item.unresolved.append("more than four ingredients")
        return item

    if not ingredients:
        # nothing is a known ingredient: most likely a brand name
        item.brand_term = clean_name(" ".join(leftovers)) or None
        return item

    item.ingredients = ingredients
    if leftovers:
        # e.g. "paracetamol crocin": never silently drop an unknown word
        item.unresolved.extend(leftovers)
        return item

    if len(ingredients) > 1 and not _is_list_strength(original) and (space_split or (soft and not hard)):
        item.ambiguous_split = True

    _attach_strengths(item, strengths, bare)
    return item


def _attach_strengths(item: ParsedItem, strengths: list[Strength], bare: list[Decimal]) -> None:
    n = len(item.ingredients)
    if len(strengths) == n:
        for ing, s in zip(item.ingredients, strengths):
            ing.strength = s
    elif not strengths and len(bare) == n:
        # "metformin 500": the unit is missing, so it is never assumed to be mg
        for ing, b in zip(item.ingredients, bare):
            ing.bare_number = b
    elif strengths or bare:
        item.notes.append(
            f"Found {len(strengths) + len(bare)} strength value(s) for {n} ingredient(s); please check them."
        )
        item.ambiguous_split = True


def _plain_number(d: Decimal) -> str:
    return f"{d.normalize():f}"


def brand_token_sets(item: ParsedItem) -> list[tuple[list[str], bool]]:
    """Token sets for a brand lookup, strictest first; a hit must contain EVERY token of a set.

    Each entry is (tokens, uses_all_brand_words). Dropping a typed NUMBER is not a loosening (numbers
    are checked against the medicine's strengths afterwards); dropping a typed WORD is.
    Only [a-z0-9] tokens survive, so the values are safe to place in a PostgREST ilike filter.
    Example: 'Glycomet 500 MC' -> [([glycomet, mc, 500], True), ([glycomet, mc], True), ([glycomet], False)].
    """
    words = [w for w in clean_name(item.brand_term or "").split() if w]
    if not words:
        return []
    numbers = [_plain_number(n) for n in item.bare_numbers]
    numbers += [_plain_number(s.value) for s in item.strengths if s.unit != "percent"]
    candidates: list[tuple[list[str], bool]] = [(words + numbers, True), (words, True)]
    # Last resort: the brand family word alone ("Augmentin" for "Augmentin 625"). Only for a real word
    # at the start of a short phrase, so sentences like "my tummy hurts" cannot match brands containing "my".
    if len(words) > 1 and len(words) <= 3 and len(words[0]) >= 4:
        candidates.append((words[:1], False))
    sets: list[tuple[list[str], bool]] = []
    for candidate, all_words in candidates:
        tokens = list(dict.fromkeys(t for t in candidate if t))
        if tokens and all(tokens != t for t, _ in sets):
            sets.append((tokens, all_words))
    return sets
