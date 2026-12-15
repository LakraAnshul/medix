"""Source B — NPPA Ceiling PDF extractor (plan §3.2). Page-checkpointed, geometry column mapping."""
from __future__ import annotations

import re

from .. import config
from .pdf_text import extract_page_table

PRINT_DATE = re.compile(r"Print Date\s*:-\s*(\d{1,2})/(\d{1,2})/(\d{4})")


def document_date(doc) -> str | None:
    """Footer `Print Date :-d/m/yyyy hh:mm:ss` (day-first) -> ISO date."""
    for i in range(doc.page_count):
        m = PRINT_DATE.search(doc.load_page(i).get_text())
        if m:
            d, mo, y = (int(x) for x in m.groups())
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return None


def make_page_fn(file_sha256: str):
    header = config.CEILING_HEADER

    def page_fn(doc, k: int):
        page = doc.load_page(k - 1)
        status, h, mapped, pwarn = extract_page_table(page, header)
        if status != "ok":
            return [], [status] + pwarn
        rows, n = [], 0
        for _ri, cells, warns in mapped:
            serial = (cells[0] or "").strip()
            if not serial.isdigit():
                pwarn.append("non_data_row_skipped")
                continue
            n += 1
            rec = {header[j]: cells[j] for j in range(len(header))}
            price = (cells[6] or "").replace("\x00", "")
            first = price.split("\n")[0]
            w = list(warns)
            if ")" not in first:
                w.append("price_cell_clipped")
            rows.append({
                "source_code": "nppa_ceiling", "source_file": config.SOURCES["nppa_ceiling"]["file"],
                "file_sha256": file_sha256, "source_page": k, "source_row": n, "source_serial": serial,
                "raw_record": rec, "raw_text": None, "extraction_method": "pdf_table", "ocr_confidence": None,
                "extraction_status": "extracted", "extraction_warnings": w, "extracted_at": config.RUN_TS,
            })
        return rows, pwarn

    return page_fn
