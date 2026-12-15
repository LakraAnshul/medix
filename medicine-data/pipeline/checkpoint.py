"""Per-page checkpoint/resume, OS-held single-writer lock and progress file (plan §3.5)."""
from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from . import config
from .io_utils import atomic_write, to_json_bytes
from .log import get_logger

log = get_logger("checkpoint")

REQUIRED_KEYS = {"file_sha256", "extractor_version", "page", "status", "rows"}


class LockHeld(Exception):
    pass


def pages_dir(source: str, cache_root: Path | None = None) -> Path:
    return (cache_root or config.CACHE) / f"{source}_pages"


def page_path(source: str, page: int, cache_root: Path | None = None) -> Path:
    return pages_dir(source, cache_root) / f"p{page:03d}.json"


def read_page(source: str, page: int, cache_root: Path | None = None) -> dict | None:
    p = page_path(source, page, cache_root)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        log.warning("checkpoint_corrupt %s", p)
        return None
    if not isinstance(data, dict) or not REQUIRED_KEYS <= data.keys():
        log.warning("checkpoint_corrupt %s (missing keys)", p)
        return None
    return data


def is_done(cp: dict | None, file_sha256: str, extractor_version: str) -> bool:
    return bool(cp) and cp["file_sha256"] == file_sha256 and cp["extractor_version"] == extractor_version \
        and cp["status"] == "ok"


def write_page(source: str, page: int, data: dict, cache_root: Path | None = None) -> None:
    atomic_write(page_path(source, page, cache_root), to_json_bytes(data, indent=None))


def write_progress(source: str, data: dict, cache_root: Path | None = None) -> None:
    data = dict(data, updated_at=config.RUN_TS)
    atomic_write((cache_root or config.CACHE) / f"{source}_progress.json", to_json_bytes(data), fatal=False)


def read_progress(source: str, cache_root: Path | None = None) -> dict | None:
    p = (cache_root or config.CACHE) / f"{source}_progress.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


@contextmanager
def source_lock(source: str, cache_root: Path | None = None):
    """Non-blocking exclusive lock on byte 0 of <source>.lock; released by the OS on exit/crash."""
    root = cache_root or config.CACHE
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{source}.lock"
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    locked = False
    try:
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
        except OSError as e:
            raise LockHeld(f"another run is extracting {source}") from e
        info = json.dumps({"pid": os.getpid(), "started_at": config.RUN_TS}).encode()
        # Diagnostics only, written after byte 0 so the locked region is untouched.
        os.lseek(fd, 1, os.SEEK_SET)
        os.write(fd, info)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


class Budget:
    def __init__(self, max_seconds: float | None):
        self.max_seconds = max_seconds
        self.t0 = time.monotonic()

    def exhausted(self) -> bool:
        return self.max_seconds is not None and (time.monotonic() - self.t0) >= self.max_seconds


INTERMEDIATE_COLUMNS = ["source_code", "source_file", "file_sha256", "source_page", "source_row", "source_serial",
                        "raw_record", "raw_text", "extraction_method", "ocr_confidence", "extraction_status",
                        "extraction_warnings", "extracted_at"]


def run_pages(source: str, label: str, doc, file_sha256: str, extractor_version: str, page_fn,
              pages: list[int] | None = None, max_seconds: float | None = None, force: bool = False,
              cache_root: Path | None = None) -> dict:
    """Page-aware, checkpointed, resumable loop. page_fn(doc, page_no_1based) -> (rows, warnings)."""
    import pymupdf

    total = doc.page_count
    todo = pages or list(range(1, total + 1))
    budget = Budget(max_seconds)
    done_this_run: set[int] = set()
    t_start = time.monotonic()
    processed = 0
    # One scan of existing checkpoints; afterwards the state is updated incrementally per page.
    state: dict[int, str] = {}
    for k in range(1, total + 1):
        cp = read_page(source, k, cache_root)
        current = (cp and cp["file_sha256"] == file_sha256 and cp["extractor_version"] == extractor_version
                   and not force)
        state[k] = cp["status"] if current else "pending"
    with source_lock(source, cache_root):
        for k in todo:
            if state[k] == "ok":
                done_this_run.add(k)
                continue
            if budget.exhausted():
                break
            data = None
            for attempt in (1, 2):
                t0 = time.monotonic()
                try:
                    rows, warns = page_fn(doc, k)
                    status = "ok"
                    err = None
                    if warns and warns[0] in ("no_table", "header_mismatch"):
                        status, rows = warns[0], []
                except Exception as e:  # noqa: BLE001 - recorded per page, run continues
                    rows, warns, status, err = [], [], "failed", f"{type(e).__name__}: {e}"
                data = {"file_sha256": file_sha256, "extractor_version": extractor_version, "page": k,
                        "status": status, "rows": rows, "warnings": warns, "error": err,
                        "elapsed_ms": int((time.monotonic() - t0) * 1000)}
                if status == "ok":
                    break
                log.error("[%d/%d] %s page %d failed (attempt %d): %s", k, total, label, k, attempt, err or status)
            write_page(source, k, data, cache_root)
            state[k] = data["status"]
            done_this_run.add(k)
            processed += 1
            log.info("[%d/%d] Processing %s page %d ... rows=%d (%.2fs)", k, total, label, k, len(data["rows"]),
                     data["elapsed_ms"] / 1000)
            el = time.monotonic() - t_start
            pend = sum(1 for v in state.values() if v == "pending")
            if processed % 25 == 0:
                pymupdf.TOOLS.store_shrink(100)
                log.info("[%d/%d] elapsed=%.0fs eta=%.0fs", k, total, el, el / processed * pend)
            write_progress(source, {"source": source, "total_pages": total, "last_page": k,
                                    "ok": sum(1 for v in state.values() if v == "ok"),
                                    "failed": sorted(p for p, v in state.items() if v not in ("ok", "pending")),
                                    "pending": pend, "elapsed_s": round(el, 1),
                                    "eta_s": round(el / processed * pend, 1)}, cache_root)
    st = page_status(source, total, file_sha256, extractor_version, cache_root, None if not force else done_this_run)
    write_progress(source, dict(st, source=source, total_pages=total, last_page=None,
                                elapsed_s=round(time.monotonic() - t_start, 1)), cache_root)
    return st


def page_status(source: str, total: int, file_sha256: str, extractor_version: str,
                cache_root: Path | None = None, forced_done: set[int] | None = None) -> dict:
    ok, failed, pending = 0, [], []
    for k in range(1, total + 1):
        cp = read_page(source, k, cache_root)
        current = cp and cp["file_sha256"] == file_sha256 and cp["extractor_version"] == extractor_version
        if forced_done is not None and k not in forced_done:
            current = False
        if not current:
            pending.append(k)
        elif cp["status"] == "ok":
            ok += 1
        else:
            failed.append(k)
    return {"ok": ok, "failed": failed, "pending": len(pending), "pending_pages": pending[:50]}


def assemble(source: str, total: int, file_sha256: str, extractor_version: str, out_csv: Path,
             cache_root: Path | None = None, transform=None) -> dict:
    """Write intermediate/<source>_raw.csv from ok checkpoints in page/row order, then the sidecar.

    transform(pages_rows) -> (rows, extra_meta) post-processes across pages (PSD serial assignment).
    """
    from .io_utils import csv_bytes, sha256_bytes

    pages_rows, ok, failed = [], 0, []
    for k in range(1, total + 1):
        cp = read_page(source, k, cache_root)
        if cp and cp["status"] == "ok":
            ok += 1
            pages_rows.append(cp["rows"])
        else:
            failed.append(k)
    extra = {}
    if transform:
        rows, extra = transform(pages_rows)
    else:
        rows = [r for pr in pages_rows for r in pr]
    data = csv_bytes(INTERMEDIATE_COLUMNS, rows)
    atomic_write(out_csv, data)
    meta = {"source_code": source, "file_sha256": file_sha256, "extractor_version": extractor_version,
            "pages_total": total, "pages_ok": ok, "pages_failed": failed, "rows": len(rows),
            "csv_sha256": sha256_bytes(data), "assembled_at": config.RUN_TS, **extra}
    atomic_write(out_csv.with_name(out_csv.name.replace("_raw.csv", "_raw.meta.json")), to_json_bytes(meta))
    return meta
