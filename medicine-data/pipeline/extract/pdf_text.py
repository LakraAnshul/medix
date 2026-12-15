"""Shared text-PDF table helpers: header detection and geometry-based column mapping (plan §3.1a)."""
from __future__ import annotations

import re


class HeaderNotFound(Exception):
    pass


def _key(s: str | None) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def find_header_row(rows: list[list[str | None]], expected: list[str]) -> int:
    """Index of the first row whose non-empty cells, de-spaced+lowercased, equal `expected`."""
    want = [_key(e) for e in expected]
    for i, row in enumerate(rows):
        if [_key(c) for c in row if c not in (None, "")] == want:
            return i
    raise HeaderNotFound


def column_ranges(table, h: int) -> list[tuple[float, float]]:
    """x0/x1 of the non-None, non-empty header cells of row h; one range per logical column."""
    texts = table.extract()[h]
    out = []
    for bbox, txt in zip(table.rows[h].cells, texts):
        if bbox is None or txt in (None, ""):
            continue
        out.append((bbox[0], bbox[2]))
    return out


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def map_row(cells, texts, ranges) -> tuple[list[str | None], list[str]]:
    """Assign each non-empty cell to the logical column with the largest horizontal overlap."""
    out: list[str | None] = [None] * len(ranges)
    warnings: list[str] = []
    for bbox, txt in zip(cells, texts):
        if bbox is None or txt in (None, ""):
            continue
        best, best_ov = None, 0.0
        for j, (x0, x1) in enumerate(ranges):
            ov = _overlap(bbox[0], bbox[2], x0, x1)
            if ov > best_ov:
                best, best_ov = j, ov
        if best is None:
            warnings.append("cell_outside_columns")
            continue
        if out[best] is not None:
            warnings.append("multiple_cells_in_column")
            out[best] = out[best] + "\n" + txt
        else:
            out[best] = txt
    return out, warnings


def extract_page_table(page, expected: list[str]):
    """Return (status, header_index, mapped_rows[(row_index, cells, warnings)], page_warnings)."""
    tabs = page.find_tables()
    tables = list(tabs.tables)
    if not tables:
        return "no_table", None, [], []
    page_warnings = []
    if len(tables) != 1:
        page_warnings.append(f"tables_found_{len(tables)}")
    table = tables[0]
    rows = table.extract()
    try:
        h = find_header_row(rows, expected)
    except HeaderNotFound:
        return "header_mismatch", None, [], page_warnings
    ranges = column_ranges(table, h)
    mapped = []
    for i in range(h + 1, len(rows)):
        cells, warns = map_row(table.rows[i].cells, rows[i], ranges)
        if all(c in (None, "") for c in cells):
            continue
        mapped.append((i, cells, warns))
    return "ok", h, mapped, page_warnings
