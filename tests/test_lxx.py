"""LXX Tier 1: Brenton text, page pointers, CLI, queries, and planted lint rules."""

from __future__ import annotations

import json
import subprocess
import sys
import unicodedata

import duckdb
import pytest

from conftest import FIXTURES, LXX_FIXTURE_LOCK, ROOT
from gbg import editions, lint, parse_lxx, sources, store

LXX_FIXTURE = FIXTURES / "lxx"
CORPUS = LXX_FIXTURE / "brenton-lxx" / "corpus" / "grc-grcbrent.txt"
VREF = LXX_FIXTURE / "brenton-lxx" / "metadata" / "vref.txt"


def _run_lxxg(*args: str) -> subprocess.CompletedProcess:
    code = ("import sys; from gbg.cli import lxxg_main; "
            "sys.exit(lxxg_main(sys.argv[1:]))")
    return subprocess.run([sys.executable, "-c", code, *args], capture_output=True,
                          text=True, cwd=ROOT)


# --- parser -----------------------------------------------------------------------

def test_parse_lxx_ruth_fixture_tokens_ids_and_punctuation():
    parsed = parse_lxx.parse(CORPUS, VREF, edition=editions.LXX)
    assert len(parsed.tokens) == 2082
    assert len({t["id"] for t in parsed.tokens}) == 2082
    assert {t["book"] for t in parsed.tokens} == {"RUT"}

    first = parsed.tokens[0]
    assert first["id"] == "lxx:RUT.1.1.w1"
    assert first["ref"] == "RUT 1:1!1"
    assert first["surface"] == "ΚΑΙ" and first["after"] == " "
    assert first["normalized"] == "ΚΑΙ"

    kritas = next(t for t in parsed.tokens if t["surface"] == "κριτὰς")
    assert kritas["ref"] == "RUT 1:1!7"
    assert kritas["after"] == ","
    assert all(not any(ch in t["surface"] for ch in ",.;·") for t in parsed.tokens)

    assert parsed.tokens[-1]["id"] == "lxx:RUT.4.22.w10"
    assert parsed.tokens[-1]["after"] == "."


def test_parse_lxx_books_filter_and_line_mismatch(tmp_path):
    full = parse_lxx.parse(CORPUS, VREF, edition=editions.LXX)
    assert parse_lxx.parse(CORPUS, VREF, edition=editions.LXX,
                           books={"RUT"}).tokens == full.tokens
    assert parse_lxx.parse(CORPUS, VREF, edition=editions.LXX,
                           books={"GEN"}).tokens == []

    text = tmp_path / "text.txt"
    vref = tmp_path / "vref.txt"
    text.write_text("Καὶ\n", encoding="utf-8")
    vref.write_text("RUT 1:1\nRUT 1:2\n", encoding="utf-8")
    with pytest.raises(parse_lxx.LxxError, match="line"):
        parse_lxx.parse(text, vref, edition=editions.LXX)


# --- fixture build and database ---------------------------------------------------

def test_lxx_fixture_manifest_counts(lxx_fixture_build):
    _, manifest = lxx_fixture_build
    assert manifest["edition"] == "lxx"
    assert manifest["generated_by"] == "lxxg build"
    assert set(manifest["sources"]) == {"brenton-lxx", "lxx-apparatus-pages"}
    rows = {name: info["rows"] for name, info in manifest["tables"].items()}
    assert rows == {
        "book": 1, "verse": 85, "token": 2082, "lemma": 0,
        "variant_unit": 0, "variant_reading": 0, "variant_witness": 0,
        "apparatus_page": 173,
    }
    assert manifest["anomalies"]["lxx.books"] == 1
    assert manifest["anomalies"]["lxx.verses"] == 85
    assert manifest["anomalies"]["lxx.tokens"] == 2082
    assert manifest["anomalies"]["apparatus.lxx_pages_mapped"] == 17


def test_lxx_fixture_database_content_and_lint(lxx_fixture_db):
    con = duckdb.connect(str(lxx_fixture_db), read_only=True)
    try:
        tables = {r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables").fetchall()}
        assert {"book", "verse", "token", "lemma", "variant_unit",
                "variant_reading", "variant_witness", "apparatus_page"} <= tables
        assert not ({"sentence", "wg", "dominance", "frame_arg", "refers_to",
                     "has_subject", "naves_topic", "openbible_topic"} & tables)

        first = con.execute(
            "SELECT id, ref, surface, after, normalized, surface_key, lemma, morph "
            "FROM token WHERE id = 'lxx:RUT.1.1.w1'").fetchone()
        assert first == ("lxx:RUT.1.1.w1", "RUT 1:1!1", "ΚΑΙ", " ",
                         "ΚΑΙ", "και", None, None)
        text = con.execute(
            "SELECT text FROM verse WHERE id = 'lxx:RUT.1.1'").fetchone()[0]
        assert text.startswith("ΚΑΙ ἐγένετο ἐν τῷ κρίνειν τοὺς κριτὰς, ")
        assert text.endswith("υἱοὶ αὐτοῦ.")
        assert con.execute("SELECT count(*) FROM lemma").fetchone()[0] == 0
        assert con.execute("SELECT count(*) FROM variant_unit").fetchone()[0] == 0

        assert con.execute("SELECT count(*) FROM apparatus_page").fetchone()[0] == 173
        assert con.execute("SELECT count(*) FROM (SELECT DISTINCT work_key, page_num "
                           "FROM apparatus_page)").fetchone()[0] == 17
        assert con.execute("SELECT count(DISTINCT verse_id) FROM apparatus_page"
                           ).fetchone()[0] == 85
        assert con.execute("SELECT count(*) FROM apparatus_page "
                           "WHERE verse_id = 'lxx:RUT.1.1'").fetchone()[0] == 2
        assert con.execute("SELECT count(*) FROM apparatus_page "
                           "WHERE verse_id = 'lxx:RUT.4.23'").fetchone()[0] == 0
    finally:
        con.close()
    assert lint.lint(lxx_fixture_db) == []


def test_lxx_fixture_matches_its_lock_and_real_lock_entries():
    lock = sources.load_lock(LXX_FIXTURE_LOCK)
    assert sources.verify_files(lock, "brenton-lxx", ROOT) == []
    assert sources.verify_files(lock, "lxx-apparatus-pages", ROOT) == []

    real = sources.load_lock(ROOT / "sources.lock.json")
    assert real.source("brenton-lxx").license == "LicenseRef-PublicDomain"
    assert real.source("lxx-apparatus-pages").local_dir == "vendor/lxx-apparatus-pages"
    assert sources.verify_files(real, "lxx-apparatus-pages", ROOT) == []
    assert store.sources_for(editions.LXX) == ("brenton-lxx", "lxx-apparatus-pages")


# --- CLI: resolve, ref, query, schema ---------------------------------------------

def test_lxxg_resolve_verses_word_ranges_and_ids(lxx_fixture_db):
    out = _run_lxxg("resolve", "--db", str(lxx_fixture_db), "Ruth 1:1", "--json")
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout)
    assert data["edition"] == "lxx"
    assert data["verses"] == ["lxx:RUT.1.1"]
    assert data["first_token"] == "lxx:RUT.1.1.w1"
    assert data["last_token"] == "lxx:RUT.1.1.w34"
    assert data["n_tokens"] == 34

    out = _run_lxxg("resolve", "--db", str(lxx_fixture_db),
                    "Ruth 1:1!2-3", "--json")
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout)
    assert (data["first_token"], data["last_token"], data["n_tokens"]) == (
        "lxx:RUT.1.1.w2", "lxx:RUT.1.1.w3", 2)

    out = _run_lxxg("resolve", "--db", str(lxx_fixture_db),
                    "lxx:RUT.1.1.w2", "--json")
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout)
    assert data["found"] is True
    assert data["ref"] == "RUT 1:1!2"
    assert data["surface"] == "ἐγένετο"
    assert data["lemma"] is None
    assert data["verse_id"] == "lxx:RUT.1.1"

    out = _run_lxxg("resolve", "--db", str(lxx_fixture_db),
                    "Ruth 1:1!99", "--json")
    assert out.returncode == 1
    assert json.loads(out.stdout)["found"] is False


def test_lxxg_ref_and_tree_refusal(lxx_fixture_db):
    out = _run_lxxg("ref", "--db", str(lxx_fixture_db),
                    "Ruth 1:1!1-3", "--tsv")
    assert out.returncode == 0, out.stderr
    lines = out.stdout.strip().splitlines()
    assert lines[0] == "id\tref\tsurface\tafter\tlemma\tmorph"
    assert len(lines) == 4
    assert lines[1].split("\t")[:3] == ["lxx:RUT.1.1.w1", "RUT 1:1!1", "ΚΑΙ"]

    out = _run_lxxg("ref", "--db", str(lxx_fixture_db), "Ruth 1:1", "--tree")
    assert out.returncode == 2
    assert "tree" in out.stderr.lower()


def test_lxxg_query_apparatus_pages_and_listing(lxx_fixture_db):
    out = _run_lxxg("query", "--db", str(lxx_fixture_db),
                    "apparatus_pages_in_passage", "--param", "scope=Ruth 1:1",
                    "--json")
    assert out.returncode == 0, out.stderr
    env = json.loads(out.stdout)
    assert env["edition"] == "lxx"
    assert env["citable"] is True and "verse_id" in env["citable_columns"]
    rows = [dict(zip(env["columns"], r)) for r in env["rows"]]
    assert [(r["work_key"], r["page_num"]) for r in rows] == [
        ("brooke_mclean_1917_jos_jdg_rut", 241), ("swete_1887_vol1", 570)]
    assert all(r["verse_id"] == "lxx:RUT.1.1" for r in rows)
    assert all(r["license"] == "LicenseRef-PublicDomain" for r in rows)

    # lemma_occurrences is compatible with lxx (empty lemma table -> zero rows).
    out = _run_lxxg("query", "--db", str(lxx_fixture_db), "lemma_occurrences",
                    "--param", "lemma=θεός", "--json")
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout)["rows"] == []

    out = _run_lxxg("query", "--db", str(lxx_fixture_db), "--list")
    assert out.returncode == 0, out.stderr
    assert "apparatus_pages_in_passage:" in out.stdout
    assert "lemma_occurrences:" in out.stdout
    assert "variants_affecting_syntax:" not in out.stdout


def test_lxx_schema_doc_is_current():
    out = _run_lxxg("schema", "--check")
    assert out.returncode == 0, out.stderr


# --- planted lint violations ------------------------------------------------------

def _fired(db) -> set[str]:
    return {v.rule for v in lint.lint(db)}


PLANTS = {
    "id-ref-mismatch":
        "UPDATE token SET ref = 'RUT 1:1!2' WHERE id = 'lxx:RUT.1.1.w1'",
    "token-order":
        "UPDATE token SET next_id = NULL WHERE id = 'lxx:RUT.1.1.w1'",
    "verse-span":
        "UPDATE verse SET n_tokens = n_tokens + 1 WHERE id = 'lxx:RUT.1.1'",
    "dangling-edge":
        "INSERT INTO apparatus_page VALUES ('test_work', 'lxx:RUT.99.99', 1, "
        "'Test', NULL, 'LicenseRef-PublicDomain')",
    "not-nfc":
        "UPDATE token SET normalized = '"
        + unicodedata.normalize("NFD", "ἐγένετο")
        + "' WHERE id = 'lxx:RUT.1.1.w2'",
    "surface-key":
        "UPDATE token SET surface_key = 'x' WHERE id = 'lxx:RUT.1.1.w1'",
    "lemma-key":
        "UPDATE token SET lemma = 'x', lemma_key = NULL, lemma_id = NULL "
        "WHERE id = 'lxx:RUT.1.1.w1'",
    "apparatus-page-valid":
        "UPDATE apparatus_page SET page_num = 0 "
        "WHERE rowid = (SELECT min(rowid) FROM apparatus_page)",
    "license-unmapped":
        "ALTER TABLE token ADD COLUMN mystery VARCHAR",
}


@pytest.mark.parametrize("rule", sorted(PLANTS))
def test_lxx_each_planted_rule_fires_alone(rule, lxx_db_copy):
    con = duckdb.connect(str(lxx_db_copy))
    con.execute(PLANTS[rule])
    con.close()
    assert _fired(lxx_db_copy) == {rule}


def _insert_variant(con) -> None:
    con.execute("INSERT INTO variant_unit VALUES (?,?,?,?,?,?,?,?,?,?)", [
        "lxx:vu:RUT.1.1.1", "lxx", "lxx:RUT.1.1",
        "lxx:RUT.1.1.w1", "lxx:RUT.1.1.w1", "at", "edition_diff",
        "ΚΑΙ", "brenton-lxx", "LicenseRef-PublicDomain"])
    con.execute("INSERT INTO variant_reading VALUES (?,?,?,?,?,?,?,?,?)", [
        "lxx:vr:RUT.1.1.1.1", "lxx:vu:RUT.1.1.1", 1, True,
        "ΚΑΙ", "ΚΑΙ", False, False, False])
    con.execute("INSERT INTO variant_witness VALUES (?,?,?,?,?,?)", [
        "lxx:vr:RUT.1.1.1.1", "brenton-lxx:Brenton", "edition",
        "Brenton", None, "direct"])


def test_lxx_variant_tables_are_linted(lxx_db_copy):
    con = duckdb.connect(str(lxx_db_copy))
    _insert_variant(con)
    con.close()
    assert lint.lint(lxx_db_copy) == []

    con = duckdb.connect(str(lxx_db_copy))
    con.execute("UPDATE variant_witness SET witness_kind = 'manuscript'")
    con.close()
    assert _fired(lxx_db_copy) == {"variant-witness-kind"}


def test_lxx_variant_base_reading_rule_is_active(lxx_db_copy):
    con = duckdb.connect(str(lxx_db_copy))
    _insert_variant(con)
    con.execute("UPDATE variant_reading SET is_base = false")
    con.close()
    assert _fired(lxx_db_copy) == {"variant-base-reading"}
