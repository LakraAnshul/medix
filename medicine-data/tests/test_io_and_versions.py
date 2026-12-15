"""NUL safety, atomic writes, content hashes, ids and version derivation (plan §5, §10, §2.3a)."""
import shutil
import uuid

import pytest

from pipeline import config, ids
from pipeline.io_utils import (ProcessedIncomplete, atomic_write, csv_content_hash, db_safe_text, restore_text,
                               sql_content_hash, verify_processed, write_csv, write_json, sha256_file)


def test_db_safe_text_reversible():
    cell = "\u00b9\x00 \x000\x00.\x002\x008\x00(\x001\x00 \x00T\x00a"
    safe, had = db_safe_text(cell)
    assert had and "\x00" not in safe and restore_text(safe) == cell
    with pytest.raises(ValueError):
        db_safe_text("a\u2400b\x00")


def test_atomic_write_retries(tmp_path):
    calls = {"n": 0}
    import os

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("locked")
        os.replace(a, b)
    assert atomic_write(tmp_path / "x.txt", b"hi", _replace=flaky)
    assert (tmp_path / "x.txt").read_bytes() == b"hi" and calls["n"] == 3

    def always(a, b):
        raise PermissionError("locked")
    assert atomic_write(tmp_path / "y.txt", b"hi", fatal=False, _replace=always) is False
    with pytest.raises(OSError):
        atomic_write(tmp_path / "z.txt", b"hi", _replace=always)


def test_csv_content_hash_ignores_at_columns(tmp_path):
    write_csv(tmp_path / "a.csv", ["id", "v", "extracted_at"], [{"id": 1, "v": "x", "extracted_at": "2024-01-01"}])
    write_csv(tmp_path / "b.csv", ["id", "v", "extracted_at"], [{"id": 1, "v": "x", "extracted_at": "2025-05-05"}])
    assert csv_content_hash(tmp_path / "a.csv") == csv_content_hash(tmp_path / "b.csv")
    assert sha256_file(tmp_path / "a.csv") != sha256_file(tmp_path / "b.csv")


def test_sql_content_hash_normalizes_timestamps_only():
    a = "insert into t values ('2024-01-01T00:00:00+00:00'::timestamptz, '2024-03-26'::date);"
    b = "insert into t values ('2025-02-11T14:08:24+00:00'::timestamptz, '2024-03-26'::date);"
    c = "insert into t values ('2025-02-11T14:08:24+00:00'::timestamptz, '2024-03-27'::date);"
    assert sql_content_hash(a) == sql_content_hash(b) != sql_content_hash(c)
    escaped = "insert into t values (E'x ''2024-01-01T00:00:00+00:00''::timestamptz y');"
    from pipeline.io_utils import TS_LITERAL
    assert TS_LITERAL.findall(escaped) == []


def test_verify_processed(tmp_path):
    with pytest.raises(ProcessedIncomplete):
        verify_processed(tmp_path)
    write_csv(tmp_path / "medicines.csv", ["id"], [{"id": 1}])
    write_json(tmp_path / "manifest.json", {"outputs": [{"file": "medicines.csv",
                                                         "sha256": sha256_file(tmp_path / "medicines.csv")}]})
    assert verify_processed(tmp_path)
    (tmp_path / "medicines.csv").write_bytes(b"id\n2\n")
    with pytest.raises(ProcessedIncomplete):
        verify_processed(tmp_path)


def test_ids_deterministic_uuid5():
    a = ids.medicine_id("paracetamol|650|mg|tablet")
    assert a == ids.medicine_id("paracetamol|650|mg|tablet") and uuid.UUID(a).version == 5
    assert ids.link_id("a", "b", "exact_overlap") != ids.link_id("b", "a", "exact_overlap")


def test_no_random_uuid_in_pipeline():
    for p in (config.ROOT / "pipeline").rglob("*.py"):
        txt = p.read_text(encoding="utf-8")
        assert "uuid4" not in txt and "gen_random_uuid" not in txt, p


def test_pipeline_version_crlf_stable_and_vocab_sensitive(tmp_path):
    root = tmp_path / "md"
    shutil.copytree(config.ROOT / "pipeline", root / "pipeline", ignore=shutil.ignore_patterns("__pycache__"))
    v1 = config.pipeline_version(root)
    assert v1 == config.pipeline_version(config.ROOT)
    for p in (root / "pipeline").rglob("*.py"):
        p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert config.pipeline_version(root) == v1
    voc = root / "pipeline" / "vocab" / "stopwords.csv"
    voc.write_bytes(voc.read_bytes() + b"zzz\n")
    v2 = config.pipeline_version(root)
    assert v2 != v1
    assert config.dataset_version(v1, {"a": "1"}) != config.dataset_version(v2, {"a": "1"})
