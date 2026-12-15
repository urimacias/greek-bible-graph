"""One planted violation per WLC rule, and it fires alone."""

from __future__ import annotations

import unicodedata

import duckdb
import pytest

from gbg import lint

FIRST = "wlc:o080010010011"
FIRST_SHIFTED = "wlc:o080010010001"


def fired(db) -> set[tuple[str, str]]:
    return {(v.file, v.rule) for v in lint.lint(db)}


def plant_dangling_frame_arg(con):
    con.execute("UPDATE frame_arg SET dst = 'wlc:o080990990991' "
                "WHERE rowid = (SELECT min(rowid) FROM frame_arg WHERE dst IS NOT NULL)")


def _rename_token(con, old_id: str, new_id: str) -> None:
    con.execute("UPDATE token SET id = ?, xml_id = ? WHERE id = ?",
                [new_id, new_id.removeprefix("wlc:"), old_id])
    refs = {
        "token": ("next_id",),
        "verse": ("first_token", "last_token"),
        "sentence": ("first_token", "last_token"),
        "wg": ("first_token", "last_token"),
        "dominance": ("token_id",),
        "refers_to": ("src", "dst"),
        "has_subject": ("src", "dst"),
        "frame_arg": ("src", "dst"),
    }
    for table, cols in refs.items():
        for col in cols:
            con.execute(f'UPDATE "{table}" SET "{col}" = ? WHERE "{col}" = ?',
                        [new_id, old_id])


def plant_non_monotonic_word(con):
    _rename_token(con, FIRST, FIRST_SHIFTED)
    con.execute("UPDATE token SET ref = 'RUT 1:1!0', word = 0 WHERE id = ?",
                [FIRST_SHIFTED])


def plant_morph_ord(con):
    token_id, xml_id, morph_no = con.execute("""
        SELECT t.id, t.xml_id, t.morph_no
        FROM token t
        JOIN (SELECT ref FROM token GROUP BY ref HAVING count(*) = 1) one
          ON one.ref = t.ref
        WHERE t.surface <> '' AND t.morph_no = 1
        ORDER BY t.ord LIMIT 1""").fetchone()
    new_morph_no = morph_no + 1
    new_xml_id = xml_id[:-len(str(morph_no))] + str(new_morph_no)
    new_id = f"wlc:{new_xml_id}"
    _rename_token(con, token_id, new_id)
    con.execute("UPDATE token SET morph_no = ? WHERE id = ?", [new_morph_no, new_id])


def plant_surface_key(con):
    con.execute("UPDATE token SET surface_key = 'x' WHERE id = ?", [FIRST])


def plant_lemma_key(con):
    con.execute("UPDATE token SET lemma_key = 'x' WHERE id = ?", [FIRST])


def plant_lang_value(con):
    con.execute("UPDATE token SET lang = 'X' WHERE id = ?", [FIRST])


def plant_sdbh_license(con):
    con.execute("ALTER TABLE token ADD COLUMN sdbh VARCHAR")


def plant_non_nfc_lemma(con):
    token_id, lemma = con.execute(
        "SELECT id, lemma FROM token WHERE lemma IS NOT NULL ORDER BY id LIMIT 1").fetchone()
    bad = unicodedata.normalize("NFD", lemma)
    if bad == lemma:
        # Hebrew points do not compose canonically; add a precomposed vowel.
        bad = unicodedata.normalize("NFD", lemma + "\u00e9")
    assert unicodedata.normalize("NFC", bad) != bad
    con.execute("UPDATE token SET lemma = ?, lemma_key = otg_key(?) WHERE id = ?",
                [bad, bad, token_id])


def plant_id_ref_mismatch(con):
    con.execute("UPDATE token SET xml_id = xml_id || 'ה' WHERE id = ?", [FIRST])


PLANTS = {
    ("frame_arg", "dangling-edge"): plant_dangling_frame_arg,
    ("verse", "token-order"): plant_non_monotonic_word,
    ("token", "morph-ord"): plant_morph_ord,
    ("token", "surface-key"): plant_surface_key,
    ("token", "lemma-key"): plant_lemma_key,
    ("token", "lang-value"): plant_lang_value,
    ("token", "not-nfc"): plant_non_nfc_lemma,
    ("token", "id-ref-mismatch"): plant_id_ref_mismatch,
    ("token.sdbh", "license-not-open"): plant_sdbh_license,
}


def test_clean_hebrew_fixture_passes(hebrew_fixture_db):
    con = duckdb.connect(str(hebrew_fixture_db), read_only=True)
    try:
        elided = con.execute(
            "SELECT count(*) FROM token WHERE surface = '' AND class = 'art' "
            "AND xml_id LIKE '%ה'").fetchone()[0]
    finally:
        con.close()
    assert elided == 2
    assert lint.lint(hebrew_fixture_db) == []


@pytest.mark.parametrize("expected", sorted(PLANTS))
def test_each_rule_fires_alone(expected, hebrew_db_copy):
    con = duckdb.connect(str(hebrew_db_copy))
    PLANTS[expected](con)
    con.close()
    assert fired(hebrew_db_copy) == {expected}
