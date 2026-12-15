"""Import SQL builder (plan §16) and resolve/history rules (plan §8, §9)."""
from decimal import Decimal

from pipeline import ids
from pipeline.io_utils import TS_LITERAL, sha256_bytes, sql_content_hash
from pipeline.stages import export_sql
from pipeline.stages import resolve as rs
from pipeline.stages.tables import TABLES


def _tables(ts="2024-01-01T00:00:00+00:00", n_comp=3, dv="p1-abc"):
    ds = {c: None for c in TABLES["data_sources"]}
    ds.update(id=ids.data_source_id("nppa_ceiling", "a" * 64), source_code="nppa_ceiling", source_name="x",
              source_type="text_pdf", source_file="f.pdf", file_sha256="a" * 64, file_size_bytes=1, dataset_version=dv,
              pipeline_version="v", source_role=["primary"], is_current=True, ingested_at=ts, extractor_version="e")
    sr = {c: None for c in TABLES["source_records"]}
    srid = ids.source_record_id("a" * 64, 1, 1)
    sr.update(id=srid, source_id=ds["id"], source_page=1, source_row=1, raw_record={"x": "it's ''2024-01-01T00:00:00+00:00''::timestamptz"},
              raw_record_encoding="verbatim", record_hash="h", extraction_method="pdf_table", extraction_status="extracted",
              normalization_status="normalized", validation_status="valid", review_reasons=[], duplicate_status="unique",
              extracted_at=ts)
    key = "a|1|mg|tablet"
    med = {c: None for c in TABLES["medicines"]}
    med.update(id=ids.medicine_id(key), canonical_key=key, representative_strict_key=key, canonical_name="A",
               normalized_name="a", dosage_form="tablet", release_type="not_specified", product_category="medicine",
               ingredient_count=n_comp, is_combination=n_comp > 1, needs_review=False, review_reasons=[],
               last_dataset_version=dv, is_active_in_dataset=True)
    ings = []
    for i in range(1, n_comp + 1):
        r = {c: None for c in TABLES["medicine_ingredients"]}
        r.update(id=ids.ingredient_id(key, i), medicine_id=med["id"], component_order=i, ingredient_name="a",
                 normalized_ingredient_name="a", base_ingredient_name="a", is_active=True, strength_basis="unspecified",
                 raw_ingredient_text="a")
        ings.append(r)
    al = {"alias": "amoxycillin", "normalized_ingredient_name": "amoxicillin", "alias_type": "spelling_variant",
          "rationale": "r", "source_example": None}
    link = rs.link_row(srid, srid, "exact_duplicate")
    return {"data_sources": [ds], "source_records": [sr], "medicines": [med], "medicine_ingredients": ings,
            "medicine_products": [], "medicine_prices": [], "ingredient_aliases": [al], "source_record_links": [link]}


def test_sql_hash_stable_across_run_timestamps():
    a, n_a = export_sql.build_sql(_tables("2024-01-01T00:00:00+00:00"), "p1-abc", "v")
    b, n_b = export_sql.build_sql(_tables("2025-02-11T14:08:24+00:00"), "p1-abc", "v")
    assert n_a == n_b == 2 == len(TS_LITERAL.findall(a))
    assert sql_content_hash(a) == sql_content_hash(b)
    assert sha256_bytes(a.encode()) != sha256_bytes(b.encode())
    assert "created_at" not in a and "updated_at" not in a
    assert "is_combination" not in a.split("insert into public.medicines")[1].split("values")[0]


def test_sql_parses_and_structure():
    sql, _ = export_sql.build_sql(_tables(), "p1-abc", "v")
    s = export_sql.parse_summary(sql)
    assert s["first"] == ("TransactionStmt", "TRANS_STMT_BEGIN") and s["last"] == ("TransactionStmt", "TRANS_STMT_COMMIT")
    assert set(s["deletes"]) == {"medicine_ingredients", "source_record_links", "ingredient_aliases"}
    assert s["inserts"]["medicine_ingredients"] == 3


def test_stale_child_rows_deleted_when_components_drop():
    sql, _ = export_sql.build_sql(_tables(n_comp=2), "p1-abc", "v")
    key = "a|1|mg|tablet"
    want = ",".join(sorted([ids.ingredient_id(key, 1), ids.ingredient_id(key, 2)]))
    assert f"mi.id <> all ('{{{want}}}'::uuid[])" in sql
    assert ids.ingredient_id(key, 3) not in sql
    assert "is_active_in_dataset = false" in sql


def test_upsert_excludes_first_version_columns():
    sql, _ = export_sql.build_sql(_tables(), "p1-abc", "v")
    ds_stmt = sql.split("insert into public.data_sources")[1].split(";")[0]
    assert "ingested_at = excluded.ingested_at" not in ds_stmt and "id = excluded.id" not in ds_stmt


def test_literal_escaping_and_nul_rejected():
    assert export_sql.lit_text("it's a \\ path") == "E'it''s a \\\\ path'"
    import pytest
    with pytest.raises(export_sql.ExportError):
        export_sql.lit_text("a\x00b")


# ---------- resolve / history ----------
def _price(src, key, price, date=None, unit="tablet", rec_extra=None, pos=1, pt="nppa_retail_price"):
    r = {"source_code": src, "canonical_key": key, "source_page": pos, "source_row": 1, "price_basis": "per_unit",
         "price_unit": unit, "pack_content_quantity": None, "pack_content_unit": None}
    r.update(rec_extra or {})
    return {"price_type": pt, "price": Decimal(price), "source_order_number": "1(E)", "source_date": date,
            "price_unit": unit, "_rec": r, "_reasons": set(), "_identity_key": f"{key}|m|k||{unit}|1",
            "source_record_id": f"{src}-{pos}"}


def test_retail_history_latest_historical():
    ps = [_price("nppa_retail", "k", "1.0", "2013-01-01", pos=1), _price("nppa_retail", "k", "1.5", "2020-01-01", pos=2)]
    rs.assign_history(ps)
    assert [p["history_status"] for p in ps] == ["historical", "latest"]


def test_probable_duplicate_and_ungroupable():
    ps = [_price("nppa_retail", "k", "1.0", "2013-01-01", pos=1), _price("nppa_retail", "k", "1.0", "2013-01-01", pos=2),
          _price("nppa_retail", "k", "2.0", "2014-01-01", pos=3, unit=None)]
    st = rs.assign_history(ps)
    assert ps[0]["history_status"] == "single" and ps[1]["history_status"] == "probable_duplicate"
    assert ps[2]["history_group_key"] is None and ps[2]["history_status"] == "single"
    assert st["history_ungroupable_unit_unresolved"]["nppa_retail"] == 1


def test_ceiling_null_unit_never_grouped_with_psd():
    c = _price("nppa_ceiling", "adrenaline|1|mg|injection", "12.23", "2024-03-26", unit=None, pt="nppa_ceiling_price",
               rec_extra={"price_basis": "unspecified"})
    p = _price("pharma_sahi_daam", "adrenaline|1|mg|injection", "15.61", "2020-03-25", unit="ml",
               pt="nppa_ceiling_price", pos=2)
    rs.assign_history([c, p])
    assert c["history_group_key"] is None and c["history_status"] == "single" and p["history_status"] == "single"


def test_ja_equal_and_different_mrp():
    a = [_price("jan_aushadhi", "k", "30.94", pt="jan_aushadhi_mrp", pos=1),
         _price("jan_aushadhi", "k", "18.75", pt="jan_aushadhi_mrp", pos=2)]
    rs.assign_history(a)
    assert [p["history_status"] for p in a] == ["conflicting", "conflicting"]
    b = [_price("jan_aushadhi", "k", "10", pt="jan_aushadhi_mrp", pos=1),
         _price("jan_aushadhi", "k", "10", pt="jan_aushadhi_mrp", pos=2)]
    rs.assign_history(b)
    assert [p["history_status"] for p in b] == ["single", "probable_duplicate"]


def test_product_identity_three_sos_one_key():
    base = {"source_code": "nppa_retail", "canonical_key": "k", "manufacturer_key": "m", "marketing_company_key": "mk",
            "brand_name": "Leemol", "price_unit": "tablet", "price_unit_quantity": "1", "raw_price_unit_text": "1 Tablet"}
    keys = {rs.identity_key(dict(base)) for _ in range(3)}
    assert len(keys) == 1
    u1 = rs.identity_key(dict(base, price_unit=None, raw_price_unit_text="Injection"))
    u2 = rs.identity_key(dict(base, price_unit=None, raw_price_unit_text="Suspension"))
    assert u1 != u2
