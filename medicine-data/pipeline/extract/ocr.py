"""RapidOCR box cache for the image-only Pharma Sahi Daam PDF (plan §3.4 steps 1-2).

The cache is keyed by the native page-image SHA-256, engine name/version, scale and model hashes,
so it survives extractor-code changes (row segmentation re-runs from cached boxes).
"""
from __future__ import annotations

import hashlib
import json
import time
from functools import lru_cache
from importlib import metadata
from pathlib import Path

from .. import config
from ..io_utils import atomic_write, sha256_bytes, to_json_bytes
from ..log import get_logger

log = get_logger("ocr")

ENGINE = "rapidocr-onnxruntime"


@lru_cache(maxsize=1)
def engine_info() -> dict:
    import rapidocr_onnxruntime as r
    mdir = Path(r.__file__).parent / "models"
    h = hashlib.sha256()
    for p in sorted(mdir.glob("*.onnx")):
        h.update(p.name.encode() + b"\0" + p.read_bytes())
    return {"engine": ENGINE, "engine_version": metadata.version("rapidocr-onnxruntime"),
            "onnxruntime_version": metadata.version("onnxruntime"), "scale": config.OCR_SCALE,
            "model_files_sha256": h.hexdigest()}


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def page_image(doc, pno: int) -> bytes:
    """Native embedded JPEG of a page (exactly one full-page image is required)."""
    page = doc.load_page(pno)
    infos = page.get_image_info(xrefs=True)
    if len(infos) != 1 or not infos[0].get("xref"):
        raise ValueError(f"page {pno + 1}: expected exactly one embedded image, found {len(infos)}")
    return doc.extract_image(infos[0]["xref"])["image"]


def decode(img_bytes: bytes):
    import cv2
    import numpy as np
    return cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)


def run_ocr(img_bytes: bytes) -> list[dict]:
    import cv2
    img = decode(img_bytes)
    s = config.OCR_SCALE
    big = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
    result, _ = _engine()(big)
    boxes = []
    for quad, text, conf in result or []:
        boxes.append({"quad": [[round(float(x) / s, 2), round(float(y) / s, 2)] for x, y in quad],
                      "text": text, "conf": round(float(conf), 4)})
    return boxes


def cache_path(page: int) -> Path:
    return config.OCR_CACHE / f"p{page:02d}.json"


def load_cached(page: int, image_sha256: str) -> dict | None:
    p = cache_path(page)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        log.warning("ocr cache corrupt: %s", p)
        return None
    info = engine_info()
    if data.get("image_sha256") != image_sha256 or any(data.get(k) != v for k, v in info.items()):
        return None
    return data


def ocr_page_cached(doc, pno: int, force: bool = False) -> tuple[dict, bool]:
    """Return (cache_record, was_cache_hit). page numbers are 0-based here."""
    img = page_image(doc, pno)
    isha = sha256_bytes(img)
    if not force:
        hit = load_cached(pno + 1, isha)
        if hit is not None:
            return hit, True
    t0 = time.monotonic()
    boxes = run_ocr(img)
    rec = dict(engine_info(), page=pno + 1, image_sha256=isha, boxes=boxes,
               elapsed_ms=int((time.monotonic() - t0) * 1000))
    atomic_write(cache_path(pno + 1), to_json_bytes(rec, indent=None))
    return rec, False


def warm_cache(pages: list[int] | None = None, max_seconds: float | None = None) -> int:
    """OCR pages (1-based) into the box cache; returns the number of pages still uncached."""
    import pymupdf
    doc = pymupdf.open(config.source_path("pharma_sahi_daam"))
    total = doc.page_count
    pages = pages or list(range(1, total + 1))
    t0 = time.monotonic()
    left = 0
    for i, pg in enumerate(pages, 1):
        if max_seconds is not None and time.monotonic() - t0 >= max_seconds:
            left = len(pages) - i + 1
            break
        t1 = time.monotonic()
        rec, hit = ocr_page_cached(doc, pg - 1)
        log.info("[%d/%d] OCR Pharma Sahi Daam page %d boxes=%d %s (%.1fs)", pg, total, pg, len(rec["boxes"]),
                 "cache" if hit else "ocr", time.monotonic() - t1)
    doc.close()
    return left


if __name__ == "__main__":  # python -m pipeline.extract.ocr 1-62
    import sys
    a, b = (sys.argv[1].split("-") + [None])[:2] if len(sys.argv) > 1 else ("1", "62")
    rng = list(range(int(a), int(b or a) + 1))
    sys.exit(1 if warm_cache(rng) else 0)
