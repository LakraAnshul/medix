"""End-to-end recommendation flow.

  text -> extraction (rules, LLM only when needed) -> deterministic match against the database
       -> prices from Jan Aushadhi / NPPA -> per-unit comparison

Nothing in here asks an LLM whether two medicines are equivalent. The only question the matcher
answers is "do the ingredient set, every strength, the dosage form and the release type all
equal?", and the comparison only reports price differences for those equal formulations.
"""
from __future__ import annotations

import asyncio
import re
from decimal import Decimal

from .domain import DbMedicine, DbPrice, ParsedItem, QueryIngredient
from .extraction import extract_items
from .llm import LLMExtractor
from .matcher import (
    Decision,
    Related,
    Spec,
    SpecIngredient,
    db_strengths,
    decide,
    ingredient_matches,
    medicine_label,
    medicine_query_text,
    pretty,
    primary_strength,
    related_for,
    strength_summary,
)
from .pricing import (
    CEILING,
    JA,
    MAX_RETAIL_SHOWN,
    RETAIL,
    build_comparison,
    latest_price_for_product,
    split_sources,
    to_price_out,
)
from .repository import MedicineRepository, VocabularyCache
from .rules import brand_token_sets, has_enough_letters, parse_item, sanitize_query
from .schemas import (
    AiHintOut,
    IngredientOut,
    Interpretation,
    ItemResult,
    MedicineOut,
    OptionOut,
    ParsedIngredientOut,
    ParsedOut,
    RecommendResponse,
    RelatedOut,
)
from .units import display_strength, to_strength
from .vocabulary import Vocabulary, clean_name

DISCLAIMER = (
    "Prices come from Jan Aushadhi and NPPA documents. A match means the same active ingredients, "
    "strength, dosage form and release type in those documents. It is not medical advice and not a "
    "statement that one product can replace another. Check with your doctor or pharmacist before "
    "changing any medicine."
)
DATA_NOTES = [
    "NPPA retail prices are the prices notified on the stated order date, not today's prices.",
    "NPPA ceiling prices are maximum legal prices, excluding taxes.",
    "Jan Aushadhi prices are list MRPs; the source does not say whether taxes are included.",
]

# Review reasons that affect how trustworthy a formulation's parsed strength/form is.
QUALITY_REASONS = {
    "strength_unparsed",
    "dosage_form_unknown",
    "strength_count_mismatch",
    "strength_without_name",
    "no_active_ingredient",
    "low_confidence",
}
MAX_RELATED = 8
MAX_OPTIONS = 12


# --------------------------------------------------------------------------- output helpers


def to_medicine_out(m: DbMedicine) -> MedicineOut:
    ings = []
    for i in m.active_ingredients:
        s = primary_strength(i)
        ings.append(
            IngredientOut(
                name=i.base_name,
                strength=display_strength(s) if s else None,
                strength_value=float(s.value) if s else None,
                strength_unit=s.unit if s else None,
            )
        )
    return MedicineOut(
        id=m.id,
        name=medicine_label(m),
        canonical_key=m.canonical_key,
        ingredients=ings,
        dosage_form=m.dosage_form,
        release_type=m.release_type,
        is_combination=m.is_combination,
        strength_summary=strength_summary(m),
        data_quality_flag=bool(set(m.review_reasons) & QUALITY_REASONS),
    )


def parsed_out(item: ParsedItem) -> ParsedOut:
    ings = []
    for i in item.ingredients:
        if i.strength:
            shown = display_strength(i.strength)
        elif i.bare_number is not None:
            shown = f"{i.bare_number.normalize():f} (unit not stated)"
        else:
            shown = None
        ings.append(ParsedIngredientOut(name=i.name or i.raw, strength=shown))
    return ParsedOut(
        ingredients=ings,
        dosage_form=item.dosage_form,
        release_type=item.release_type,
        brand=item.brand_term,
    )


def _result(item: ParsedItem, status, message: str, **kw) -> ItemResult:
    return ItemResult(input_text=item.mention, status=status, message=message, parsed=parsed_out(item), **kw)


def _availability(prices: list[DbPrice]) -> str:
    ja, ceiling, retail = split_sources(prices)
    parts = []
    if ja:
        parts.append("Jan Aushadhi")
    if ceiling:
        parts.append("NPPA ceiling")
    if retail:
        parts.append(f"NPPA retail ({len(retail)})")
    return ", ".join(parts) if parts else "No price data"


async def options_from(meds: list[DbMedicine], repo: MedicineRepository, limit: int = MAX_OPTIONS) -> list[OptionOut]:
    """Choice chips for a set of candidate formulations, best-covered first."""
    prices = await repo.prices_for([m.id for m in meds])
    ranked = sorted(
        meds,
        key=lambda m: (-len({p.source_code for p in prices.get(m.id, []) if p.source_code in {JA, CEILING, RETAIL}}), m.canonical_key),
    )
    out = []
    for m in ranked:
        if len(out) >= limit:
            break
        out.append(
            OptionOut(
                label=medicine_label(m),
                query=medicine_query_text(m) or medicine_label(m),
                medicine_id=m.id,
                detail=_availability(prices.get(m.id, [])),
            )
        )
    return out


async def related_out(related: list[Related], repo: MedicineRepository) -> list[RelatedOut]:
    shown = related[:MAX_RELATED]
    prices = await repo.prices_for([r.medicine.id for r in shown])
    out = []
    for r in shown:
        ps = prices.get(r.medicine.id, [])
        out.append(
            RelatedOut(
                medicine=to_medicine_out(r.medicine),
                difference=r.difference,
                difference_text=r.text,
                has_jan_aushadhi=any(p.source_code == JA for p in ps),
                has_nppa_ceiling=any(p.source_code == CEILING for p in ps),
                query=medicine_query_text(r.medicine) or medicine_label(r.medicine),
                medicine_id=r.medicine.id,
            )
        )
    return out


async def _pivot(names: list[str], repo: MedicineRepository) -> str:
    """The ingredient shared by the fewest medicines keeps the candidate set small."""
    if len(names) == 1:
        return names[0]
    counts = await asyncio.gather(*(repo.count_with_ingredient(n) for n in names))
    return min(zip(counts, names))[1]


# --------------------------------------------------------------------------- exact-match result


async def _exact_result(
    item: ParsedItem,
    med: DbMedicine,
    repo: MedicineRepository,
    *,
    related: list[Related],
    assumptions: list[str],
    brand_tokens: set[str] | None = None,
    brand_product_ids: set[str] | None = None,
    message: str | None = None,
) -> ItemResult:
    prices_by_med = await repo.prices_for([med.id])
    prices = [p for p in prices_by_med.get(med.id, []) if p.source_code in {JA, CEILING, RETAIL}]
    ja, ceiling, retail = split_sources(prices)

    your: DbPrice | None = None
    if brand_product_ids:
        rows = [p for p in retail if p.product_id in brand_product_ids]
        your = max(rows, key=lambda p: p.source_date or "") if rows else None
    if your is None and brand_tokens:
        rows = [
            p
            for p in retail
            if p.product and p.product.brand_name and set(clean_name(p.product.brand_name).split()) <= brand_tokens
        ]
        your = max(rows, key=lambda p: p.source_date or "") if rows else None

    comparison = build_comparison(your, ceiling, ja)
    label = medicine_label(med)
    if message is None:
        if ja:
            message = f"Exact match: {label}. Jan Aushadhi lists this exact formulation."
        elif ceiling or retail:
            message = f"Exact match: {label}. No Jan Aushadhi product in the data for this exact formulation."
        else:
            message = f"Exact match: {label}, but the data has no price for it."

    return _result(
        item,
        "exact",
        message,
        matched_medicine=to_medicine_out(med),
        your_product=to_price_out(your) if your else None,
        jan_aushadhi=[to_price_out(p) for p in ja],
        nppa_ceiling=[to_price_out(p) for p in ceiling[:2]],
        nppa_retail=[to_price_out(p) for p in retail[:MAX_RETAIL_SHOWN]],
        retail_listing_count=len(retail),
        comparison=comparison,
        related=await related_out(related, repo),
        assumptions=assumptions,
    )


# --------------------------------------------------------------------------- composition path


def _spec_from_item(item: ParsedItem) -> Spec:
    return Spec(
        ingredients=[SpecIngredient(i.name or "", i.strength) for i in item.ingredients],
        dosage_form=item.dosage_form,
        release_type=item.release_type,
    )


async def _resolve_composition(item: ParsedItem, repo: MedicineRepository) -> ItemResult:
    names = [i.name for i in item.ingredients if i.name]
    spec = _spec_from_item(item)

    # A number without a unit is never assumed to be mg. We show what "as mg" would match instead.
    hypothetical = False
    for ing, s in zip(item.ingredients, spec.ingredients):
        if s.strength is None and ing.bare_number is not None:
            s.strength = to_strength(ing.bare_number, "mg")
            hypothetical = True

    pivot = await _pivot(names, repo)
    candidates = await repo.medicines_with_ingredient(pivot)
    decision = decide(spec, candidates)

    if hypothetical:
        matches = decision.exact or decision.options
        if decision.kind in {"exact", "need_form", "need_release", "ambiguous"} and (decision.exact or decision.options):
            return _result(
                item,
                "needs_confirmation",
                "Please include the unit of the strength. Did you mean one of these (in mg)?",
                options=await options_from(matches, repo),
            )
        return _result(
            item,
            "needs_confirmation",
            "Please include the unit of the strength (for example mg) so the exact medicine can be matched.",
        )

    return await _from_decision(item, decision, candidates, repo)


async def _from_decision(
    item: ParsedItem, decision: Decision, candidates: list[DbMedicine], repo: MedicineRepository
) -> ItemResult:
    kind = decision.kind
    if kind == "exact":
        return await _exact_result(
            item, decision.exact[0], repo, related=decision.related, assumptions=decision.assumptions
        )
    if kind == "ambiguous":
        return _result(
            item,
            "ambiguous",
            "More than one formulation in the data fits your text. Choose the one you mean.",
            options=await options_from(decision.options, repo),
        )
    if kind == "need_strength":
        return _result(
            item,
            "needs_confirmation",
            "Which strength? Matching needs the exact strength of every ingredient.",
            options=await options_from(decision.options, repo),
        )
    if kind == "need_form":
        return _result(
            item,
            "needs_confirmation",
            "Which dosage form? This strength exists in more than one form.",
            options=await options_from(decision.options, repo),
        )
    if kind == "need_release":
        return _result(
            item,
            "needs_confirmation",
            "This strength exists only with a specific release type. Confirm which one you have.",
            options=await options_from(decision.options, repo),
        )
    if kind == "related_only":
        return _result(
            item,
            "related_only",
            f"No exact match. {decision.reason}",
            related=await related_out(decision.related, repo),
        )
    return _result(
        item,
        "no_match",
        "No medicine with exactly these active ingredients was found in the Jan Aushadhi / NPPA data.",
    )


# --------------------------------------------------------------------------- brand path


def _brand_constraints_ok(item: ParsedItem, med: DbMedicine, brand_text: str) -> bool:
    """A brand hit must agree with any strength / form / release the user also typed."""
    words = set(clean_name(brand_text).split())
    actives = med.active_ingredients
    for s in item.strengths:
        if not any(ingredient_matches(s, i) for i in actives):
            return False
    for n in item.bare_numbers:
        plain = f"{n.normalize():f}"
        if plain not in words and not any(st.value == n for i in actives for st in db_strengths(i)):
            return False
    if item.dosage_form and med.dosage_form != item.dosage_form:
        return False
    if item.release_type and med.release_type != item.release_type:
        return False
    return True


async def _resolve_brand(item: ParsedItem, repo: MedicineRepository) -> ItemResult:
    hits, relaxed = [], False
    for tokens, all_words in brand_token_sets(item):
        hits = await repo.find_brand_products(tokens)
        if hits:
            relaxed = not all_words
            break

    if not hits:
        return _brand_not_found(item)

    by_med: dict[str, list] = {}
    for h in hits:
        by_med.setdefault(h.medicine_id, []).append(h)
    meds = {m.id: m for m in await repo.medicines_by_ids(list(by_med))}
    usable = {mid: ps for mid, ps in by_med.items() if mid in meds}
    if not usable:
        return _brand_not_found(item)

    fitting = {
        mid: ps
        for mid, ps in usable.items()
        if any(_brand_constraints_ok(item, meds[mid], p.brand_name or p.product_name) for p in ps)
    }

    if len(fitting) == 1 and not relaxed:
        mid, ps = next(iter(fitting.items()))
        med = meds[mid]
        pivot = await _pivot([i.base_name for i in med.active_ingredients], repo)
        cands = await repo.medicines_with_ingredient(pivot)
        brand = sorted({p.brand_name or p.product_name for p in ps})[0]
        return await _exact_result(
            item,
            med,
            repo,
            related=related_for(med, cands),
            assumptions=[
                f"'{brand}' was found in the NPPA retail price data; its composition is taken from that record, "
                "not guessed."
            ],
            brand_product_ids={p.id for p in ps},
            message=f"Found brand '{brand}' in the NPPA data: {medicine_label(med)}.",
        )

    # several possibilities, or only a looser match than what was typed
    pool = fitting or usable
    options = []
    for mid, ps in pool.items():
        med = meds[mid]
        brand = sorted({p.brand_name or p.product_name for p in ps})[0]
        options.append(
            OptionOut(
                label=f"{brand}: {medicine_label(med)}",
                query=brand,
                medicine_id=mid,
                detail="Brand found in NPPA retail data",
            )
        )
    options.sort(key=lambda o: o.label)
    msg = (
        f"We found brands similar to '{item.brand_term}' but not an exact match for what you typed. Choose one."
        if relaxed or not fitting
        else "More than one product matches this brand name. Choose the one you mean."
    )
    return _result(item, "ambiguous", msg, options=options[:MAX_OPTIONS])


def _brand_not_found(item: ParsedItem) -> ItemResult:
    brand = (item.brand_term or item.mention).strip().title()
    if item.hint_ingredients:
        names = ", ".join(n.title() for n in item.hint_ingredients)
        number = None
        if item.strengths and len(item.hint_ingredients) == 1:
            number = display_strength(item.strengths[0])
        elif item.bare_numbers and len(item.hint_ingredients) == 1:
            number = f"{item.bare_numbers[0].normalize():f} mg"
        options = []
        if len(item.hint_ingredients) == 1:
            q = f"{item.hint_ingredients[0]} {number}".strip() if number else item.hint_ingredients[0]
            if item.dosage_form:
                q += f" {pretty(item.dosage_form)}"
            detail = "AI suggestion, unverified" + (" (unit assumed to be mg)" if item.bare_numbers and not item.strengths else "")
            options.append(OptionOut(label=f"Search {q}", query=q, detail=detail))
        return _result(
            item,
            "needs_confirmation",
            f"'{brand}' is not in the NPPA brand data, so its composition cannot be confirmed here.",
            options=options,
            ai_hint=AiHintOut(
                ingredients=item.hint_ingredients,
                note=(
                    f"The AI reader guessed that '{brand}' may contain {names}. This is a guess, not database data. "
                    "Check the ingredients on your pack before searching by the generic name."
                ),
            ),
        )
    return _result(
        item,
        "no_match",
        f"'{brand}' was not found as an ingredient or as a brand in the Jan Aushadhi / NPPA data. "
        "Try the generic name with strength and form, for example 'paracetamol 650 mg tablet'.",
    )


# --------------------------------------------------------------------------- selected option


async def _resolve_selected(text: str, medicine_id: str, repo: MedicineRepository) -> ItemResult:
    item = ParsedItem(mention=text)
    meds = await repo.medicines_by_ids([medicine_id])
    if not meds:
        return _result(item, "no_match", "That formulation is no longer available.")
    med = meds[0]
    item.ingredients = [
        QueryIngredient(raw=i.base_name, name=i.base_name, strength=primary_strength(i)) for i in med.active_ingredients
    ]
    item.dosage_form = med.dosage_form
    item.release_type = None if med.release_type == "not_specified" else med.release_type
    pivot = await _pivot([i.base_name for i in med.active_ingredients], repo)
    cands = await repo.medicines_with_ingredient(pivot)
    return await _exact_result(
        item,
        med,
        repo,
        related=related_for(med, cands),
        assumptions=["You chose this exact formulation from the list."],
        brand_tokens=set(clean_name(text).split()),
    )


# --------------------------------------------------------------------------- per-item routing


def _unresolved_result(item: ParsedItem, vocab: Vocabulary) -> ItemResult:
    words = ", ".join(f"'{w}'" for w in item.unresolved)
    hints = []
    for w in item.unresolved:
        hints += vocab.suggest(clean_name(w))
    extra = f" Did you mean {', '.join(dict.fromkeys(hints))}?" if hints else ""
    return _result(
        item,
        "needs_confirmation",
        f"Could not recognise {words} as an ingredient.{extra} Try the ingredient names only, "
        "for example 'paracetamol 650 mg tablet'.",
    )


def _split_result(item: ParsedItem) -> ItemResult:
    names = [i.name for i in item.ingredients if i.name]
    both = " + ".join(names)
    options = [OptionOut(label=f"One combination medicine: {both}", query=both, detail="Add the strength of each")]
    options += [OptionOut(label=f"Just {n.title()}", query=n, detail="Search this medicine alone") for n in names]
    return _result(
        item,
        "needs_confirmation",
        "Is this one combination medicine or separate medicines? Combinations are matched on all "
        "ingredients together; please search them one at a time or use '+' for a combination.",
        options=options,
    )


async def resolve_item(item: ParsedItem, repo: MedicineRepository, vocab: Vocabulary) -> ItemResult:
    if item.brand_term and not item.ingredients:
        return await _resolve_brand(item, repo)
    if item.unresolved:
        return _unresolved_result(item, vocab)
    if item.ambiguous_split:
        return _split_result(item)
    if item.resolved:
        return await _resolve_composition(item, repo)
    return _result(
        item,
        "invalid_input",
        "Could not find a medicine name in that text. Enter a medicine name, for example 'paracetamol 650 mg tablet'.",
    )


# --------------------------------------------------------------------------- entry point


async def recommend(
    query: str,
    medicine_id: str | None,
    repo: MedicineRepository,
    cache: VocabularyCache,
    llm: LLMExtractor | None,
    max_chars: int = 300,
) -> RecommendResponse:
    text = sanitize_query(query)
    vocab, dataset = await cache.get(repo)
    interp = Interpretation(method="rules")

    def respond(results: list[ItemResult]) -> RecommendResponse:
        return RecommendResponse(
            query=text,
            interpretation=interp,
            results=results,
            data_notes=DATA_NOTES,
            disclaimer=DISCLAIMER,
            dataset_version=dataset,
        )

    if not text or len(text) > max_chars or not has_enough_letters(text):
        bad = ParsedItem(mention=text[:max_chars])
        return respond(
            [_result(bad, "invalid_input", "Enter a medicine name, for example 'paracetamol 650 mg tablet'.")]
        )

    if medicine_id:
        return respond([await _resolve_selected(text, medicine_id, repo)])

    # A brand that is in the NPPA data is resolved from its own record, so no text needs to leave the
    # service for an AI reader. Only when that lookup finds nothing does the LLM get a turn.
    first = parse_item(text, vocab)
    if first.brand_term and not first.ingredients and not first.unresolved:
        direct = await _resolve_brand(first, repo)
        if direct.status in {"exact", "ambiguous"}:
            return respond([direct])

    extraction = await extract_items(text, vocab, llm)
    interp = Interpretation(
        method=extraction.method,
        provider=extraction.provider,
        model=extraction.model,
        notes=extraction.notes
        + (
            ["Read with AI. Every name, number and form it returned was re-checked against your text and the database."]
            if extraction.method == "ai"
            else []
        ),
    )
    if extraction.not_medicine or not extraction.items:
        bad = ParsedItem(mention=text)
        return respond([_result(bad, "invalid_input", "That does not look like a medicine. Enter a medicine name.")])

    results = []
    for item in extraction.items:
        results.append(await resolve_item(item, repo, vocab))
    return respond(results)
