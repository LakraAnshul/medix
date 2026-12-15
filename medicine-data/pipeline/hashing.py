"""Raw-source hashing and the append-only raw manifest (plan §2.1), plus extractor versions (plan §3.5)."""
from __future__ import annotations

import hashlib
from pathlib import Path

from . import config
from .io_utils import read_json, sha256_file, write_json
from .log import get_logger

log = get_logger("hashing")

_EXTRACTOR_FILES = {
    "jan_aushadhi": ["janaushadhi.py"],
    "nppa_ceiling": ["nppa_ceiling.py", "pdf_text.py"],
    "nppa_retail": ["nppa_retail.py", "pdf_text.py"],
    "pharma_sahi_daam": ["pharma_sahi_daam.py", "ocr.py"],
}


def extractor_version(source: str) -> str:
    base = config.ROOT / "pipeline"
    files = [base / "extract" / f for f in _EXTRACTOR_FILES[source]] + [base / "checkpoint.py"]
    h = hashlib.sha256()
    for p in files:
        h.update(p.name.encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n"))
    v = f"{config.EXTRACTOR_SEMVER}+{h.hexdigest()[:10]}"
    if source != "jan_aushadhi":
        import pymupdf
        v += f"+pymupdf{pymupdf.VersionBind}"
    if source == "pharma_sahi_daam":
        from .extract.ocr import engine_info
        v += f"+rapidocr{engine_info()['engine_version']}+scale{config.OCR_SCALE}"
    return v


def observe(source: str) -> dict:
    p = config.source_path(source)
    if not p.exists():
        raise FileNotFoundError(p)
    page_count = None
    if p.suffix.lower() == ".pdf":
        import pymupdf
        with pymupdf.open(p) as d:
            page_count = d.page_count
    return {"path": config.SOURCES[source]["file"], "sha256": sha256_file(p), "size": p.stat().st_size,
            "page_count": page_count}


def load_manifest() -> dict:
    if config.RAW_MANIFEST.exists():
        return read_json(config.RAW_MANIFEST)
    return {"sources": {}}


def current_entry(manifest: dict, source: str) -> dict | None:
    for v in manifest.get("sources", {}).get(source, {}).get("versions", []):
        if v.get("current"):
            return v
    return None


def register(source: str) -> dict:
    """Hash the file; append a new current version if it changed (never rewrite old entries)."""
    obs = observe(source)
    m = load_manifest()
    cur = current_entry(m, source)
    if cur and cur["sha256"] == obs["sha256"]:
        return cur
    entry = {"sha256": obs["sha256"], "size": obs["size"], "page_count": obs["page_count"],
             "first_seen_at": config.RUN_TS, "current": True}
    s = m.setdefault("sources", {}).setdefault(source, {"path": obs["path"], "versions": []})
    if cur:
        log.warning("%s: source hash changed (%s -> %s); new dataset version", source, cur["sha256"][:12],
                    obs["sha256"][:12])
        for v in s["versions"]:
            v["current"] = False
    s["versions"].append(entry)
    write_json(config.RAW_MANIFEST, m)
    return entry


def rehash_all() -> dict[str, str]:
    return {s: sha256_file(config.source_path(s)) for s in config.SOURCE_ORDER}
