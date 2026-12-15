"""Promote / manifest commit marker (plan §2.3a) and the Gate 12 denylist (plan §13)."""
import pytest

from pipeline import config
from pipeline.io_utils import ProcessedIncomplete, verify_processed
from pipeline.stages import build
from pipeline.stages.tables import PROMOTE_ORDER
from pipeline.stages.validate import denylisted


def _stage(st, dver):
    (st / "import").mkdir(parents=True)
    for n in PROMOTE_ORDER:
        (st / f"{n}.csv").write_text("id\n1\n", encoding="utf-8")
    (st / "import" / f"medicine_import_{dver}.sql").write_text("begin;\ncommit;\n", encoding="utf-8")


def test_promote_writes_manifest_last(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROCESSED", tmp_path / "processed")
    st = tmp_path / "processed" / ".staging"
    _stage(st, "p1-x")
    order = []
    real = build.atomic_write

    def spy(path, data, fatal=True):
        order.append(path.name)
        return real(path, data, fatal=fatal)
    monkeypatch.setattr(build, "atomic_write", spy)
    build.promote(st, "p1-x", "v", {}, {n: 1 for n in PROMOTE_ORDER}, {})
    assert order[-1] == "manifest.json" and order[0] == "data_sources.csv"
    assert verify_processed(config.PROCESSED)["dataset_version"] == "p1-x"
    assert not st.exists()
    (config.PROCESSED / "medicines.csv").write_text("id\n2\n", encoding="utf-8")
    with pytest.raises(ProcessedIncomplete):
        verify_processed(config.PROCESSED)


def test_failed_promote_leaves_no_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROCESSED", tmp_path / "processed")
    st = tmp_path / "processed" / ".staging"
    _stage(st, "p1-y")
    calls = {"n": 0}
    real = build.atomic_write

    def failing(path, data, fatal=True):
        calls["n"] += 1
        if calls["n"] == 5:
            raise OSError("simulated")
        return real(path, data, fatal=fatal)
    monkeypatch.setattr(build, "atomic_write", failing)
    with pytest.raises(OSError):
        build.promote(st, "p1-y", "v", {}, {}, {})
    with pytest.raises(ProcessedIncomplete):
        verify_processed(config.PROCESSED)
    assert st.exists()


def test_promote_prunes_unreferenced_import_sql(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROCESSED", tmp_path / "processed")
    (config.PROCESSED / "import").mkdir(parents=True)
    stale = config.PROCESSED / "import" / "medicine_import_p1-old.sql"
    stale.write_text("begin;\ncommit;\n", encoding="utf-8")
    other = config.PROCESSED / "import" / "notes.txt"
    other.write_text("keep", encoding="utf-8")
    st = config.PROCESSED / ".staging"
    _stage(st, "p1-new")
    build.promote(st, "p1-new", "v", {}, {n: 1 for n in PROMOTE_ORDER}, {})
    assert not stale.exists() and other.exists()
    assert (config.PROCESSED / "import" / "medicine_import_p1-new.sql").exists()
    verify_processed(config.PROCESSED)


@pytest.mark.parametrize("failure", ["validate", "export"])
def test_failed_validate_or_export_leaves_processed_untouched(tmp_path, monkeypatch, failure):
    """Full build over the real normalized intermediate, redirected to tmp roots; nothing may be promoted."""
    import shutil

    from pipeline.stages import export_sql, validate
    if not (config.INTERMEDIATE / "normalized" / "_meta.json").exists():
        pytest.fail("intermediate/normalized missing: run normalize before the test suite")
    reports = tmp_path / "reports"
    reports.mkdir()
    shutil.copy(config.REPORTS / "ingestion_report.json", reports / "ingestion_report.json")
    monkeypatch.setattr(config, "REPORTS", reports)
    monkeypatch.setattr(config, "PROCESSED", tmp_path / "processed")
    config.PROCESSED.mkdir()
    sentinel = {"manifest.json": b'{"dataset_version": "p1-previous"}', "medicines.csv": b"id\nprevious\n"}
    for n, b in sentinel.items():
        (config.PROCESSED / n).write_bytes(b)
    called = {"promote": 0}
    monkeypatch.setattr(build, "promote", lambda *a, **k: called.__setitem__("promote", called["promote"] + 1))
    if failure == "validate":
        monkeypatch.setattr(validate, "validate_dir", lambda *a, **k: {"errors": 1, "report": {"errors": 1},
                                                                        "gates": {}})
        assert build.run() == 1
    else:
        def boom(*a, **k):
            raise export_sql.ExportError("simulated export failure")
        monkeypatch.setattr(export_sql, "export", boom)
        with pytest.raises(export_sql.ExportError):
            build.run()
    assert called["promote"] == 0
    assert sorted(p.name for p in config.PROCESSED.iterdir()) == [".staging", "manifest.json", "medicines.csv"]
    for n, b in sentinel.items():
        assert (config.PROCESSED / n).read_bytes() == b


def test_gate12_denylist():
    assert not denylisted("equivalent_of")
    assert not denylisted("equivalent")
    for bad in ("substitute_for", "equivalent_to", "recommended_brand", "therapeutic_equivalent", "safer_option"):
        assert denylisted(bad), bad
