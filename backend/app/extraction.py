"""Turn user text into ParsedItems: deterministic rules first, LLM only when the rules cannot finish.

The LLM is treated as an untrusted reader. Each thing it returns is accepted only if it can be
re-derived from the user's own text or the medicine database:
  * ingredient names   -> must resolve in the database vocabulary (exact / alias / salt / unique typo)
  * strengths          -> must also be found by the deterministic scanner in the user's text
  * dosage form / release type -> must be mentioned in the user's text
  * a brand's guessed ingredients -> kept as an unverified hint, never used to match
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from .domain import ParsedItem, QueryIngredient, Strength
from .llm import LLMError, LLMExtractor, LLMItem
from .rules import parse_item
from .units import (
    form_present_in_text,
    normalize_dosage_form,
    normalize_release_type,
    release_present_in_text,
    to_concentration,
    to_strength,
)
from .vocabulary import Vocabulary, clean_name

MAX_ITEMS = 5


@dataclass
class Extraction:
    items: list[ParsedItem]
    method: Literal["rules", "ai"] = "rules"
    provider: str | None = None
    model: str | None = None
    notes: list[str] = field(default_factory=list)
    not_medicine: bool = False


def needs_llm(item: ParsedItem) -> bool:
    """Rules are enough when every word was understood and the ingredient list is unambiguous."""
    return not (item.resolved and not item.ambiguous_split)


def _tokens_present(words: str, text: str) -> bool:
    hay = set(clean_name(text).split())
    needed = clean_name(words).split()
    return bool(needed) and all(w in hay for w in needed)


def _same_strength(a: Strength, b: Strength) -> bool:
    return a.unit == b.unit and a.value == b.value


def build_item_from_llm(li: LLMItem, text: str, vocab: Vocabulary, multi: bool = False) -> ParsedItem:
    located = bool(li.mention) and li.mention.lower() in text.lower()
    mention = li.mention if located else text
    evidence = parse_item(mention, vocab)  # deterministic scan of what was actually typed
    item = ParsedItem(mention=mention, strengths=evidence.strengths, bare_numbers=evidence.bare_numbers)

    # With several medicines in one text and no way to locate this one's words, a form or release
    # word could belong to a different medicine, so it is not inherited (the user is asked instead).
    if located or not multi:
        form = normalize_dosage_form(li.dosage_form)
        if form and form_present_in_text(form, mention):
            item.dosage_form = form
        release = normalize_release_type(li.release_type)
        if release and release_present_in_text(release, mention):
            item.release_type = release
        item.dosage_form = item.dosage_form or evidence.dosage_form
        item.release_type = item.release_type or evidence.release_type
    else:
        item.notes.append("Could not tell which dosage form belongs to which medicine.")

    if li.kind == "brand" and li.brand_name and _tokens_present(li.brand_name, text):
        item.brand_term = clean_name(li.brand_name)
        for hint in li.likely_ingredients_if_brand:
            r = vocab.resolve(hint)
            if r.name and r.name not in item.hint_ingredients:
                item.hint_ingredients.append(r.name)
        return item

    for ing in li.ingredients:
        r = vocab.resolve(ing.name)
        if not r.name:
            item.unresolved.append(ing.name)
            continue
        q = QueryIngredient(raw=ing.name, name=r.name, resolution=r.method)
        if ing.strength_value is not None:
            value = Decimal(str(ing.strength_value))
            claimed: Strength | None = None
            if ing.per_value is not None or ing.per_unit:
                claimed = to_concentration(
                    value,
                    ing.strength_unit or "",
                    Decimal(str(ing.per_value)) if ing.per_value else None,
                    ing.per_unit or "ml",
                )
            elif ing.strength_unit:
                claimed = to_strength(value, ing.strength_unit)
            if claimed is not None and any(_same_strength(claimed, s) for s in evidence.strengths):
                # keep the scanner's own object so a percent basis typed by the user is preserved
                q.strength = next(s for s in evidence.strengths if _same_strength(claimed, s))
            elif value in evidence.bare_numbers or any(value == s.value for s in evidence.strengths):
                q.bare_number = value
        item.ingredients.append(q)

    if not item.ingredients and not item.unresolved and li.brand_name and _tokens_present(li.brand_name, text):
        item.brand_term = clean_name(li.brand_name)
    return item


async def extract_items(text: str, vocab: Vocabulary, llm: LLMExtractor | None) -> Extraction:
    rule_item = parse_item(text, vocab)
    for ing in rule_item.ingredients:
        if ing.resolution == "spelling":
            rule_item.notes.append(f"Read '{ing.raw}' as '{ing.name}'.")

    if not needs_llm(rule_item):
        return Extraction(items=[rule_item], method="rules", notes=list(rule_item.notes))

    if llm is None or not llm.configured:
        return Extraction(items=[rule_item], method="rules", notes=["AI reading is not configured."])

    try:
        result, provider, model = await llm.extract(text)
    except LLMError:
        return Extraction(
            items=[rule_item],
            method="rules",
            notes=["The AI reader was unavailable, so the text was read with built-in rules only."],
        )

    if not result.is_medicine_query or not result.items:
        return Extraction(items=[], method="ai", provider=provider, model=model, not_medicine=True)

    picked = result.items[:MAX_ITEMS]
    items = [build_item_from_llm(li, text, vocab, multi=len(picked) > 1) for li in picked]
    notes: list[str] = []
    for it in items:
        for ing in it.ingredients:
            if ing.resolution == "spelling":
                notes.append(f"Read '{ing.raw}' as '{ing.name}'.")
    return Extraction(items=items, method="ai", provider=provider, model=model, notes=notes)
