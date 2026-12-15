"""Schema and book-table contracts for the WLC (Hebrew OT) build."""

from __future__ import annotations

from pathlib import Path

from gbg import books, editions, graphdef, licenses, sources

ROOT = Path(__file__).resolve().parent.parent


def _column_map(table):
    return {c.name: c for c in table.columns}


def test_wlc_token_columns_and_nullability():
    token = graphdef.by_name(editions.WLC)["token"]
    cols = _column_map(token)

    expected_not_null = {
        "morph_no": "INTEGER",
        "morph": "VARCHAR",
        "lang": "VARCHAR",
        "surface": "VARCHAR",
        "normalized": "VARCHAR",
        "surface_key": "VARCHAR",
    }
    for name, type_ in expected_not_null.items():
        assert name in cols, name
        assert cols[name].type == type_, name
        assert cols[name].nullable is False, name

    expected_nullable = {
        "stem",
        "state",
        "class",
        "conjugation",
        "greek",
        "greek_strong",
        "strong",
        "lemma",
        "lemma_key",
        "lemma_id",
    }
    for name in expected_nullable:
        assert name in cols, name
        assert cols[name].nullable is True, name

    forbidden = {
        "gcase",
        "tense",
        "voice",
        "mood",
        "degree",
        "discontinuous",
        "rule",
        "junction",
    }
    assert forbidden.isdisjoint(cols)


def test_wlc_wg_columns():
    wg = graphdef.by_name(editions.WLC)["wg"]
    cols = _column_map(wg)

    for name in ("class", "rule", "role", "articular", "clause_type"):
        assert name in cols, name
    assert "head" in cols, "head"
    assert cols["head"].type == "BOOLEAN"
    assert cols["head"].nullable is True

    forbidden = {"type", "junction", "predication", "upstream_node_id"}
    assert forbidden.isdisjoint(cols)


def test_wlc_components_are_open_and_declared():
    lock = sources.load_lock(ROOT / "sources.lock.json")
    declared = {graphdef.GBG}
    for source_name in ("macula-hebrew", "naves", "openbible-topics"):
        src = lock.source(source_name)
        declared.update(c.name for c in src.components if licenses.is_open(c.license))

    for table in graphdef.tables(editions.WLC):
        for col in table.columns:
            assert col.component in declared, (table.name, col.name, col.component)


def test_wlc_docs_have_no_greek_copy_paste():
    forbidden = ("SBLGNT", "Greek text")
    for table in graphdef.tables(editions.WLC):
        for text in (table.doc, *(c.doc for c in table.columns)):
            for phrase in forbidden:
                assert phrase not in text, (table.name, phrase)


def test_sblgnt_tables_unchanged():
    assert graphdef.tables(editions.SBLGNT) == graphdef.TABLES
    assert graphdef.by_name(editions.SBLGNT) == graphdef.BY_NAME

    token = graphdef.by_name(editions.SBLGNT)["token"]
    cols = _column_map(token)
    for name in ("gcase", "tense", "voice", "mood", "degree"):
        assert name in cols, name
    assert cols["strong"].nullable is False
    assert "morph_no" not in cols


def test_ot_books_match_wlc_numbers():
    ot = [b for b in books.BOOKS if b.corpus == "ot"]
    assert len(ot) == 39
    by_code = {b.code: b for b in ot}
    assert by_code["GEN"].num == 1
    assert by_code["RUT"].num == 8
    assert by_code["MAL"].num == 39

    for b in ot:
        assert books.by_num(b.num, editions.WLC) == b
    assert books.by_num(40, editions.WLC) is None
