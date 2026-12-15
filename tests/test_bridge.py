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
