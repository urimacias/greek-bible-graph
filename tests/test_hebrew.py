"""Hebrew text normalisation: identity keeps the points, the key drops them.

The two questions are the same two the Greek module asks, and conflating them
is the bug this file guards:

* **Identity** -- is this the same pointed form? -- uses :func:`hebrew.nfc`.
  Vowel points and dagesh are meaningful, so pointed strings stay distinct.

* **Lookup** -- what did the person typing without a Hebrew keyboard mean? --
  uses :func:`hebrew.search_key`. It drops points and cantillation, turns
  maqqef into a space, drops the combining grapheme joiner, and merges shin
  with sin (same base letter U+05E9).

``search_key`` exists twice: in Python, and as the SQL macro ``otg_key`` in
every built database. ``tests/test_hebrew.py`` pins the two to each other.
"""

from __future__ import annotations

import duckdb

from gbg import hebrew


def test_identity_keeps_points():
    # Dagesh + qamats vs. hiriq + dagesh + tsere: different words, same letters.
    assert hebrew.nfc("\u05d3\u05b8\u05bc\u05d1\u05b8\u05e8") != hebrew.nfc(
        "\u05d3\u05b4\u05bc\u05d1\u05bc\u05b6\u05e8"
    )


def test_key_drops_points():
    assert hebrew.search_key("\u05d3\u05b8\u05bc\u05d1\u05b8\u05e8") == "\u05d3\u05d1\u05e8"


def test_key_turns_maqqef_into_a_space():
    assert (
        hebrew.search_key("\u05d0\u05b6\u05ea\u05be\u05d4\u05b8\u05d0\u05b8\u05e8\u05b6\u05e5")
        == "\u05d0\u05ea \u05d4\u05d0\u05e8\u05e5"
    )


def test_key_drops_cgj():
    # U+034F combining grapheme joiner is not a combining mark; drop it by hand.
    assert hebrew.search_key("\u05d9\u05b0\u05e8\u05d5\u05bc\u05e9\u05c1\u05dc\u05b7\u034f\u05dd") == hebrew.search_key(
        "\u05d9\u05b0\u05e8\u05d5\u05bc\u05e9\u05c1\u05dc\u05b7\u05dd"
    )


def test_shin_and_sin_merge_in_the_key():
    # Shin dot and sin dot are different points on the same base letter.
    assert hebrew.search_key("\u05e9\u05c1") == hebrew.search_key("\u05e9\u05c2")


def test_key_collapses_spaces():
    # Maqqef to space plus the space already typed must not leave a double space.
    assert (
        hebrew.search_key("\u05d0\u05ea\u05be \u05d4\u05d0\u05e8\u05e5")
        == "\u05d0\u05ea \u05d4\u05d0\u05e8\u05e5"
    )


def test_sql_and_python_agree():
    con = duckdb.connect()
    con.execute(hebrew.SQL_KEY_MACRO)
    con.execute(hebrew.SQL_NFC_MACRO)
    cases = [
        "\u05d1\u05bc\u05b0\u05e8\u05b5\u05d0\u05e9\u05c1\u05b4\u05d9\u05ea",
        "\u05d9\u05b0\u05e8\u05d5\u05bc\u05e9\u05c1\u05dc\u05b7\u034f\u05dd",
        "\u05d0\u05b6\u05ea\u05be\u05d4\u05b8\u05d0\u05b8\u05e8\u05b6\u05e5",
        "\u05d5\u05d9\u05b9\u05bc\u05d0\u05de\u05b6\u05e8",
        "\u05c0",
        "\u05d0\u05ea\u05be \u05d4\u05d0\u05e8\u05e5",
        "\ufb2a",
    ]
    for s in cases:
        assert con.execute("SELECT otg_key(?)", [s]).fetchone()[0] == hebrew.search_key(s), s
        assert con.execute("SELECT otg_nfc(?)", [s]).fetchone()[0] == hebrew.nfc(s), s
