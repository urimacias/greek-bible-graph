import json
import subprocess
import sys

import duckdb
import pytest

from conftest import ROOT
from gbg import db, editions, refs, resolve


@pytest.fixture
def con(fixture_db):
    c = db.connect(fixture_db)
    yield c
    c.close()


def test_single_chapter_verse(con):
    r = resolve.resolve(con, "Phlm 10")
    assert r.found and r.verses == ["sblgnt:PHM.1.10"] and r.sbl == "Phlm 10"


def test_whole_book_and_ranges(con):
    assert len(resolve.resolve(con, "Phlm").verses) == 25
    assert resolve.resolve(con, "Phlm 1-3").verses == [f"sblgnt:PHM.1.{v}" for v in (1, 2, 3)]
    assert resolve.resolve(con, "2 John 12-13").verses == ["sblgnt:2JN.1.12", "sblgnt:2JN.1.13"]


def test_token_bounds(con):
    r = resolve.resolve(con, "Phlm 1-2")
    assert (r.first_token, r.last_token, r.n_tokens) == (
        "sblgnt:n57001001001", "sblgnt:n57001002015", 29)


def test_ids_resolve_in_reverse(con):
    r = resolve.resolve(con, "sblgnt:n57001010007")
    assert r.found and r.extra["surface"] == "ὃν" and r.extra["verse_id"] == "sblgnt:PHM.1.10"


def test_absent_is_not_an_error_but_not_found(con):
    assert not resolve.resolve(con, "Phlm 26").found
    r = resolve.resolve(con, "Rom 1:1")  # a real book, not in the fixture edition
    assert not r.found and "not in this edition" in r.missing[0]


def test_partial_verse_is_flagged(con):
    assert resolve.resolve(con, "Phlm 10a").partial


def test_lemma(con):
    r = resolve.resolve(con, "lemma:θεός")
    assert r.found and r.n_tokens == 7
    assert not resolve.resolve(con, "lemma:Ἰερουσαλήμ").found  # not in Phlm / 2-3 John


def test_malformed_raises(con):
    with pytest.raises(refs.RefError):
        resolve.resolve(con, "Jud 3")


@pytest.mark.parametrize("ref,code", [("Phlm 10", 0), ("Phlm 26", 1), ("Jud 3", 2)])
def test_cli_exit_codes(fixture_db, ref, code):
    out = subprocess.run([sys.executable, "-m", "gbg", "resolve", "--db", str(fixture_db), ref,
                          "--json"], capture_output=True, text=True, cwd=ROOT)
    assert out.returncode == code, out.stdout + out.stderr
    if code == 0:
        data = json.loads(out.stdout)
        assert data["verses"] == ["sblgnt:PHM.1.10"] and data["build_id"]


def test_wlc_word_range_returns_all_morphs_and_token_id_returns_one_morph(tmp_path):
    path = tmp_path / "ot.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE meta (key VARCHAR PRIMARY KEY, value VARCHAR NOT NULL)")
    con.execute("CREATE TABLE book (id VARCHAR PRIMARY KEY, code VARCHAR, num INTEGER, "
                "name VARCHAR, sbl VARCHAR, ord INTEGER, n_chapters INTEGER, "
                "n_verses INTEGER, n_tokens INTEGER)")
    con.execute("CREATE TABLE verse (id VARCHAR PRIMARY KEY, book_id VARCHAR, "
                "chapter INTEGER, verse INTEGER, ord INTEGER, first_token VARCHAR, "
                "last_token VARCHAR, n_tokens INTEGER, text VARCHAR)")
    con.execute("CREATE TABLE token (id VARCHAR PRIMARY KEY, xml_id VARCHAR, ref VARCHAR, "
                "book_id VARCHAR, verse_id VARCHAR, ord INTEGER, chapter INTEGER, "
                "verse INTEGER, word INTEGER, morph_no INTEGER, surface VARCHAR, "
                "lemma VARCHAR)")
    con.execute("CREATE TABLE lemma (id VARCHAR PRIMARY KEY, lemma VARCHAR, key VARCHAR, "
                "n_tokens INTEGER, strongs VARCHAR)")
    con.execute("INSERT INTO meta VALUES ('edition', 'wlc')")
    con.execute("INSERT INTO book VALUES ('wlc:RUT', 'RUT', 8, 'Ruth', 'Ruth', 8, 4, 85, 2)")
    con.execute("INSERT INTO verse VALUES ('wlc:RUT.1.1', 'wlc:RUT', 1, 1, 1, "
                "'wlc:o080010010011', 'wlc:o080010010012', 2, 'RUT 1:1')")
    con.execute("INSERT INTO token VALUES "
                "('wlc:o080010010011', 'o080010010011', 'RUT 1:1!1', 'wlc:RUT', "
                "'wlc:RUT.1.1', 1, 1, 1, 1, 1, 'בְּ', 'בְּ'), "
                "('wlc:o080010010012', 'o080010010012', 'RUT 1:1!1', 'wlc:RUT', "
                "'wlc:RUT.1.1', 2, 1, 1, 1, 2, 'רֵאשִׁית', 'רֵאשִׁית')")
    con.close()

    c = db.connect(path)
    try:
        r_word = resolve.resolve(c, "Ruth 1:1!1")
        assert r_word.found
        assert r_word.first_token == "wlc:o080010010011"
        assert r_word.last_token == "wlc:o080010010012"
        assert r_word.n_tokens == 2

        r_morph = resolve.resolve(c, "wlc:o080010010011")
        assert r_morph.found
        assert r_morph.first_token == "wlc:o080010010011"
        assert r_morph.last_token == "wlc:o080010010011"
        assert r_morph.n_tokens == 1

        assert r_word.as_dict("b1", {}, edition=editions.WLC)["edition"] == "wlc"
    finally:
        c.close()
