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
