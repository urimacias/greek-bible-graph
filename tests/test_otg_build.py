"""Schema and book-table contracts for the WLC (Hebrew OT) build."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import duckdb
import pytest

from conftest import FIXTURES, HEBREW_FIXTURE_LOCK
from gbg import (books, cli, editions, graphdef, licenses, lint, manifest, parse_tsv, queries,
                 sources, store)

ROOT = Path(__file__).resolve().parent.parent

#: Upstream WLC TSV fields the build reads (see rows.FIELDS_HE).
WLC_TSV_FIELDS = (
    "ref", "class", "pos", "type", "english", "gloss", "text", "after", "lemma",
    "strongnumberx", "morph", "person", "number", "gender", "stem", "state", "lang",
    "greek", "greekstrong", "frame", "subjref", "participantref",
)


def _column_map(table):
    return {c.name: c for c in table.columns}


def _run_query(db, name, **params):
    res = queries.run_saved(ROOT, db, name, {k: str(v) for k, v in params.items()},
                            limit=10_000)
    return [dict(zip(res.columns, r)) for r in res.rows]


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


def test_hebrew_fixture_manifest_matches_committed(hebrew_fixture_build):
    assert manifest.serialize(hebrew_fixture_build[1]) == (
        FIXTURES / "hebrew" / "build-manifest-otg.json").read_text(encoding="utf-8")


def test_hebrew_fixture_wlc_anomaly_counts(hebrew_fixture_build):
    anomalies = hebrew_fixture_build[1]["anomalies"]
    expected = {
        "token.elided_article": 2,
        "wg.compound_c": 5,
        "frame_arg.dangling_dst_dropped": 3,
        "has_subject.dangling_dst_dropped": 1,
        "refers_to.dangling_dst_dropped": 0,
        "verse.word_gaps": 1,
    }
    assert {key: anomalies[key] for key in expected} == expected


def test_hebrew_fixture_pins_all_required_wlc_anomaly_keys(hebrew_fixture_build):
    fixture_manifest = json.loads(
        (FIXTURES / "hebrew" / "build-manifest-otg.json").read_text(encoding="utf-8"))
    summary_keys = {
        key for key in fixture_manifest["anomalies"]
        if key.startswith(("lemma_proximity.", "naves.", "openbible."))
    }
    required = set(store._WLC_ANOMALY_KEYS) | summary_keys
    anomalies = hebrew_fixture_build[1]["anomalies"]
    missing = required - anomalies.keys()
    assert not missing, sorted(missing)


def test_hebrew_fixture_elided_article_tokens(hebrew_fixture_db):
    con = duckdb.connect(str(hebrew_fixture_db), read_only=True)
    try:
        rows = con.execute(
            "SELECT xml_id, surface, class FROM token "
            "WHERE surface = '' AND class = 'art' ORDER BY id").fetchall()
    finally:
        con.close()
    assert len(rows) == 2
    assert all(xml_id.endswith("ה") and surface == "" and cls == "art"
               for xml_id, surface, cls in rows)


def test_hebrew_fixture_lemma_proximity_is_nonempty(hebrew_fixture_db):
    con = duckdb.connect(str(hebrew_fixture_db), read_only=True)
    try:
        count = con.execute("SELECT count(*) FROM lemma_proximity").fetchone()[0]
    finally:
        con.close()
    assert count > 0


def test_hebrew_fixture_topic_verses_resolve_to_rut_1(hebrew_fixture_db):
    con = duckdb.connect(str(hebrew_fixture_db), read_only=True)
    try:
        for table in ("naves_topic_verse", "openbible_topic_verse"):
            dsts = [r[0] for r in
                    con.execute(f'SELECT dst FROM "{table}"').fetchall()]
            assert dsts, table
            assert all(dst.startswith("wlc:RUT.1.") for dst in dsts), table
    finally:
        con.close()


def test_queries_load_all_filters_by_edition():
    wlc = queries.load_all(ROOT, edition=editions.WLC)
    assert "subject_lemma_tree_ot" in wlc
    assert "subject_lemma_tree" not in wlc

    sblgnt = queries.load_all(ROOT, edition=editions.SBLGNT)
    assert "subject_lemma_tree" in sblgnt
    assert "subject_lemma_tree_ot" not in sblgnt


def test_subject_lemma_tree_ot_runs_on_hebrew_fixture(hebrew_fixture_db):
    rows = _run_query(hebrew_fixture_db, "subject_lemma_tree_ot", lemma="נׇעֳמִי")
    assert rows
    assert all(r["verb_id"].startswith("wlc:") for r in rows)
    assert all(r["subject_id"].startswith("wlc:") for r in rows)

    scoped = _run_query(hebrew_fixture_db, "subject_lemma_tree_ot",
                        lemma="נׇעֳמִי", scope="Ruth 1:8-11")
    assert scoped == [r for r in rows
                      if r["verb_ref"].split("!")[0] in
                      ("RUT 1:8", "RUT 1:9", "RUT 1:10", "RUT 1:11")]
    assert scoped and len(scoped) < len(rows)


def test_verify_files_only_paths_filters_missing_and_corrupt(tmp_path):
    a_body, b_body = b"alpha\n", b"beta\n"
    src = tmp_path / "src"
    (src / "data").mkdir(parents=True)
    (src / "data" / "a.tsv").write_bytes(a_body)
    lock_path = tmp_path / "sources.lock.json"
    lock_path.write_text(json.dumps({"sources": {"demo": {
        "repo": "https://example.org/demo", "commit": "abc123",
        "raw_url": "https://example.org/{commit}/{path}",
        "license": "CC-BY-4.0", "attribution": "Demo data", "local_dir": "src",
        "files": [
            {"path": "data/a.tsv", "sha256": hashlib.sha256(a_body).hexdigest(),
             "bytes": len(a_body)},
            {"path": "data/b.tsv", "sha256": hashlib.sha256(b_body).hexdigest(),
             "bytes": len(b_body)},
        ],
        "components": {"core": {"fields": ["x"], "license": "CC-BY-4.0",
                                "attribution": "core"}},
    }}}), encoding="utf-8")
    lock = sources.load_lock(lock_path)

    assert sources.verify_files(lock, "demo", tmp_path, only_paths={"data/a.tsv"}) == []
    assert sources.verify_files(lock, "demo", tmp_path, only_paths={"data/b.tsv"})

    (src / "data" / "a.tsv").write_bytes(b"tampered\n")
    assert sources.verify_files(lock, "demo", tmp_path, only_paths={"data/a.tsv"})


def test_parse_tsv_read_ref_prefixes_filters_rows(tmp_path):
    header = ["xml:id", *WLC_TSV_FIELDS]
    records = [
        {"xml:id": "o080010010011", "ref": "RUT 1:1!1", "class": "cj", "text": "וַ",
         "lemma": "וְ"},
        {"xml:id": "o010010010011", "ref": "GEN 1:1!1", "class": "pp", "text": "בְּ",
         "lemma": "בְּ"},
    ]
    lines = ["\t".join(header)]
    lines += ["\t".join(rec.get(c, "") for c in header) for rec in records]
    tsv_path = tmp_path / "macula-hebrew.tsv"
    tsv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    got, _ignored = parse_tsv.read(tsv_path, set(), edition=editions.WLC,
                                   ref_prefixes=("RUT ",))
    assert set(got) == {"o080010010011"}


@pytest.mark.parametrize("argv", [
    ["build", "--books", "BAD"],
    ["build", "--books", "MAT"],
    ["build", "--books", "RUT", "--check"],
    ["build", "--books", "RUT", "--record"],
])
def test_otg_cli_books_validation_and_mode_refusal(tmp_path, argv):
    assert cli.otg_main([*argv, "--root", str(tmp_path)]) == cli.EXIT_USAGE


def test_store_build_books_subset_ruth_fixture(tmp_path):
    out = tmp_path / "out"
    store.build(HEBREW_FIXTURE_LOCK, ROOT, out, edition=editions.WLC,
                books={"RUT"}, log=lambda *_: None)

    db = out / "otg.duckdb"
    con = duckdb.connect(str(db), read_only=True)
    try:
        book_ids = [r[0] for r in con.execute("SELECT id FROM book").fetchall()]
    finally:
        con.close()
    assert book_ids == ["wlc:RUT"]
    assert lint.lint(db) == []
