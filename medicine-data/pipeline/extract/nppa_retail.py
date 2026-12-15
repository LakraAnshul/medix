"""Source C — NPPA Retail PDF extractor (plan §3.3). 595 pages, page-checkpointed, geometry mapping."""
from __future__ import annotations

import re

from .. import config
from .pdf_text import extract_page_table

PRICE_RE = re.compile(r"^\s*\d+(\.\d+)?\s*$")
SO_RE = re.compile(r"^\s*\d{2,5}\s*\(?E\)", re.I)
DATE_RE = re.compile(r"^\s*(\d{1,2}[-/]\w{2,3}[-/]\d{2,4}|\d{4}-\d{2}-\d{2})\s*$")


def shape_problems(rec: dict) -> list[str]:
    units = (rec.get("Units") or "").strip()
    price = (rec.get("Retail Prices (Rs.) (Exclusive Local Taxes/GST)") or "").strip()
    so = (rec.get("SO NO") or "").strip()
    out = []
    if units and PRICE_RE.match(units):
        out.append("units_looks_like_price")
    if price and SO_RE.match(price):
        out.append("price_looks_like_so")
    if so and DATE_RE.match(so):
        out.append("so_looks_like_date")
    return out


def make_page_fn(file_sha256: str):
    header = config.RETAIL_HEADER

    def page_fn(doc, k: int):
        page = doc.load_page(k - 1)
        status, h, mapped, pwarn = extract_page_table(page, header)
        if status != "ok":
            return [], [status] + pwarn
        rows, n = [], 0
        for _ri, cells, warns in mapped:
            serial = (cells[0] or "").strip()
            if not serial:
                pwarn.append("continuation_row_unexpected")
                continue
            if not serial.isdigit():
                pwarn.append("non_data_row_skipped")
                continue
            n += 1
            rec = {header[j]: cells[j] for j in range(len(header))}
            w = list(warns)
            shape = shape_problems(rec)
            st = "extracted"
            if shape or "multiple_cells_in_column" in w:
                st = "partial"
                w += ["column_shift_suspected"] + shape
            rows.append({
                "source_code": "nppa_retail", "source_file": config.SOURCES["nppa_retail"]["file"],
                "file_sha256": file_sha256, "source_page": k, "source_row": n, "source_serial": serial,
                "raw_record": rec, "raw_text": None, "extraction_method": "pdf_table", "ocr_confidence": None,
                "extraction_status": st, "extraction_warnings": w, "extracted_at": config.RUN_TS,
            })
        return rows, pwarn

    return page_fn
