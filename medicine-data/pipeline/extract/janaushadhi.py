"""Source A — Jan Aushadhi CSV extractor (plan §3.1). Raw strings kept verbatim."""
from __future__ import annotations

import csv
from pathlib import Path

from .. import config


class HeaderMismatch(Exception):
    pass


def extract(path: Path, file_sha256: str) -> list[dict]:
    rows = []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        rdr = csv.reader(f)
        header = next(rdr)
        if header != config.JA_HEADER:
            raise HeaderMismatch(f"Jan Aushadhi header mismatch: {header!r}")
        for i, cells in enumerate(rdr, 1):
            status, warns = "extracted", []
            if len(cells) != len(header):
                status, warns = "failed", ["csv_width_mismatch"]
            rec = {h: (cells[j] if j < len(cells) else None) for j, h in enumerate(header)}
            rows.append({
                "source_code": "jan_aushadhi", "source_file": config.SOURCES["jan_aushadhi"]["file"],
                "file_sha256": file_sha256, "source_page": None, "source_row": i,
                "source_serial": cells[0] if cells else None, "raw_record": rec, "raw_text": None,
                "extraction_method": "csv", "ocr_confidence": None, "extraction_status": status,
                "extraction_warnings": warns, "extracted_at": config.RUN_TS,
            })
    return rows
