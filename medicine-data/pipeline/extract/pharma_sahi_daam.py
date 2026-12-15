"""Source D — Pharma Sahi Daam OCR extractor (plan §3.4).

Per page: cached RapidOCR boxes -> header column bands -> grid-line row bands (SO-anchor fallback) ->
cells. Serial numbers are assigned across pages at assembly time (step 6), never renumbered after a gap.
"""
from __future__ import annotations

import json
import re

from .. import config
from .ocr import decode, ocr_page_cached, page_image

COLS = config.PSD_COLUMNS
DEFAULT_LEFT = [58, 111, 404, 547, 650, 722]          # measured native-px left edges (plan §3.4 step 3)
SO_ANCHOR = re.compile(r"\d{2,5}\s*\(?E\)?", re.I)
_last_bounds: dict = {"left": None}


def _compact(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def _box_geom(b):
    xs = [p[0] for p in b["quad"]]
    ys = [p[1] for p in b["quad"]]
    return min(xs), min(ys), max(xs), max(ys)


def header_anchors(boxes) -> tuple[dict, float | None]:
    """Find header boxes; returns ({col_index: left_x}, header_bottom_y)."""
    form = [b for b in boxes if _compact(b["text"]).startswith("FORMULATION")]
    if not form:
        return {}, None
    fy = _box_geom(form[0])[1]
    hdr = [b for b in boxes if abs(_box_geom(b)[1] - fy) <= 45 and _box_geom(b)[1] < fy + 45]
    anchors: dict[int, float] = {}
    for b in hdr:
        c = _compact(b["text"])
        x0 = _box_geom(b)[0]
        if c.startswith("SNO"):
            anchors[0] = x0
        elif c.startswith("FORMULATION"):
            anchors[1] = x0
        elif c.startswith("DOSAGE"):
            anchors[2] = x0
        elif c.startswith("CEILING"):
            anchors[3] = x0
        elif c.startswith("NUMBER"):
            anchors[4] = min(x0, anchors.get(4, x0))
        elif c.startswith("DATE"):
            anchors[5] = x0
    sos = sorted(_box_geom(b)[0] for b in hdr if _compact(b["text"]) == "SO")
    if sos:
        anchors[4] = min(sos[0], anchors.get(4, sos[0]))
        if len(sos) > 1:
            anchors[5] = min(sos[-1], anchors.get(5, sos[-1]))
    bottom = max(_box_geom(b)[3] for b in hdr)
    return anchors, bottom


def column_bounds(boxes) -> tuple[list[float], float | None, list[str]]:
    anchors, bottom = header_anchors(boxes)
    warns = []
    if len(anchors) >= 4:
        left = []
        for i in range(6):
            left.append(anchors.get(i, (_last_bounds["left"] or DEFAULT_LEFT)[i]))
        _last_bounds["left"] = left
    elif _last_bounds["left"]:
        left, warns = _last_bounds["left"], ["header_not_detected"]
    else:
        left, warns = list(DEFAULT_LEFT), ["header_defaults_used"]
    # boundaries = midpoints between consecutive header left edges
    bounds = [(left[i] + left[i + 1]) / 2 for i in range(5)]
    return bounds, bottom, warns


def grid_lines(img, top: float, x0: float, x1: float) -> list[float]:
    """Horizontal grid lines inside the table region (adaptive threshold + wide morphological open)."""
    import cv2
    import numpy as np
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    thr = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 4)
    xa, xb = int(max(0, x0)), int(min(img.shape[1], x1))
    region = thr[:, xa:xb]
    k = max(20, int((xb - xa) * 0.6))
    opened = cv2.morphologyEx(region, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k, 1)))
    rows = np.where(opened.sum(axis=1) > 0)[0]
    lines, cur = [], []
    for y in rows:
        if y < top - 3:
            continue
        if cur and y - cur[-1] > 2:
            lines.append(sum(cur) / len(cur))
            cur = []
        cur.append(int(y))
    if cur:
        lines.append(sum(cur) / len(cur))
    return lines


def row_bands(img, boxes, header_bottom: float, bounds) -> tuple[list[tuple[float, float]], list[str]]:
    data = [b for b in boxes if (_box_geom(b)[1] + _box_geom(b)[3]) / 2 > header_bottom]
    anchors = sorted((_box_geom(b)[1] + _box_geom(b)[3]) / 2 for b in data
                     if bounds[3] <= (_box_geom(b)[0] + _box_geom(b)[2]) / 2 < bounds[4]
                     and SO_ANCHOR.search(b["text"]))
    lines = grid_lines(img, header_bottom, 40, img.shape[1] - 20)
    # The screenshot is cut at the image bottom: the last row has no closing grid line.
    if lines and anchors and anchors[-1] > lines[-1]:
        lines.append(float(img.shape[0]))
    bands = [(lines[i], lines[i + 1]) for i in range(len(lines) - 1) if lines[i + 1] - lines[i] > 12]
    bands = [bd for bd in bands if any(bd[0] <= (_box_geom(b)[1] + _box_geom(b)[3]) / 2 < bd[1] for b in data)]
    ok = len(bands) == len(anchors) and all(sum(1 for a in anchors if lo <= a < hi) == 1 for lo, hi in bands)
    if ok and bands:
        return bands, []
    if not anchors:
        return [], ["row_segmentation_failed"]
    out = []
    for i, a in enumerate(anchors):
        lo = header_bottom if i == 0 else (anchors[i - 1] + a) / 2
        hi = img.shape[0] if i == len(anchors) - 1 else (a + anchors[i + 1]) / 2
        out.append((lo, hi))
    return out, ["row_segmentation_fallback"]


def _col_of(b, bounds) -> int:
    xc = (_box_geom(b)[0] + _box_geom(b)[2]) / 2
    for i, x in enumerate(bounds):
        if xc < x:
            return i
    return 5


def make_page_fn(file_sha256: str):
    def page_fn(doc, k: int):
        rec, _hit = ocr_page_cached(doc, k - 1)
        boxes = rec["boxes"]
        img = decode(page_image(doc, k - 1))
        bounds, hb, warns = column_bounds(boxes)
        if hb is None:
            hb = 100.0
        bands, w2 = row_bands(img, boxes, hb, bounds)
        warns += w2
        rows = []
        for ri, (lo, hi) in enumerate(bands, 1):
            cells: dict[int, list] = {i: [] for i in range(6)}
            for b in boxes:
                g = _box_geom(b)
                yc = (g[1] + g[3]) / 2
                if yc <= hb or not (lo <= yc < hi):
                    continue
                cells[_col_of(b, bounds)].append((g[1], g[0], b))
            texts, confs = {}, {}
            for i in range(6):
                items = sorted(cells[i], key=lambda t: (round(t[0] / 6), t[1]))
                texts[COLS[i]] = " ".join(t[2]["text"] for t in items) if items else None
                confs[COLS[i]] = min(t[2]["conf"] for t in items) if items else None
            data_confs = [confs[c] for c in COLS[1:] if confs[c] is not None]
            missing = [c for c in COLS[1:] if not texts[c]]
            raw = dict(texts)
            raw["cell_confidence"] = confs
            w = ["row_segmentation_fallback"] if "row_segmentation_fallback" in warns else []
            if missing:
                w.append("cells_missing:" + ",".join(missing))
            rows.append({
                "source_code": "pharma_sahi_daam", "source_file": config.SOURCES["pharma_sahi_daam"]["file"],
                "file_sha256": file_sha256, "source_page": k, "source_row": ri, "source_serial": None,
                "raw_record": raw, "raw_text": " | ".join(texts[c] or "" for c in COLS),
                "extraction_method": "ocr", "ocr_confidence": round(min(data_confs), 4) if data_confs else None,
                "extraction_status": "partial" if missing else "extracted", "extraction_warnings": w,
                "extracted_at": config.RUN_TS,
            })
        return rows, warns

    return page_fn


def _serial_read(row) -> tuple[int | None, float | None]:
    raw = row["raw_record"] if isinstance(row["raw_record"], dict) else json.loads(row["raw_record"])
    t = (raw.get("S.No.") or "").strip()
    c = (raw.get("cell_confidence") or {}).get("S.No.")
    if not re.fullmatch(r"\d{1,5}", t):
        return None, c
    return int(t), c


def assign_serials(pages_rows: list[list[dict]]) -> tuple[list[dict], list[dict]]:
    """Plan §3.4 step 6. Returns (rows with source_serial set, serial_gaps)."""
    lo = config.OCR_LOW_CONF
    expected = 1
    gaps: list[dict] = []
    out: list[dict] = []
    for pi, rows in enumerate(pages_rows):
        for ri, row in enumerate(rows):
            s, c = _serial_read(row)
            w = row["extraction_warnings"]
            if s is None or c is None or c < lo:
                assigned = expected
                w += ["serial_inferred", "serial_not_detected" if s is None else "serial_low_confidence"]
            elif s == expected:
                assigned = s
            else:
                confirmed = False
                if s > expected:
                    if ri + 1 < len(rows):
                        ns, nc = _serial_read(rows[ri + 1])
                        confirmed = ns is not None and nc is not None and nc >= lo and ns == s + 1
                    else:
                        for later in pages_rows[pi + 1:]:
                            firsts = [_serial_read(r) for r in later]
                            firsts = [x for x in firsts if x[0] is not None and x[1] is not None and x[1] >= lo]
                            if firsts:
                                confirmed = firsts[0][0] > s
                                break
                if confirmed:
                    gaps.append({"page": row["source_page"], "after_serial": expected - 1,
                                 "missing": list(range(expected, s))})
                    assigned = s
                    w.append("serial_gap_before")
                else:
                    assigned = expected
                    w += ["serial_inferred", "serial_ocr_mismatch"]
            row["source_serial"] = str(assigned)
            expected = assigned + 1
            out.append(row)
    return out, gaps


def ocr_quality_summary(total_pages: int) -> dict:
    """Box-confidence distribution over data cells from the OCR cache (plan §12)."""
    import statistics
    from .ocr import cache_path, engine_info
    confs = []
    for k in range(1, total_pages + 1):
        p = cache_path(k)
        if not p.exists():
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        confs += [b["conf"] for b in data["boxes"]]
    if not confs:
        return {}
    confs.sort()
    return {"engine": engine_info(), "boxes": len(confs), "conf_min": confs[0],
            "conf_p5": confs[int(len(confs) * 0.05)], "conf_median": statistics.median(confs),
            "conf_mean": round(statistics.fmean(confs), 4),
            "boxes_below_threshold": sum(1 for c in confs if c < config.OCR_LOW_CONF)}
