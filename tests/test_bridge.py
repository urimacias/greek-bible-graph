"""Cross-testament bridge: meta contract, sandbox, LXX equivalents, proximity."""

from __future__ import annotations

import json
import re
from pathlib import Path

import duckdb
import pytest

from conftest import FIXTURES, ROOT
from gbg import bridge, db, editions, store

PROXIMITY = FIXTURES / "hebrew" / "macula-hebrew" / store.PROXIMITY_PATH


@pytest.fixture(scope="module")
def bridge_db(fixture_db, hebrew_fixture_db, tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("bridge") / "bridge.duckdb"
    bridge.build(fixture_db, hebrew_fixture_db, PROXIMITY, out)
    return out


def _meta(db_path: Path) -> dict[str, str]:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return dict(con.execute("SELECT key, value FROM meta").fetchall())
    finally:
        con.close()


def test_bridge_is_the_bridge_edition_and_runs_in_the_sandbox(bridge_db):
    con = db.connect(bridge_db)
    try:
        assert db.edition_of(con) is None
    finally:
        con.close()

    res = db.run_query(bridge_db, "SELECT key, value FROM meta WHERE key = 'edition'")
    assert res.rows == [("edition", "bridge")]
    assert res.envelope()["edition"] == "bridge"

    with pytest.raises(db.QueryError):
        db.run_query(bridge_db, f"ATTACH '{bridge_db}' AS other")


def test_citable_recognizes_lemma_sblgnt_and_wlc_ids():
    columns = ["hebrew_lemma", "greek_lemma", "sblgnt_token", "wlc_token", "not_id"]
    rows = [("lemma:θεός", "lemma:λόγος", "sblgnt:n57001001001",
             "wlc:o080010010011", "x")]
    assert db._citable(columns, rows, None) == [
        "hebrew_lemma", "greek_lemma", "sblgnt_token", "wlc_token"]


def test_bridge_meta_contract(bridge_db):
    meta = _meta(bridge_db)
    assert set(meta) == {
        "build_id", "edition", "source_commits", "attribution",
        "unmapped_greek_strong_count",
    }
    assert meta["edition"] == "bridge"
    assert re.fullmatch(r"[0-9a-f]{16}", meta["build_id"])

    commits = json.loads(meta["source_commits"])
    assert commits["macula-greek"] and commits["macula-hebrew"]

    attribution = meta["attribution"]
    assert "MACULA Greek Linguistic Datasets" in attribution
    assert "MACULA Hebrew Linguistic Datasets" in attribution
    # Sources shared by both builds (naves, openbible-topics) appear once.
    assert attribution.count("Nave's Topical Bible") == 1
    assert attribution.count("OpenBible.info") == 1

    assert int(meta["unmapped_greek_strong_count"]) >= 0


# --- Task 9.2: lxx_equivalent -------------------------------------------------

def test_lxx_equivalent_rows(bridge_db):
    con = duckdb.connect(str(bridge_db), read_only=True)
    try:
        rows = set(con.execute(
            "SELECT hebrew_lemma, greek_lemma, greek_strong, n, tier, source "
            "FROM lxx_equivalent").fetchall())
    finally:
        con.close()
    assert ("lemma:הַ", "lemma:ὁ", "3588", 9, "data", "macula-hebrew") in rows
    assert ("lemma:אֱלֹהִים", "lemma:θεός", "2316", 3, "data", "macula-hebrew") in rows
    assert rows and all(r[4] == "data" and r[5] == "macula-hebrew" for r in rows)


def test_lxx_equivalent_lemma_columns_are_citable(bridge_db):
    res = db.run_query(
        bridge_db,
        "SELECT hebrew_lemma, greek_lemma, greek_strong, n FROM lxx_equivalent "
        "ORDER BY hebrew_lemma, greek_lemma, greek_strong")
    assert {"hebrew_lemma", "greek_lemma"} <= set(res.citable_columns)
    assert "greek_strong" not in res.citable_columns
    assert res.rows


def test_unmapped_greek_strong_count_matches_the_source_graphs(fixture_db, hebrew_fixture_db,
                                                               bridge_db):
    con = duckdb.connect()
    try:
        con.execute(f"ATTACH '{fixture_db}' AS nt (READ_ONLY)")
        con.execute(f"ATTACH '{hebrew_fixture_db}' AS ot (READ_ONLY)")
        want = con.execute(
            "SELECT count(DISTINCT t.greek_strong) FROM ot.main.token t "
            "WHERE t.greek_strong IS NOT NULL AND t.greek_strong <> '' "
            "AND t.greek_strong NOT IN (SELECT unnest(strongs) FROM nt.main.lemma)"
        ).fetchone()[0]
    finally:
        con.close()
    meta = _meta(bridge_db)
    assert "unmapped_greek_strong_count" in meta
    assert int(meta["unmapped_greek_strong_count"]) == want


def test_build_id_is_deterministic_across_two_builds(fixture_db, hebrew_fixture_db, tmp_path):
    first = bridge.build(fixture_db, hebrew_fixture_db, PROXIMITY, tmp_path / "a" / "bridge.duckdb")
    second = bridge.build(fixture_db, hebrew_fixture_db, PROXIMITY, tmp_path / "b" / "bridge.duckdb")
    assert first["build_id"] == second["build_id"]
    assert len(first["build_id"]) == 16
    assert _meta(tmp_path / "a" / "bridge.duckdb")["build_id"] == first["build_id"]
    assert _meta(tmp_path / "b" / "bridge.duckdb")["build_id"] == second["build_id"]


# --- Task 9.3: cross_language_proximity ---------------------------------------

def _write_proximity(path: Path, rows: list[tuple[str, str, float]]) -> Path:
    lines = ["StrongNumberX1\tStrongNumberX2\tDistance"]
    lines += [f"{a}\t{b}\t{d}" for a, b, d in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _proximity_rows(db_path: Path) -> list[tuple]:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return con.execute(
            "SELECT hebrew_lemma, greek_lemma, ot_strong, nt_strong, distance, tier, source "
            "FROM cross_language_proximity "
            "ORDER BY hebrew_lemma, greek_lemma, ot_strong, nt_strong, distance").fetchall()
    finally:
        con.close()


def test_cross_language_proximity_suffixes_orientation_and_same_language(
        fixture_db, hebrew_fixture_db, tmp_path):
    prox = _write_proximity(tmp_path / "Proximity.tsv", [
        ("H871", "G2316", 0.99),    # base code must not match suffixed H871a
        ("H871a", "G2316", 0.41),   # suffixed OT code matches exactly
        ("H430", "G2316", 0.20),    # H-G orientation
        ("G1473", "H589", 0.25),    # G-H orientation
        ("H430", "H589", 0.10),     # same language: dropped
        ("G2316", "G846", 0.10),    # same language: dropped
    ])
    out = tmp_path / "bridge.duckdb"
    bridge.build(fixture_db, hebrew_fixture_db, prox, out)
    rows = _proximity_rows(out)
    by_pair = {(r[2], r[3]): r for r in rows}

    assert ("H871a", "G2316") in by_pair
    assert by_pair[("H871a", "G2316")][:2] == ("lemma:בְּ", "lemma:θεός")
    assert by_pair[("H871a", "G2316")][4] == pytest.approx(0.41)
    assert all(r[2] != "H871" for r in rows)

    assert by_pair[("H430", "G2316")][:2] == ("lemma:אֱלֹהִים", "lemma:θεός")
    assert by_pair[("H430", "G2316")][4] == pytest.approx(0.20)
    assert by_pair[("H589", "G1473")][:2] == ("lemma:אֲנִי", "lemma:ἐγώ")
    assert by_pair[("H589", "G1473")][4] == pytest.approx(0.25)

    assert all(r[2][0] in "HA" and r[3].startswith("G") for r in rows)
    assert all(r[5] == "data" and r[6] == "macula-hebrew" for r in rows)


def test_cross_language_proximity_aramaic_pair(fixture_db, hebrew_db_copy, tmp_path):
    con = duckdb.connect(str(hebrew_db_copy))
    try:
        token_id = con.execute(
            "SELECT id FROM token WHERE lemma_id = 'lemma:הוּא' ORDER BY id LIMIT 1").fetchone()[0]
        con.execute("UPDATE token SET lang = 'A', strong = '0001' WHERE id = ?", [token_id])
    finally:
        con.close()
    prox = _write_proximity(tmp_path / "Proximity.tsv", [("A1", "G2316", 0.33)])
    out = tmp_path / "bridge.duckdb"
    bridge.build(fixture_db, hebrew_db_copy, prox, out)
    rows = _proximity_rows(out)
    assert any(r[:4] == ("lemma:הוּא", "lemma:θεός", "A1", "G2316") for r in rows)
    match = [r for r in rows if r[2:4] == ("A1", "G2316")]
    assert len(match) == 1
    assert match[0][4] == pytest.approx(0.33)
    assert match[0][5:] == ("data", "macula-hebrew")
