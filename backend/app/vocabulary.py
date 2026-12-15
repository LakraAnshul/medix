"""Ingredient vocabulary: resolves a typed name to a canonical `base_ingredient_name` in the database.

Resolution is deterministic and conservative (no fuzzy "looks similar" merging between different
medicines):

  1. exact match on the database base name
  2. curated alias (database `ingredient_aliases` + a few built-in INN/BAN pairs)
  3. salt / qualifier words stripped ("metformin hydrochloride" -> "metformin")
  4. a single-character-class typo correction, accepted only when exactly ONE vocabulary name is
     that close (edit distance <= 1, or <= 2 for names of 9+ letters, same first letter)

Anything else stays unresolved; it may still be a brand name (looked up separately).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

SALT_WORDS = {
    "hydrochloride", "hcl", "hydrobromide", "sodium", "potassium", "calcium", "magnesium",
    "maleate", "besylate", "besilate", "tartrate", "succinate", "phosphate", "sulphate", "sulfate",
    "acetate", "mesylate", "citrate", "fumarate", "bromide", "nitrate", "dihydrate", "trihydrate",
    "monohydrate", "anhydrous", "ip", "bp", "usp", "nf",
}

# Spelling/INN/BAN variants that are the same substance. Applied only if the target exists in the DB.
BUILTIN_ALIASES = {
    "acetaminophen": "paracetamol",
    "paracetamole": "paracetamol",
    "amoxycillin": "amoxicillin",
    "amoxycilline": "amoxicillin",
    "cetrizine": "cetirizine",
    "cetirizin": "cetirizine",
    "clavulanate": "clavulanic acid",
    "clavulanate potassium": "clavulanic acid",
    "potassium clavulanate": "clavulanic acid",
    "diluted potassium clavulanate": "clavulanic acid",
    "aciclovir": "acyclovir",
    "glimeperide": "glimepiride",
    "glimipride": "glimepiride",
    "flurouracil": "fluorouracil",
}

# Same substance under two national names. Both directions are tried; the one that exists in the
# database wins (an exact database name always takes precedence over an alias).
_SYNONYM_PAIRS = [
    ("lignocaine", "lidocaine"),
    ("salbutamol", "albuterol"),
    ("adrenaline", "epinephrine"),
    ("frusemide", "furosemide"),
    ("rifampicin", "rifampin"),
    ("paracetamol", "acetaminophen"),
    ("noradrenaline", "norepinephrine"),
    ("glibenclamide", "glyburide"),
]
for _a, _b in _SYNONYM_PAIRS:
    BUILTIN_ALIASES.setdefault(_a, _b)
    BUILTIN_ALIASES.setdefault(_b, _a)

_CLEAN = re.compile(r"[^a-z0-9 \-]")


def clean_name(raw: str) -> str:
    s = raw.lower().replace("-", " ")
    s = _CLEAN.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def edit_distance(a: str, b: str) -> int:
    """Optimal-string-alignment distance (insert / delete / substitute / adjacent transposition)."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > 3:
        return abs(la - lb)
    prev2 = None
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        prev2, prev = prev, cur
    return prev[lb]


@dataclass
class Resolution:
    name: str | None
    method: str  # exact | alias | salt_stripped | spelling | none
    suggestions: list[str] = field(default_factory=list)


class Vocabulary:
    def __init__(self, bases: set[str], aliases: dict[str, str] | None = None):
        self.bases = {clean_name(b) for b in bases if b}
        merged = dict(BUILTIN_ALIASES)
        for k, v in (aliases or {}).items():
            merged[clean_name(k)] = clean_name(v)
        # keep only aliases whose target is a real database ingredient
        self.aliases = {clean_name(k): v for k, v in merged.items() if clean_name(v) in self.bases}
        self._by_initial: dict[str, list[str]] = {}
        for b in self.bases:
            self._by_initial.setdefault(b[:1], []).append(b)

    def _lookup(self, n: str) -> tuple[str | None, str]:
        if n in self.bases:
            return n, "exact"
        if n in self.aliases:
            return self.aliases[n], "alias"
        return None, "none"

    def resolve(self, raw: str) -> Resolution:
        n = clean_name(raw)
        if not n:
            return Resolution(None, "none")
        found, how = self._lookup(n)
        if found:
            return Resolution(found, how)

        words = n.split()
        stripped = list(words)
        while stripped and stripped[-1] in SALT_WORDS:
            stripped.pop()
        while stripped and stripped[0] in SALT_WORDS and len(stripped) > 1:
            stripped.pop(0)
        if stripped and stripped != words:
            found, _ = self._lookup(" ".join(stripped))
            if found:
                return Resolution(found, "salt_stripped")

        core = " ".join(stripped) if stripped else n
        corrected = self._spelling(core)
        if corrected:
            return Resolution(corrected, "spelling")
        return Resolution(None, "none", self.suggest(core))

    def _candidates(self, n: str) -> list[tuple[int, str]]:
        max_d = 1 if len(n) < 9 else 2
        out = []
        for cand in self._by_initial.get(n[:1], []):
            if abs(len(cand) - len(n)) > max_d:
                continue
            d = edit_distance(n, cand)
            if d <= max_d:
                out.append((d, cand))
        return sorted(out)

    def _spelling(self, n: str) -> str | None:
        if len(n) < 5 or " " in n:
            return None
        cands = self._candidates(n)
        if len(cands) == 1 or (len(cands) > 1 and cands[0][0] < cands[1][0]):
            return cands[0][1]
        return None

    def suggest(self, n: str, limit: int = 3) -> list[str]:
        if len(n) < 4 or " " in n:
            return []
        out = []
        for cand in self.bases:
            if abs(len(cand) - len(n)) > 3:
                continue
            d = edit_distance(n, cand)
            if d <= 3 and d < max(len(n), len(cand)) / 2:
                out.append((d, cand))
        return [c for _, c in sorted(out)[:limit]]

    def partial(self, phrase: str) -> tuple[list[Resolution], list[str]]:
        """Known ingredients found inside a phrase, plus the words that were not understood.

        Only exact / alias / salt-stripped hits count (no spelling guesses inside a longer phrase).
        """
        words = clean_name(phrase).split()
        found: list[Resolution] = []
        unknown: list[str] = []
        i = 0
        while i < len(words):
            for j in range(len(words), i, -1):
                r = self.resolve(" ".join(words[i:j]))
                if r.name and r.method in {"exact", "alias", "salt_stripped"}:
                    found.append(r)
                    i = j
                    break
            else:
                unknown.append(words[i])
                i += 1
        return found, unknown

    def segment(self, phrase: str) -> list[Resolution] | None:
        """Split 'paracetamol caffeine' into known ingredients (longest match first), or None."""
        words = clean_name(phrase).split()
        if not words:
            return None

        def rec(i: int) -> list[Resolution] | None:
            if i == len(words):
                return []
            for j in range(len(words), i, -1):
                piece = " ".join(words[i:j])
                r = self.resolve(piece)
                if r.name and r.method in {"exact", "alias", "salt_stripped"}:
                    rest = rec(j)
                    if rest is not None:
                        return [r, *rest]
            return None

        return rec(0)
