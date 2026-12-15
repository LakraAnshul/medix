"""Checkpoint/resume, OS lock, budget exit 3 and CLI usage errors (plan §3.5, §14.1)."""
import json
import subprocess
import sys
import textwrap

import pytest

from pipeline import checkpoint as cp
from pipeline import config

RUN = str(config.ROOT / "run.py")


class FakeDoc:
    page_count = 3


def test_checkpoint_resume_and_corrupt(tmp_path):
    calls = []

    def fn(doc, k):
        calls.append(k)
        return [{"source_page": k, "source_row": 1}], []
    st = cp.run_pages("t", "T", FakeDoc(), "sha", "v1", fn, cache_root=tmp_path)
    assert st["ok"] == 3 and st["pending"] == 0 and calls == [1, 2, 3]
    cp.page_path("t", 2, tmp_path).write_text("{not json", encoding="utf-8")
    calls.clear()
    cp.run_pages("t", "T", FakeDoc(), "sha", "v1", fn, cache_root=tmp_path)
    assert calls == [2]
    calls.clear()
    cp.run_pages("t", "T", FakeDoc(), "sha", "v2", fn, cache_root=tmp_path)
    assert calls == [1, 2, 3]


def test_budget_zero_processes_nothing(tmp_path):
    st = cp.run_pages("b", "B", FakeDoc(), "sha", "v1", lambda d, k: ([], []), max_seconds=0, cache_root=tmp_path)
    assert st["pending"] == 3 and st["ok"] == 0


def test_failed_page_retried_and_recorded(tmp_path):
    def fn(doc, k):
        if k == 2:
            raise RuntimeError("boom")
        return [], []
    st = cp.run_pages("f", "F", FakeDoc(), "sha", "v1", fn, cache_root=tmp_path)
    assert st["failed"] == [2]
    data = json.loads(cp.page_path("f", 2, tmp_path).read_text(encoding="utf-8"))
    assert data["status"] == "failed" and "boom" in data["error"]


def test_lock_held_by_other_process(tmp_path):
    holder = textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {str(config.ROOT)!r})
        from pathlib import Path
        from pipeline import checkpoint as cp
        with cp.source_lock('lk', Path({str(tmp_path)!r})):
            print('locked', flush=True)
            time.sleep(30)
    """)
    p = subprocess.Popen([sys.executable, "-c", holder], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "locked"
        with pytest.raises(cp.LockHeld):
            with cp.source_lock("lk", tmp_path):
                pass
    finally:
        p.kill()
        p.wait(timeout=30)
    with cp.source_lock("lk", tmp_path):   # released by the OS after a hard kill
        pass


def test_cli_pages_requires_single_source():
    r = subprocess.run([sys.executable, RUN, "ingest", "--sources", "jan_aushadhi,nppa_ceiling", "--pages", "1-3"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "use --pages with a single --sources value" in (r.stdout + r.stderr)
    r = subprocess.run([sys.executable, RUN, "pipeline", "--pages", "1-3"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 2


def test_normalize_refuses_stale_sidecar(tmp_path, monkeypatch):
    from pipeline.stages import normalize_stage as ns
    monkeypatch.setattr(config, "INTERMEDIATE", tmp_path)
    with pytest.raises(ns.IntermediateStale):
        ns.check_sidecars({s: {"sha256": "x"} for s in config.SOURCE_ORDER})


def _fresh_intermediate(tmp_path, monkeypatch):
    """A consistent fake intermediate/ + cache/ for all four sources (passes check_sidecars)."""
    from pipeline import hashing
    from pipeline.io_utils import sha256_file
    inter, cache = tmp_path / "intermediate", tmp_path / "cache"
    inter.mkdir()
    monkeypatch.setattr(config, "INTERMEDIATE", inter)
    monkeypatch.setattr(config, "CACHE", cache)
    entries = {}
    for s in config.SOURCE_ORDER:
        csv_p = inter / f"{s}_raw.csv"
        csv_p.write_text("a\n1\n", encoding="utf-8")
        (inter / f"{s}_raw.meta.json").write_text(json.dumps(
            {"file_sha256": f"sha-{s}", "extractor_version": hashing.extractor_version(s),
             "csv_sha256": sha256_file(csv_p)}), encoding="utf-8")
        cp.write_progress(s, {"source": s, "pending": 0})
        entries[s] = {"sha256": f"sha-{s}"}
    return inter, entries


@pytest.mark.parametrize("branch", ["file_sha256", "extractor_version", "csv_sha256", "pending pages"])
def test_normalize_sidecar_mismatch_branches(tmp_path, monkeypatch, branch):
    from pipeline.stages import normalize_stage as ns
    inter, entries = _fresh_intermediate(tmp_path, monkeypatch)
    ns.check_sidecars(entries)   # consistent baseline passes
    s = "nppa_retail"
    meta_p = inter / f"{s}_raw.meta.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    if branch == "file_sha256":
        entries[s] = {"sha256": "changed-raw-file"}
    elif branch == "extractor_version":
        meta["extractor_version"] = "old-extractor"
    elif branch == "csv_sha256":
        (inter / f"{s}_raw.csv").write_text("a\n2\n", encoding="utf-8")
    else:
        cp.write_progress(s, {"source": s, "pending": 4})
    meta_p.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(ns.IntermediateStale, match=f"{s} {branch}"):
        ns.check_sidecars(entries)


def test_pipeline_stops_on_ingest_exit_3(monkeypatch):
    import importlib.util
    from pipeline.stages import build, ingest, normalize_stage, report, verify
    spec = importlib.util.spec_from_file_location("medicine_run", RUN)
    run_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run_mod)
    called = []
    monkeypatch.setattr(ingest, "run", lambda *a, **k: 3)
    for mod in (normalize_stage, build, report):
        monkeypatch.setattr(mod, "run", lambda *a, _m=mod.__name__, **k: called.append(_m) or 0)
    monkeypatch.setattr(verify, "run", lambda *a, **k: called.append("verify") or 0)
    assert run_mod.main(["pipeline"]) == 3
    assert called == []
