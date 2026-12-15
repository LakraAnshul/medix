"""Atomic writes, CSV/JSON helpers, NUL-safe text, content hashes, manifest check (plan §2.3a, §5, §10)."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Iterable

from .log import get_logger

log = get_logger("io")

csv.field_size_limit(10_000_000)

SYMBOL_FOR_NULL = "\u2400"


class ProcessedIncomplete(Exception):
    """Raised when processed/ is missing its manifest or a listed file does not match (plan §2.3a)."""


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write(path: Path, data: bytes, fatal: bool = True, _replace=os.replace) -> bool:
    """temp + fsync + os.replace with 5 retries on PermissionError (OneDrive/AV handles)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp-{os.getpid()}")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    for n in range(5):
        try:
            _replace(tmp, path)
            return True
        except PermissionError:
            time.sleep(0.1 * (2 ** n))
    try:
        os.remove(tmp)
    except OSError:
        pass
    if fatal:
        raise OSError(f"atomic_write failed after retries: {path}")
    log.warning("atomic_write gave up (non-fatal): %s", path)
    return False


def to_json_bytes(obj: Any, indent: int | None = 2) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=indent, sort_keys=True, default=str) + "\n").encode("utf-8")


def write_json(path: Path, obj: Any, fatal: bool = True) -> None:
    atomic_write(path, to_json_bytes(obj), fatal=fatal)


def read_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def csv_bytes(header: list[str], rows: Iterable[dict | list]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        if isinstance(r, dict):
            w.writerow([_cell(r.get(k)) for k in header])
        else:
            w.writerow([_cell(v) for v in r])
    return buf.getvalue().encode("utf-8")


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return str(v)


def write_csv(path: Path, header: list[str], rows: Iterable[dict | list]) -> int:
    """Write rows atomically; returns the number of data rows (cells may contain newlines)."""
    rows = list(rows)
    data = csv_bytes(header, rows)
    atomic_write(path, data)
    return len(rows)


def read_csv(path: Path) -> list[dict]:
    with open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def csv_header(path: Path) -> list[str]:
    with open(path, "r", encoding="utf-8", newline="") as f:
        return next(csv.reader(f))


# ---------- NUL-safe text (plan §5 preamble) ----------

def db_safe_text(s: str | None) -> tuple[str | None, bool]:
    if s is None:
        return None, False
    if "\x00" not in s:
        return s, False
    if SYMBOL_FOR_NULL in s:
        raise ValueError("input already contains U+2400; NUL substitution would not be reversible")
    return s.replace("\x00", SYMBOL_FOR_NULL), True


def restore_text(s: str | None) -> str | None:
    return None if s is None else s.replace(SYMBOL_FOR_NULL, "\x00")


def db_safe_json(obj: Any) -> tuple[Any, bool]:
    had = False

    def walk(o):
        nonlocal had
        if isinstance(o, str):
            t, h = db_safe_text(o)
            had = had or h
            return t
        if isinstance(o, list):
            return [walk(x) for x in o]
        if isinstance(o, dict):
            return {walk(k): walk(v) for k, v in o.items()}
        return o

    return walk(obj), had


# ---------- content hashes (plan §10) ----------

TS_LITERAL = re.compile(r"'\d{4}-\d{2}-\d{2}T[0-9:.+\-Z]*'::timestamptz")


def sql_content_hash(text: str) -> str:
    return hashlib.sha256(TS_LITERAL.sub("'<ts>'::timestamptz", text).encode("utf-8")).hexdigest()


def csv_content_hash(path: Path) -> str:
    """SHA-256 over the CSV with every *_at column removed, rows in file order."""
    with open(path, "r", encoding="utf-8", newline="") as f:
        rdr = csv.reader(f)
        header = next(rdr)
        keep = [i for i, h in enumerate(header) if not h.endswith("_at")]
        buf = io.StringIO(newline="")
        w = csv.writer(buf, lineterminator="\n")
        w.writerow([header[i] for i in keep])
        for row in rdr:
            w.writerow([row[i] for i in keep])
    return sha256_bytes(buf.getvalue().encode("utf-8"))


def content_hash(path: Path) -> str:
    if path.suffix == ".sql":
        return sql_content_hash(path.read_text(encoding="utf-8"))
    return csv_content_hash(path)


# ---------- processed/ manifest check (plan §2.3a) ----------

def verify_processed(root: Path) -> dict:
    mpath = Path(root) / "manifest.json"
    if not mpath.exists():
        raise ProcessedIncomplete(f"processed_incomplete: {mpath} missing")
    try:
        manifest = read_json(mpath)
    except Exception as e:  # noqa: BLE001
        raise ProcessedIncomplete(f"processed_incomplete: manifest unreadable ({e})")
    bad = []
    for out in manifest.get("outputs", []):
        p = Path(root) / out["file"]
        if not p.exists():
            bad.append(f"{out['file']} (missing)")
        elif sha256_file(p) != out["sha256"]:
            bad.append(f"{out['file']} (sha256 mismatch)")
    if bad:
        raise ProcessedIncomplete("processed_incomplete: " + ", ".join(bad))
    return manifest
