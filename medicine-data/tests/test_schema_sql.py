"""Migration 021 AST assertions (plan §15.1a) and import-SQL structure checks."""
import re
from pathlib import Path

import pglast
import pytest
from pglast import ast, enums

from pipeline import config
from pipeline.normalize import vocab
from pipeline.stages.tables import GENERATED, MASTER_VIEW, TABLES

MIG = config.REPO / "supabase" / "migrations" / "021_medicine_master_data.sql"
PUBLIC = {"data_sources", "medicines", "medicine_ingredients", "medicine_products", "medicine_prices",
          "ingredient_aliases"}
PRIVATE = {"source_records", "source_record_links"}


@pytest.fixture(scope="module")
def stmts():
    return [s.stmt for s in pglast.parse_sql(MIG.read_text(encoding="utf-8"))]


def _of(stmts, cls):
    return [s for s in stmts if isinstance(s, cls)]


def _role_names(grantees):
    return {g.rolename for g in grantees}


def test_pg15_syntax_parses(stmts):
    text = MIG.read_text(encoding="utf-8")
    assert "nulls not distinct" in text and "security_invoker" in text
    assert stmts


def test_every_table_has_rls_and_revoke(stmts):
    tables = {s.relation.relname for s in _of(stmts, ast.CreateStmt)}
    assert tables == PUBLIC | PRIVATE
    rls = {s.relation.relname for s in _of(stmts, ast.AlterTableStmt)
           if any(c.subtype == enums.AlterTableType.AT_EnableRowSecurity for c in s.cmds)}
    assert rls == tables
    revoked = set()
    for g in _of(stmts, ast.GrantStmt):
        if not g.is_grant and g.privileges is None and {"anon", "authenticated"} <= _role_names(g.grantees):
            revoked |= {o.relname for o in g.objects}
    assert tables <= revoked


def test_grants_select_only_to_authenticated_never_anon(stmts):
    for g in _of(stmts, ast.GrantStmt):
        if not g.is_grant:
            continue
        roles = _role_names(g.grantees)
        assert "anon" not in roles
        if g.objtype == enums.ObjectType.OBJECT_TABLE:
            assert roles == {"authenticated"}
            assert [p.priv_name for p in g.privileges] == ["select"]
            names = {o.relname for o in g.objects}
            assert not names & PRIVATE


def test_policies(stmts):
    pols = _of(stmts, ast.CreatePolicyStmt)
    targets = [p.table.relname for p in pols]
    assert not set(targets) & PRIVATE
    assert "medicine_master_view" not in targets
    for t in PUBLIC:
        mine = [p for p in pols if p.table.relname == t]
        assert len(mine) == 1 and mine[0].cmd_name == "select"
        assert _role_names(mine[0].roles) == {"authenticated"}


def test_view_security_invoker_and_no_raw_tables(stmts):
    views = _of(stmts, ast.ViewStmt)
    assert len(views) == 1
    v = views[0]
    opts = {o.defname: o.arg for o in v.options}
    assert "security_invoker" in opts
    names = set(re.findall(r"public\.([a-z_]+)", MIG.read_text(encoding="utf-8").split("create or replace view")[1]))
    assert not names & PRIVATE


def test_no_null_inside_in_lists_and_no_functions(stmts):
    text = MIG.read_text(encoding="utf-8")
    assert not re.search(r"in\s*\([^)]*\bnull\b[^)]*\)", text.split("create or replace view")[0], re.I)
    assert not _of(stmts, ast.CreateFunctionStmt)


def test_dosage_form_check_equals_vocab():
    text = MIG.read_text(encoding="utf-8")
    m = re.search(r"dosage_form\s+text not null check \(dosage_form in \(([^)]*)\)\)", text)
    vals = set(re.findall(r"'([a-z_]+)'", m.group(1)))
    assert vals == set(vocab.dosage_form_values())
    assert len(vals) == 38


def test_trgm_guard_precedes_indexes(stmts):
    idx_do = next(i for i, s in enumerate(stmts) if isinstance(s, ast.DoStmt))
    idx_trgm = next(i for i, s in enumerate(stmts) if isinstance(s, ast.IndexStmt)
                    and "gin_trgm_ops" in str(s.indexParams[0].opclass))
    assert idx_do < idx_trgm


def test_fk_indexes_exist(stmts):
    idx = {(s.relation.relname, s.indexParams[0].name) for s in _of(stmts, ast.IndexStmt)}
    need = {("medicine_ingredients", "medicine_id"), ("medicine_products", "medicine_id"),
            ("medicine_products", "source_id"), ("medicine_prices", "medicine_id"), ("medicine_prices", "product_id"),
            ("medicine_prices", "source_id"), ("medicine_prices", "source_record_id"), ("source_records", "source_id"),
            ("source_record_links", "source_record_id"), ("source_record_links", "linked_source_record_id"),
            ("medicine_products", "product_identity_key")}
    assert need <= idx


def test_csv_columns_equal_migration_columns(stmts):
    for s in _of(stmts, ast.CreateStmt):
        t = s.relation.relname
        cols = [c.colname for c in s.tableElts if isinstance(c, ast.ColumnDef)]
        db_managed = {"created_at", "updated_at"}
        assert [c for c in cols if c not in db_managed] == TABLES[t], t


def test_view_columns_equal_csv(stmts):
    v = _of(stmts, ast.ViewStmt)[0]
    first = v.query.larg.larg if v.query.op == enums.SetOperation.SETOP_UNION else v.query
    names = []
    for rt in first.targetList:
        names.append(rt.name or rt.val.fields[-1].sval)
    assert names == MASTER_VIEW


def test_raw_formulation_check_and_link_triple():
    text = MIG.read_text(encoding="utf-8")
    assert "medicine_prices_raw_formulation_ceiling_only" in text
    assert "unique (source_record_id, linked_source_record_id, link_type)" in text
    assert re.search(r"product_identity_key\s+text not null", text)


def test_generated_column_not_in_inserts():
    assert GENERATED["medicines"] == {"is_combination"}
