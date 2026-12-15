"""SO-date parsing (plan §4.1). Day-first always; never repairs a malformed date by guessing."""
from __future__ import annotations

import re
from datetime import date

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"], 1)}
MONTHS["sept"] = 9

_PATTERNS = [
    ("ymd", re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")),
    ("dmy_mon", re.compile(r"(?<!\d)(\d{1,2})\s*[-/ ]\s*([A-Za-z]{3,4})\s*[-/ ]\s*(\d{2,4})(?!\d)")),
    ("dmy_num", re.compile(r"(?<!\d)(\d{1,2})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{2,4})(?!\d)")),
]
LOWER_BOUND = date(2000, 1, 1)


def _mk(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_so_date(s: str | None, upper_bound: str | date | None = None) -> dict:
    """-> {dates: [ISO or None...], flags}. Multi-date cells (`a & b`, `a and b`) give several dates."""
    flags: list[str] = []
    if not s or not s.strip():
        return {"dates": [], "flags": ["date_missing"]}
    ub = date.fromisoformat(upper_bound) if isinstance(upper_bound, str) else (upper_bound or date.today())
    t = s.replace("\x00", "").replace("\n", " ")
    t = re.sub(r"\s*-\s*", "-", t)
    found: list[tuple[int, date | None]] = []
    used: list[tuple[int, int]] = []
    for kind, rx in _PATTERNS:
        for m in rx.finditer(t):
            if any(m.start() < b and a < m.end() for a, b in used):
                continue
            used.append((m.start(), m.end()))
            g = m.groups()
            if kind == "ymd":
                d = _mk(int(g[0]), int(g[1]), int(g[2]))
            else:
                yy = g[2]
                if len(yy) == 3:
                    found.append((m.start(), None))
                    flags.append("unparseable_date")
                    continue
                y = int(yy) + 2000 if len(yy) == 2 else int(yy)
                if kind == "dmy_mon":
                    mo = MONTHS.get(g[1].lower()[:4]) or MONTHS.get(g[1].lower()[:3])
                    d = _mk(y, mo, int(g[0])) if mo else None
                else:
                    d = _mk(y, int(g[1]), int(g[0]))
            if d is None or d < LOWER_BOUND or d > ub:
                flags.append("unparseable_date")
                found.append((m.start(), None))
            else:
                found.append((m.start(), d))
    leftover = t
    for a, b in sorted(used, reverse=True):
        leftover = leftover[:a] + " " + leftover[b:]
    if re.search(r"\d", leftover):
        flags.append("unparseable_date")
        if not found:
            found.append((0, None))
    found.sort(key=lambda x: x[0])
    return {"dates": [d.isoformat() if d else None for _, d in found], "flags": sorted(set(flags))}
