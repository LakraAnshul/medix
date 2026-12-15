"""Active-ingredient normalization and composition parsing (plan §4.1, §4.3, §7).

Deterministic grammar only; anything that cannot be safely separated is flagged for review, never guessed.
"""
from __future__ import annotations

import re
from decimal import Decimal
from functools import lru_cache

from . import vocab
from .release import release_types_in
from .strength import NUM, build_strength, find_strengths
from .text import ascii_fold, collapse
from .units import STRENGTH_KINDS, unit_regex

ELEMENTS = {"sodium", "potassium", "calcium", "magnesium", "zinc", "ferrous", "ferric", "iron", "aluminium",
            "aluminum", "lithium", "copper", "silver", "barium", "cupric", "manganese", "chromium", "selenium"}

FORM_WORDS_RX = re.compile(
    r"\b(tablets?|tabelts|tabs?|capsules?|capulses|caps?|injections?|inection|inj|syrup|oral\s+suspension|"
    r"suspension|oral\s+liquid|oral\s+solution|drops?|cream|ointment|gel|lotion|solution|spray|inhaler|powder|"
    r"sachets?|kit|infusion|vials?|ampoules?|respules?|rotacaps?|lozenges?|pessar(?:y|ies)|suppositor(?:y|ies)|"
    r"granules?|elixir|linctus|shampoo|mouth\s*wash|paste|patch|film\s+coated|sugar\s+coated|coated|uncoated|"
    r"dispersible|chewable|effervescent|bilayered|bilayer|orally\s+disintegrating|mouth\s+dissolving|"
    r"sustained|extended|prolonged|controlled|modified|delayed|immediate|release|relase|enteric|gastro[\s\-]*resistant|"
    r"soft\s+gelatin|hard\s+gelatin|for|oral|topical|eye|ear|nasal|vaginal|rectal|dry|"
    r"ip|i\.p\.|bp|b\.p\.|usp|u\.s\.p\.|nf|ph\.?\s?eur|sr|er|xr|cr|mr|pr|dr|ec|ir|xl)\b", re.I)
SEP_RX = re.compile(r"\s*(?:\+|,|;|&|\band\b|\bwith\b|/)\s*", re.I)
EQ_RX = re.compile(r"\b(?:eq\.?|equiv\.?|equivalent)\s*(?:to|of)?\b\.?", re.I)
INACTIVE_PREFIX = re.compile(r"^\s*(colou?rs?|preservatives?|praservatives?|flavou?rs?|excipients?|antioxidants?|"
                             r"stabili[sz]ers?|base|vehicle|buffer|sweeteners?)\s*[:\-]", re.I)
LEAD_IN = re.compile(r"each\s+(?P<what>[^:]*?)\s*contains?\s*[:\-]*", re.I)
QS = re.compile(r"\bq\.?\s*s\.?(?=\W|$)", re.I)


@lru_cache(maxsize=1)
def _aliases() -> dict[str, dict]:
    return {r["alias"].lower(): r for r in vocab.rows("ingredient_aliases")}


@lru_cache(maxsize=1)
def _salts() -> list[str]:
    return sorted(vocab.column_set("salt_descriptors", "descriptor"), key=len, reverse=True)


@lru_cache(maxsize=1)
def _protected() -> frozenset:
    return vocab.column_set("protected_names", "name")


@lru_cache(maxsize=1)
def _excipients() -> frozenset:
    return vocab.column_set("excipients", "name")


def clean_ingredient_text(s: str) -> str:
    t = ascii_fold(s or "").lower()
    t = re.sub(r"[()\[\]{}]", " ", t)
    t = re.sub(r"\b(ip|i\.p\.?|bp|b\.p\.?|usp|u\.s\.p\.?|ph\.?\s?eur\.?|nf)(?=\W|$)", " ", t)
    t = re.sub(r"[^a-z0-9\-' ]+", " ", t)
    t = re.sub(r"(?<![a-z0-9])-|-(?![a-z0-9])", " ", t)
    t = re.sub(r"\b(each|contains?|as|eq|equivalent|to|of|the|in|form|base|having)\s*$", "", t.strip())
    t = re.sub(r"^\s*(each|contains?|and|with|of|plus)\b", "", t.strip())
    return collapse(t)


def normalize_ingredient(s: str | None, lexicon: frozenset | set | None = None) -> dict:
    """-> {ingredient_name, normalized_ingredient_name, base_ingredient_name, salt_form, alias_applied}."""
    display = collapse((s or "").replace("\n", " "))
    t = clean_ingredient_text(display)
    aliases = _aliases()
    applied: list[str] = []
    salt_form = None
    if t in aliases:
        a = aliases[t]
        applied.append(t)
        if a["alias_type"] == "salt_form":
            salt_form = next((w for w in t.split() if w in _salts()), None)
        t = a["normalized_ingredient_name"]
    else:
        toks = t.split()
        out = []
        for tok in toks:
            if tok in aliases and " " not in tok:
                applied.append(tok)
                out.append(aliases[tok]["normalized_ingredient_name"])
            else:
                out.append(tok)
        t = " ".join(out)
        for alias, a in aliases.items():  # multi-word alias that equals the trailing phrase (e.g. "x potassium clavulanate")
            if " " in alias and (t == alias):
                applied.append(alias)
                t = a["normalized_ingredient_name"]
    normalized = t
    base = normalized
    if salt_form is None and normalized not in _protected():
        words = normalized.split()
        stripped: list[str] = []
        while len(words) > 1 and words[-1] in _salts():
            rem = " ".join(words[:-1])
            if len(rem) < 4 or rem in ELEMENTS or rem in _protected() or " ".join(words) in _protected():
                break
            if lexicon is not None and rem not in lexicon:
                break
            stripped.insert(0, words[-1])
            words = words[:-1]
        if stripped:
            base = " ".join(words)
            salt_form = " ".join(stripped)
    return {"ingredient_name": display, "normalized_ingredient_name": normalized, "base_ingredient_name": base,
            "salt_form": salt_form, "alias_applied": applied}


EXCIPIENT_TOKENS = {"colour", "color", "colours", "colors", "lake", "carmine", "preservative", "preservatives",
                    "praservative", "flavour", "flavor", "flavoured", "excipient", "excipients", "qs", "sweetener"}


def is_excipient(name_norm: str, raw: str) -> bool:
    if INACTIVE_PREFIX.match(raw or "") or QS.search(raw or ""):
        return True
    if set(name_norm.split()) & EXCIPIENT_TOKENS or "oxide of iron" in name_norm or "iron oxide" in name_norm:
        return True
    return name_norm in _excipients()


# ----------------------------------------------------------------------------------------------------------
# Composition parsing
# ----------------------------------------------------------------------------------------------------------

_CONNECTORS = re.compile(r"\b(as|in|form|each|of|a|an|the|base)\b", re.I)


def _drop_descriptive_parens(t: str) -> str:
    def repl(m):
        inner = FORM_WORDS_RX.sub(" ", m.group(1))
        inner = _CONNECTORS.sub(" ", inner)
        return " " if not re.search(r"[A-Za-z0-9]", inner) else m.group(0)
    return re.sub(r"\(([^()]*)\)", repl, t)


def _strip_name(seg: str) -> str:
    t = _drop_descriptive_parens(seg)
    t = re.sub(r"\(\s*\)", " ", t)
    t = FORM_WORDS_RX.sub(" ", t)
    t = re.sub(r"\b(each|contains?|having|per|w/w|w/v|v/v)\b", " ", t, flags=re.I)
    t = re.sub(r"\b(in|as)\s+\w*releas\w*(\s+form)?\b|\b\w*releas\w*\b", " ", t, flags=re.I)
    t = re.sub(r"^\s*[\d.,]+\s+(?=[A-Za-z])", " ", t)
    t = re.sub(r"^[\s+,;&:\-./)(]+|[\s+,;&:\-./(]+$", "", collapse(t))
    t = re.sub(r"^(and|with|plus)\b\s*", "", t, flags=re.I)
    t = re.sub(r"\s*\b(and|with|plus|of|as|in)$", "", t, flags=re.I)
    t = re.sub(r"[()]+$", "", t).strip()
    # unbalanced trailing/leading parens
    if t.count("(") > t.count(")"):
        t = t.replace("(", " ")
    if t.count(")") > t.count("("):
        t = t.replace(")", " ")
    return collapse(t)


def _split_names(t: str) -> list[str]:
    parts = [p for p in SEP_RX.split(t) if p and p.strip()]
    return [collapse(p) for p in parts if re.search(r"[A-Za-z]{2,}", p)]


SLASH_LIST = None


def _slash_list_re():
    global SLASH_LIST
    if SLASH_LIST is None:
        U = unit_regex(STRENGTH_KINDS)
        SLASH_LIST = re.compile(rf"\(?\s*((?:{NUM})(?:\s*/\s*(?:{NUM}))+)\s*(?P<u>{U})\s*\)?", re.I)
    return SLASH_LIST


def _component(name_raw: str, st: dict | None, order: int, raw_text: str, lexicon, release: str | None = None,
               equivalent_of: str | None = None) -> dict:
    prefixed = INACTIVE_PREFIX.match(name_raw or "")
    clean_name = name_raw[prefixed.end():] if prefixed else name_raw
    ni = normalize_ingredient(clean_name, lexicon)
    active = not (prefixed or is_excipient(ni["normalized_ingredient_name"], name_raw))
    st = st or {}
    return {"component_order": order, "raw_ingredient_text": collapse(raw_text), **ni,
            "is_active": active, "strength_value": st.get("strength_value"),
            "strength_value_max": st.get("strength_value_max"), "strength_unit": st.get("strength_unit"),
            "strength_basis": st.get("strength_basis") or "unspecified",
            "denominator_value": st.get("denominator_value"), "denominator_unit": st.get("denominator_unit"),
            "concentration_value": st.get("concentration_value"), "concentration_unit": st.get("concentration_unit"),
            "raw_strength": st.get("raw_strength"), "release_type": release or "not_specified",
            "equivalent_of": equivalent_of}


def parse_free_composition(text: str, lexicon=None) -> dict:
    """Generic grammar for JA names and retail Formulations cells."""
    flags: list[str] = []
    t = collapse((text or "").replace("\n", " "))
    lead_denominator = None
    lead_form = None
    m = LEAD_IN.search(t)
    if m:
        what = m.group("what")
        lead_form = what
        dm = re.search(rf"({NUM})\s*(ml|g|gm|gram)\b", what, re.I)
        if dm:
            lead_denominator = (Decimal(dm.group(1)), "ml" if dm.group(2).lower() == "ml" else "mg",
                                Decimal(1000) if dm.group(2).lower() in ("g", "gm", "gram") else Decimal(1))
        t = t[:m.start()] + " " + t[m.end():]
    if re.search(r"combi\s*-?\s*kit|combi\s*pack|kit\s+contains|\(\s*a\s*\)\s*\d+", t, re.I):
        flags.append("combination_pack")
    # Slash lists: "(30/15/500 Mg)" -> strengths distributed over the names in order.
    sl = _slash_list_re().search(t)
    comps: list[dict] = []
    if sl and not re.search(r"/\s*(\d+(\.\d+)?)?\s*(ml|g|gm)\b", sl.group(0), re.I):
        values = [v.strip() for v in sl.group(1).split("/")]
        names_text = _strip_name(t[:sl.start()])
        names = _split_names(names_text)
        if len(names) == len(values):
            for i, (n, v) in enumerate(zip(names, values), 1):
                st = build_strength(v, None, sl.group("u"), None, None, None, f"{v} {sl.group('u')}")
                comps.append(_component(n, st, i, f"{n} {v} {sl.group('u')}", lexicon,
                                        _release_of(n)))
            return _finish(comps, flags, t, lead_form)
        flags.append("strength_count_mismatch")
    spans = find_strengths(t)
    if not spans:
        names = _split_names(_strip_name(t))
        for i, n in enumerate(names, 1):
            comps.append(_component(n, None, i, n, lexicon, _release_of(n)))
        if re.search(r"(?<![A-Za-z\-])\d", t) and names:
            flags.append("strength_unparsed")
        return _finish(comps, flags, t, lead_form)
    prev_end = 0
    pending_eq: dict | None = None
    order = 0
    for idx, (a, b, st) in enumerate(spans):
        seg = t[prev_end:a]
        nxt_start = spans[idx + 1][0] if idx + 1 < len(spans) else len(t)
        after = t[b:nxt_start]
        rel_txt = after.split(",")[0] if "," in after else after
        rel_txt = re.match(r"\s*(\([^)]*\))?", rel_txt).group(0) if rel_txt.strip().startswith("(") else \
            re.split(r"(?<=[a-z])\s+(?=[A-Z])", rel_txt)[0]
        release = _release_of(re.sub(r"^\s*\([^)]*\)", "", seg) + " " + rel_txt)
        prev_end = b
        # A parenthetical right after the previous strength describes that component, not this one.
        if idx > 0:
            seg = re.sub(r"^[\s,;&+]*\([^()]*\)", " ", seg)
        eq_m = EQ_RX.search(seg)
        equivalent_of = None
        if eq_m:
            before, name_part = seg[:eq_m.start()], seg[eq_m.end():]
            if _strip_name(before):
                equivalent_of = collapse(_strip_name(before))
            elif comps:
                # "X 47.5 mg eq. to Y 50 mg": the previous component is the declared salt form of this one.
                prevc = comps.pop()
                order -= 1
                equivalent_of = collapse(f"{prevc['ingredient_name']} {prevc.get('raw_strength') or ''}")
            seg = name_part
        name_text = _strip_name(seg)
        names = _split_names(name_text) if name_text else []
        if not names:
            if comps and st.get("strength_value") is not None and comps[-1]["strength_value"] is None:
                # "Name (30mg)" with the strength after the parenthesis already consumed into the name
                c = comps[-1]
                comps[-1] = _component(c["ingredient_name"], st, c["component_order"], c["raw_ingredient_text"] + " " +
                                       (st.get("raw_strength") or ""), lexicon, release, c["equivalent_of"])
            else:
                flags.append("strength_without_name")
            continue
        for n in names[:-1]:
            order += 1
            comps.append(_component(n, None, order, n, lexicon, release))
            flags.append("strength_count_mismatch")
        order += 1
        comps.append(_component(names[-1], st, order, f"{names[-1]} {st.get('raw_strength') or ''}", lexicon,
                                release, equivalent_of))
    tail = t[prev_end:]
    tail_names = [n for n in _split_names(_strip_name(tail))
                  if is_excipient(clean_ingredient_text(n), n) or QS.search(tail)]
    for n in tail_names:
        order += 1
        comps.append(_component(n, None, order, n, lexicon))
    # Distribute a single stated denominator (lead-in "Each 5 ml contains" or one "per 5ml") to mass components.
    denoms = {(c["denominator_value"], c["denominator_unit"]) for c in comps if c["denominator_unit"] == "ml"}
    dist = None
    if lead_denominator:
        dist = lead_denominator
    elif len(denoms) == 1:
        dv, du = next(iter(denoms))
        dist = (dv, du, Decimal(1))
    if dist:
        for i, c in enumerate(comps):
            if c["is_active"] and c["denominator_unit"] is None and c["strength_unit"] in ("mg", "iu", "unit") and \
                    c["strength_value"] is not None:
                dv = dist[0] * dist[2]
                st = {k: c[k] for k in ("strength_value", "strength_value_max", "strength_unit", "raw_strength")}
                st.update(denominator_value=dv, denominator_unit=dist[1],
                          strength_basis="per_volume" if dist[1] == "ml" else "per_mass",
                          concentration_value=(c["strength_value"] / dv).quantize(Decimal("0.000001")).normalize(),
                          concentration_unit=f"{c['strength_unit']}/{dist[1]}")
                comps[i].update(st)
        if lead_denominator is None and any(c["denominator_unit"] for c in comps):
            flags.append("denominator_distributed")
    return _finish(comps, flags, t, lead_form)


def _release_of(s: str) -> str | None:
    r = release_types_in(s)
    if not r:
        return None
    return r[0] if len(r) == 1 else "mixed_release"


def _finish(comps: list[dict], flags: list[str], text: str, lead_form: str | None) -> dict:
    for i, c in enumerate(comps, 1):
        c["component_order"] = i
    active = [c for c in comps if c["is_active"]]
    if not active:
        flags.append("no_active_ingredient")
    return {"components": comps, "flags": sorted(set(flags)), "lead_form": lead_form}


# ---------- ceiling / PSD: Formulation + Dosage & Strength with (A)/(B) letters ----------

LETTER = re.compile(r"\(\s*([A-E])\s*\)")


def parse_ceiling_composition(formulation: str, dosage_strength: str, lexicon=None) -> dict:
    flags: list[str] = []
    F = collapse((formulation or "").replace("\n", " "))
    D = collapse((dosage_strength or "").replace("\n", " "))
    comps: list[dict] = []
    if LETTER.search(F) and LETTER.search(D):
        fparts = _letter_parts(F)
        dparts = _letter_parts(D)
        if re.search(r"\d+\s*tablet|\d+\s*capsule|combi", D, re.I):
            flags.append("combination_pack")
        # units: a value without unit inherits the next stated unit
        dstr: dict[str, list[dict]] = {}
        pending_unit = None
        for letter, txt in reversed(dparts):
            sts = [s for _a, _b, s in find_strengths(txt)]
            if not sts:
                vm = re.search(rf"({NUM})\s*$", txt) or re.search(rf"({NUM})", txt)
                if vm and pending_unit:
                    st = build_strength(vm.group(1), None, pending_unit, None, None, None, vm.group(1))
                    st["warnings"].append("unit_inherited")
                    flags.append("unit_inherited")
                    sts = [st]
            else:
                pending_unit = _raw_unit(txt)
            dstr[letter] = sts
        order = 0
        for letter, name_txt in fparts:
            sts = dstr.get(letter, [])
            names = [n for n in re.split(r"\s*(?:\+|-(?=[A-Za-z]{3}))\s*", _strip_name(name_txt)) if n] \
                if len(sts) > 1 else [_strip_name(name_txt)]
            if len(sts) > 1 and len(names) != len(sts):
                names = [_strip_name(name_txt)]
                flags.append("strength_count_mismatch")
            for i, n in enumerate(names):
                order += 1
                st = sts[i] if i < len(sts) else None
                if st is None:
                    flags.append("strength_unparsed")
                comps.append(_component(n, st, order, f"{n} ({letter}) {st.get('raw_strength') if st else ''}",
                                        lexicon, _release_of(D)))
        if not comps:
            flags.append("formulation_unparsed")
        return _finish(comps, flags, D, None)
    names = [LETTER.sub(" ", n).strip() for n in re.split(r"\s*\+\s*", F) if n.strip()]
    names = [n for n in names if n]
    sts = [s for _a, _b, s in find_strengths(D)]
    rel = _release_of(D) or _release_of(F)
    sl = _slash_list_re().search(D)
    if len(names) > 1 and sl and not re.search(r"/\s*(\d+(\.\d+)?)?\s*(ml|g|gm)\b", sl.group(0), re.I):
        values = [v.strip() for v in sl.group(1).split("/")]
        if len(values) == len(names):
            for i, (n, v) in enumerate(zip(names, values), 1):
                st = build_strength(v, None, sl.group("u"), None, None, None, f"{v} {sl.group('u')}")
                comps.append(_component(_strip_name(n) or n, st, i, f"{n} {v} {sl.group('u')}", lexicon, rel))
            return _finish(comps, flags, D, None)
    if len(names) == len(sts):
        for i, (n, st) in enumerate(zip(names, sts), 1):
            comps.append(_component(_strip_name(n) or n, st, i, f"{n} {st.get('raw_strength')}", lexicon, rel))
    elif len(names) == 1:
        st = sts[0] if sts else None
        if not sts and re.search(r"\d", D):
            flags.append("strength_unparsed")
        if len(sts) > 1:
            flags.append("strength_count_mismatch")
        comps.append(_component(_strip_name(names[0]) or names[0], st, 1, f"{names[0]} {D}", lexicon, rel))
    else:
        flags.append("strength_count_mismatch")
        for i, n in enumerate(names, 1):
            comps.append(_component(_strip_name(n) or n, None, i, n, lexicon, rel))
    return _finish(comps, flags, D, None)


def _letter_parts(s: str) -> list[tuple[str, str]]:
    """'Abacavir (A)+Lamivudine (B)' -> [('A','Abacavir'), ('B','Lamivudine')] (text before each letter)."""
    out = []
    prev = 0
    for m in LETTER.finditer(s):
        seg = s[prev:m.start()]
        seg = re.sub(r"^[\s+,&]+", "", seg)
        out.append((m.group(1), seg))
        prev = m.end()
    return out


def _raw_unit(txt: str) -> str | None:
    m = re.search(rf"{NUM}\s*({unit_regex(STRENGTH_KINDS)})", txt, re.I)
    return m.group(1) if m else None
