"""Cell text cleaning and wrapped-line re-joining (plan §4.1). Raw text is never modified in place."""
from __future__ import annotations

import re
import unicodedata

# A run of >=2 characters each followed by NUL is an interleaved UTF-16 fragment from the PDF text layer.
UTF16_FRAGMENT = re.compile(r"(?:[^\x00]?\x00)+[^\x00\n]?")
MARKERS = re.compile(r"[ÿý]{1,}|þÿ")

_REPL = {"\u00a0": " ", "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
         "\u2026": "...", "\u00b9": "\u20b9", "\uff08": "(", "\uff09": ")"}


def decode_utf16_fragment(s: str) -> str:
    return s.replace("\x00", "")


def clean_cell_text(s: str | None) -> tuple[str, dict]:
    """NFC, NBSP/quote/dash repair, strip NUL fragments + ÿý markers (kept in flags), collapse whitespace.

    Returns (cleaned_text_with_newlines_preserved, flags). Newlines are kept so callers can re-join wraps.
    """
    flags: dict = {}
    if s is None:
        return "", flags
    t = s
    if "\x00" in t:
        frags = [m.group(0) for m in UTF16_FRAGMENT.finditer(t)]
        flags["overflow_fragments"] = [decode_utf16_fragment(f).strip() for f in frags if f.strip("\x00 ")]
        flags["pdf_text_overflow"] = True
        t = t.replace("\x00", "")
    if MARKERS.search(t):
        flags["pdf_text_overflow"] = True
        t = MARKERS.sub("", t)
    t = unicodedata.normalize("NFC", t)
    for a, b in _REPL.items():
        t = t.replace(a, b)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in t.split("\n")]
    return "\n".join(ln for ln in lines if ln), flags


def collapse(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def rejoin_wrapped_lines(lines: list[str], lexicon: frozenset | set | None = None,
                         audit: list | None = None) -> str:
    """Join PDF cell lines, repairing mid-word wraps (plan §4.1 rules 1-6, first match wins)."""
    lex = lexicon or frozenset()
    lines = [ln for ln in (x.strip() for x in lines) if ln]
    if not lines:
        return ""
    out = lines[0]
    for nxt in lines[1:]:
        ma = re.search(r"[A-Za-z]+$", out)
        mb = re.match(r"[A-Za-z]+", nxt)
        a = ma.group(0) if ma else None
        b = mb.group(0) if mb else None
        if out.endswith("-"):
            out, rule = out + nxt, 1
        elif a is None or b is None:
            out, rule = out + " " + nxt, 2
        elif a.lower() in lex and b.lower() in lex:
            out, rule = out + " " + nxt, 3
        elif b[0].islower() and ((a + b).lower() in lex or b.lower() not in lex):
            out, rule = out + nxt, 4
        elif (a + b).lower() in lex:
            out, rule = out + nxt, 5
        else:
            out, rule = out + " " + nxt, 6
        if audit is not None and rule in (4, 5):
            audit.append({"a": a, "b": b, "rule": rule})
    return out


def ascii_fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = s.replace("µ", "u").replace("μ", "u")
    return "".join(c for c in s if not unicodedata.combining(c)).encode("ascii", "ignore").decode("ascii")
