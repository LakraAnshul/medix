"""ingest stage: hash/verify sources, extract with checkpoints, assemble intermediates (plan §2.3, §3)."""
from __future__ import annotations

from pathlib import Path

from .. import config, hashing
from ..checkpoint import INTERMEDIATE_COLUMNS, LockHeld, assemble, run_pages, source_lock
from ..io_utils import atomic_write, csv_bytes, read_json, sha256_bytes, to_json_bytes, write_json
from ..log import get_logger

log = get_logger("ingest")

LABELS = {"nppa_ceiling": "NPPA ceiling", "nppa_retail": "NPPA retail", "pharma_sahi_daam": "Pharma Sahi Daam"}


def intermediate_csv(source: str) -> Path:
    return config.INTERMEDIATE / f"{source}_raw.csv"


def _report_path() -> Path:
    return config.REPORTS / "ingestion_report.json"


def _page_fn(source: str, sha: str):
    if source == "nppa_ceiling":
        from ..extract.nppa_ceiling import make_page_fn
    elif source == "nppa_retail":
        from ..extract.nppa_retail import make_page_fn
    else:
        from ..extract.pharma_sahi_daam import make_page_fn
    return make_page_fn(sha)


def ingest_source(source: str, pages: list[int] | None, max_seconds: float | None, force: bool) -> dict:
    import pymupdf

    entry = hashing.register(source)
    sha = entry["sha256"]
    ev = hashing.extractor_version(source)
    path = config.source_path(source)
    rep = {"status": "ok", "manifest_entry": entry, "extractor_version": ev, "file": config.SOURCES[source]["file"]}
    if source == "jan_aushadhi":
        from ..extract.janaushadhi import extract
        with source_lock(source):
            rows = extract(path, sha)
            data = csv_bytes(INTERMEDIATE_COLUMNS, rows)
            out = intermediate_csv(source)
            atomic_write(out, data)
            meta = {"source_code": source, "file_sha256": sha, "extractor_version": ev, "pages_total": None,
                    "pages_ok": None, "pages_failed": [], "rows": len(rows), "csv_sha256": sha256_bytes(data),
                    "assembled_at": config.RUN_TS}
            atomic_write(out.with_name(f"{source}_raw.meta.json"), to_json_bytes(meta))
        from ..checkpoint import write_progress
        write_progress(source, {"source": source, "total_pages": None, "ok": None, "failed": [], "pending": 0})
        rep.update(rows=len(rows), pages_total=None, pages_ok=None, pages_failed=[], pending=0,
                   rows_failed=sum(1 for r in rows if r["extraction_status"] == "failed"))
        log.info("Jan Aushadhi: Extraction complete. Records extracted: %d", len(rows))
        return rep
    doc = pymupdf.open(path)
    try:
        st = run_pages(source, LABELS[source], doc, sha, ev, _page_fn(source, sha), pages, max_seconds, force)
        total = doc.page_count
        extra = {}
        if source == "nppa_ceiling":
            from ..extract.nppa_ceiling import document_date
            extra["document_date"] = document_date(doc)
            extra["document_date_basis"] = "pdf_print_date_footer" if extra["document_date"] else None
        else:
            cd = (doc.metadata or {}).get("creationDate") or ""
            if cd.startswith("D:") and len(cd) >= 10:
                extra["document_date"] = f"{cd[2:6]}-{cd[6:8]}-{cd[8:10]}"
                extra["document_date_basis"] = "pdf_creation_date"
            else:
                extra["document_date"], extra["document_date_basis"] = None, None
        extra["pdf_metadata"] = {k: v for k, v in (doc.metadata or {}).items() if v}
    finally:
        doc.close()
    rep.update(pages_total=total, pages_ok=st["ok"], pages_failed=st["failed"], pending=st["pending"], **extra)
    if st["pending"] > 0:
        rep["status"] = "partial"
        log.info("%s: partial (%d pages pending); resume with the same command", source, st["pending"])
        return rep
    transform = None
    if source == "pharma_sahi_daam":
        from ..extract.pharma_sahi_daam import assign_serials

        def transform(pages_rows):
            rows, gaps = assign_serials(pages_rows)
            return rows, {"serial_gaps": gaps}
    meta = assemble(source, total, sha, ev, intermediate_csv(source), transform=transform)
    rep["rows"] = meta["rows"]
    if "serial_gaps" in meta:
        rep["serial_gaps"] = meta["serial_gaps"]
    # Page-level warnings summary (no per-record flooding).
    from ..checkpoint import read_page
    pw: dict[str, int] = {}
    for k in range(1, total + 1):
        cp = read_page(source, k)
        for w in (cp or {}).get("warnings", []) or []:
            if isinstance(w, str):
                pw[w] = pw.get(w, 0) + 1
    rep["page_warnings"] = pw
    if source == "pharma_sahi_daam":
        from ..extract.pharma_sahi_daam import ocr_quality_summary
        rep["ocr_quality"] = ocr_quality_summary(total)
    log.info("%s: Extraction complete. Records extracted: %d (pages ok %d/%d, failed %d)", source, meta["rows"],
             st["ok"], total, len(st["failed"]))
    return rep


def run(sources: list[str], pages: list[int] | None, max_seconds: float | None, force: bool) -> int:
    rp = _report_path()
    report = read_json(rp) if rp.exists() else {"sources": {}}
    report.setdefault("sources", {})
    code = 0
    for s in sources:
        try:
            rep = ingest_source(s, pages, max_seconds, force)
        except LockHeld as e:
            log.error("%s", e)
            code = max(code, 2)
            continue
        except FileNotFoundError as e:
            log.error("%s: source missing: %s", s, e)
            report["sources"][s] = {"status": "missing"}
            code = max(code, 2)
            continue
        report["sources"][s] = rep
        if rep["status"] == "partial":
            code = 3 if code == 0 else code
    report["environment"] = _environment()
    report["generated_at"] = config.RUN_TS
    write_json(rp, report)
    return code


def _environment() -> dict:
    import sys
    from importlib import metadata
    env = {"python": sys.version.split()[0]}
    for pkg in ("pymupdf", "rapidocr-onnxruntime", "onnxruntime", "opencv-python", "numpy", "pglast", "pytest"):
        try:
            env[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            env[pkg] = None
    try:
        import pglast.parser as pp
        env["pglast_postgresql_version"] = pp.get_postgresql_version()
    except Exception:  # noqa: BLE001
        env["pglast_postgresql_version"] = None
    return env
