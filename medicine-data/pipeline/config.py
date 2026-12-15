"""Static configuration, paths, run timestamp and derived versions (plan §2, §10)."""
from __future__ import annotations

import hashlib
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # medicine-data/
REPO = ROOT.parent                                     # repository root (raw sources live here)

PIPELINE_SEMVER = "1.0.0"
EXTRACTOR_SEMVER = "1.0.0"

# Fixed namespace for every deterministic uuid5 id (plan §5).
NAMESPACE = uuid.UUID("5b0b6a1e-4b1c-4e7e-9a55-7d2f1c0a9e01")

# One timestamp per process; every *_at value written by this run uses it (plan §10).
RUN_TS = os.environ.get("MEDICINE_RUN_TS") or datetime.now(timezone.utc).isoformat(timespec="seconds")


def _root_from_env(name: str, default: Path) -> Path:
    v = os.environ.get(name)
    return Path(v) if v else default


# Roots can be redirected (verify stage rebuilds into separate roots, plan §13.1b).
INTERMEDIATE = _root_from_env("MEDICINE_INTERMEDIATE", ROOT / "intermediate")
CACHE = _root_from_env("MEDICINE_CACHE", INTERMEDIATE / "cache")
PROCESSED = _root_from_env("MEDICINE_PROCESSED", ROOT / "processed")
REPORTS = _root_from_env("MEDICINE_REPORTS", ROOT / "reports")
RAW_MANIFEST = ROOT / "raw" / "source_manifest.json"
LOGS = ROOT / "logs"
VOCAB = ROOT / "pipeline" / "vocab"
# The OCR box cache is engine-keyed, not code-keyed, so the verify rebuild reuses it (plan §13.1b).
OCR_CACHE = ROOT / "intermediate" / "cache" / "psd_ocr"

SOURCE_ORDER = ["jan_aushadhi", "nppa_ceiling", "nppa_retail", "pharma_sahi_daam"]

SOURCES = {
    "jan_aushadhi": {
        "file": "Jan_Aushadhi_Price.csv",
        "source_name": "Jan Aushadhi Product Price List",
        "publisher": "PMBJP (Pharmaceuticals & Medical Devices Bureau of India)",
        "source_type": "structured_csv",
        "default_tax_status": "not_stated",
        "description": "Pradhan Mantri Bhartiya Janaushadhi Pariyojana product catalogue with MRP per pack.",
    },
    "nppa_ceiling": {
        "file": "NPPA_CEILING_PRICE.pdf",
        "source_name": "NPPA All Drugs Ceiling Prices",
        "publisher": "NPPA",
        "source_type": "text_pdf",
        "default_tax_status": "excluding_taxes",
        "description": "NPPA ceiling prices (excluding taxes, per unit) notified under DPCO for NLEM formulations.",
    },
    "nppa_retail": {
        "file": "NPPA_RETAIL_PRICE.pdf",
        "source_name": "NPPA Retail Price Information",
        "publisher": "NPPA",
        "source_type": "text_pdf",
        "default_tax_status": "excluding_local_taxes_gst",
        "description": "NPPA notified retail prices (exclusive of local taxes/GST) as of each SO date; historical notifications, not current market prices.",
    },
    "pharma_sahi_daam": {
        "file": "PHARMA_SAHI_DAAM.pdf",
        "source_name": "NPPA Pharma Sahi Daam (ceiling price listing)",
        "publisher": "NPPA",
        "source_type": "image_pdf",
        "default_tax_status": "excluding_taxes",
        "description": "Image screenshot of the NPPA Pharma Sahi Daam ceiling-price web table (OCR-extracted).",
    },
}

PRICE_TYPE = {
    "jan_aushadhi": "jan_aushadhi_mrp",
    "nppa_ceiling": "nppa_ceiling_price",
    "nppa_retail": "nppa_retail_price",
    "pharma_sahi_daam": "nppa_ceiling_price",
}

CEILING_HEADER = ["SL No", "NLEM Version", "Formulation", "Dosage & Strength", "SO Number", "SO Date",
                  "Ceiling Price (Excluding Taxes) (Rs.)(Per Unit)"]
RETAIL_HEADER = ["S.No", "Medicines", "Formulations", "Manufacturer Name", "Marketing Company", "Units",
                 "Retail Prices (Rs.) (Exclusive Local Taxes/GST)", "SO NO", "SO Date"]
JA_HEADER = ["Sr No", "Drug Code", "Generic Name", "Unit Size", "MRP", "Group Name"]
PSD_COLUMNS = ["S.No.", "Formulation", "Dosage Form & Strength", "Ceiling Price", "SO Number", "SO Date"]

OCR_LOW_CONF = 0.85
OCR_SCALE = 2

# Review reasons: blocking reasons keep a record out of the curated tables (plan §13.2).
BLOCKING_REASONS = {
    "price_unparsed", "no_active_ingredient", "column_shift_suspected", "date_missing",
    "so_unparsed", "date_unparsed", "suspicious_chars_blocking", "combination_pack_unseparated",
    "extraction_failed", "row_missing", "formulation_unparsed",
}

# Every reason code maps to exactly one issue family (plan §13.3).
REASON_FAMILY = {
    # extraction
    "extraction_failed": "extraction", "column_shift_suspected": "extraction", "pdf_text_overflow": "extraction",
    "price_cell_clipped": "extraction", "row_missing": "extraction", "csv_width_mismatch": "extraction",
    "line_rejoined": "extraction",
    # ocr
    "low_confidence": "ocr", "serial_ocr_mismatch": "ocr", "serial_not_detected": "ocr",
    "serial_low_confidence": "ocr", "suspicious_chars": "ocr", "suspicious_chars_blocking": "ocr",
    "spacing_unresolved": "ocr", "row_segmentation_fallback": "ocr", "so_unparsed": "ocr",
    "date_unparsed": "ocr", "ocr_text_reconstructed": "ocr", "dosage_form_from_compact": "ocr",
    # normalization
    "no_active_ingredient": "normalization", "formulation_unparsed": "normalization",
    "combination_pack": "normalization", "combination_pack_unseparated": "normalization",
    "dosage_form_missing": "normalization", "dosage_form_conflict": "normalization",
    "dosage_form_unknown": "normalization", "category_unknown": "normalization",
    "alias_applied": "normalization", "unit_inherited": "normalization", "strength_ratio": "normalization",
    "strength_unparsed": "normalization", "pack_unparsed": "normalization", "implicit_quantity_1": "normalization",
    "psd_only_current_so": "normalization", "psd_only_not_loaded": "normalization",
    "psd_near_match": "normalization", "psd_conflict": "normalization", "within_source_conflict": "normalization",
    "strength_count_mismatch": "normalization", "strength_without_name": "normalization",
    "denominator_distributed": "normalization",
    # price
    "price_unparsed": "price", "zero_mrp": "price", "price_unit_truncated_unresolved": "price",
    "price_unit_completed": "price", "price_unit_unspecified": "price", "price_unit_missing": "price",
    "price_withdrawn": "price", "price_embedded_unit": "price", "conflicting_price": "price",
    # date
    "unparseable_date": "date", "so_date_count_mismatch": "date", "date_missing": "date",
    "so_paren_repaired": "date", "so_garbage_stripped": "date", "so_missing": "date",
    # company
    "company_missing": "company", "company_line_rejoined": "company",
    # duplicate / history
    "exact_duplicate": "duplicate", "probable_duplicate": "duplicate",
    "history_ungroupable_unit_unresolved": "history", "conflicting_so": "history",
}

ISSUE_KEYS = {
    "ocr": "ocr_issues", "normalization": "normalization_issues", "price": "price_parsing_issues",
    "date": "date_parsing_issues", "company": "company_parsing_issues", "extraction": "normalization_issues",
    "duplicate": "normalization_issues", "history": "normalization_issues",
}


def source_path(code: str) -> Path:
    return REPO / SOURCES[code]["file"]


def _lf_bytes(p: Path) -> bytes:
    return p.read_bytes().replace(b"\r\n", b"\n")


def tree_digest(files: list[Path], base: Path) -> str:
    h = hashlib.sha256()
    for p in files:
        h.update(p.relative_to(base).as_posix().encode() + b"\0" + _lf_bytes(p))
    return h.hexdigest()


def pipeline_version(root: Path | None = None) -> str:
    """SEMVER + hash of pipeline/**/*.py and vocab/*.csv, CRLF-normalized (plan §10)."""
    root = root or ROOT
    files = sorted((root / "pipeline").glob("**/*.py")) + sorted((root / "pipeline" / "vocab").glob("*.csv"))
    files = [p for p in files if "__pycache__" not in p.parts]
    return f"{PIPELINE_SEMVER}+{tree_digest(files, root)[:10]}"


def dataset_version(pver: str, source_hashes: dict[str, str]) -> str:
    joined = "|".join(sorted(f"{k}:{v}" for k, v in source_hashes.items()))
    return "p1-" + hashlib.sha256((pver + "|" + joined).encode()).hexdigest()[:12]
