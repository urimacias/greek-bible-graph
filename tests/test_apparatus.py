"""SBLGNT critical apparatus: parser, fixture DB, saved queries and lint rules."""

from __future__ import annotations

import duckdb

from conftest import ROOT
from gbg import editions, ids, lint, parse_apparatus, queries


def _tok(book: str, num: int, ch: int, v: int, w: int, surface: str) -> dict:
    xml_id = f"n{num:02d}{ch:03d}{v:03d}{w:03d}"
    return {"id": f"sblgnt:{xml_id}", "xml_id": xml_id, "book": book,
            "chapter": ch, "verse": v, "word": w, "surface": surface}


def _parse_xml(tmp_path, xml: str, tokens: list[dict]) -> parse_apparatus.Apparatus:
    p = tmp_path / "apparatus.xml"
    p.write_text(xml, encoding="utf-8")
    return parse_apparatus.parse([p], tokens, editions.SBLGNT)


def _readings(parsed: parse_apparatus.Apparatus, unit_id: str) -> list[dict]:
    return sorted((r for r in parsed.readings if r["unit_id"] == unit_id),
                  key=lambda r: r["reading_ord"])


def _sigl(a: parse_apparatus.Apparatus, reading_id: str) -> list[str]:
    return [w["siglum"] for w in a.witnesses if w["reading_id"] == reading_id]


# --- parse_apparatus unit tests ---------------------------------------------------

def test_parse_substitution_and_base_witnesses(tmp_path):
    tokens = [
        _tok("PHM", 57, 1, 2, 1, "καὶ"),
        _tok("PHM", 57, 1, 2, 2, "Ἀπφίᾳ"),
        _tok("PHM", 57, 1, 2, 3, "τῇ"),
        _tok("PHM", 57, 1, 2, 4, "ἀδελφῇ"),
    ]
    parsed = _parse_xml(tmp_path, """<book>
<book-name>ΠΡΟΣ ΦΙΛΗΜΟΝΑ</book-name>
<verse>Philemon 1:2</verse>
<note>1:2 ἀδελφῇ WH Treg NA28\u00a0]\u00a0ἀγαπητῇ RP</note>
</book>""", tokens)
    assert parsed.anomalies["apparatus.unaligned_units"] == 0
    assert len(parsed.units) == 1
    u = parsed.units[0]
    assert u["id"] == "sblgnt:vu:PHM.1.2.1"
    assert u["verse_id"] == "sblgnt:PHM.1.2"
    assert u["start_token_id"] == u["end_token_id"] == "sblgnt:n57001002004"
    assert (u["anchor_pos"], u["unit_type"]) == ("at", "substitution")
    assert u["base_text"] == "ἀδελφῇ"
    assert u["source_dataset"] == "sblgnt-apparatus" and u["license"] == "CC-BY-4.0"
    readings = _readings(parsed, u["id"])
    assert [(r["reading_ord"], r["is_base"], r["reading_text"]) for r in readings] == [
        (1, True, "ἀδελφῇ"), (2, False, "ἀγαπητῇ")]
    assert set(_sigl(parsed, readings[0]["id"])) == {"SBL", "WH", "Treg", "NA28"}
    assert _sigl(parsed, readings[1]["id"]) == ["RP"]
    assert readings[1]["lemma_impact"] and readings[1]["morph_impact"]


def test_parse_omission_addition_and_transposition(tmp_path):
    tokens = [
        _tok("PHM", 57, 1, 6, 1, "τοῦ"), _tok("PHM", 57, 1, 6, 2, "Χριστόν"),
        _tok("PHM", 57, 1, 9, 1, "Χριστοῦ"), _tok("PHM", 57, 1, 9, 2, "Ἰησοῦ"),
        _tok("PHM", 57, 1, 10, 1, "δεσμοῖς"),
    ]
    xml = """<book>
<verse>Philemon 1:6</verse>
<note>6 τοῦ WH NA28 RP ] – Treg</note>
<note>• Χριστόν WH Treg NA28 ] + Ἰησοῦν RP</note>
<verse>Philemon 1:9</verse>
<note>9 Χριστοῦ Ἰησοῦ WH Treg NA28 ] Ἰησοῦ Χριστοῦ RP</note>
<verse>Philemon 1:10</verse>
<note>10 δεσμοῖς WH Treg NA28 ] + μου RP</note>
</book>"""
    parsed = _parse_xml(tmp_path, xml, tokens)
    by_id = {u["id"]: u for u in parsed.units}
    omission = by_id["sblgnt:vu:PHM.1.6.1"]
    addition = by_id["sblgnt:vu:PHM.1.6.2"]
    transposition = by_id["sblgnt:vu:PHM.1.9.1"]
    assert omission["unit_type"] == "omission" and omission["anchor_pos"] == "at"
    assert _readings(parsed, omission["id"])[1]["reading_text"] == ""
    assert addition["unit_type"] == "addition" and addition["anchor_pos"] == "after"
    assert addition["end_token_id"] is None
    assert _readings(parsed, addition["id"])[1]["reading_text"] == "Ἰησοῦν"
    assert transposition["unit_type"] == "transposition"
    assert transposition["start_token_id"] == "sblgnt:n57001009001"
    assert transposition["end_token_id"] == "sblgnt:n57001009002"
    alt = _readings(parsed, transposition["id"])[1]
    assert alt["reading_text"] == "Ἰησοῦ Χριστοῦ"
    assert not alt["lemma_impact"] and not alt["morph_impact"]
    # The 1:6 addition is a second unit in the same verse and gets ord 2.
    assert addition["id"].endswith(".6.2")


def test_parse_ellipsis_span_anchors_start_and_end(tmp_path):
    tokens = [
        _tok("PHM", 57, 1, 12, 1, "ὃν"), _tok("PHM", 57, 1, 12, 2, "ἀνέπεμψά"),
        _tok("PHM", 57, 1, 12, 3, "σοι"), _tok("PHM", 57, 1, 12, 4, "αὐτόν"),
        _tok("PHM", 57, 1, 12, 5, "τοῦτ"), _tok("PHM", 57, 1, 12, 6, "ἔστιν"),
        _tok("PHM", 57, 1, 12, 7, "τὰ"), _tok("PHM", 57, 1, 12, 8, "ἐμὰ"),
        _tok("PHM", 57, 1, 12, 9, "σπλάγχνα"),
    ]
    parsed = _parse_xml(tmp_path, """<book>
<verse>Philemon 1:12</verse>
<note>12 σοι αὐτόν … σπλάγχνα WH Treg NA28 ] σὺ δὲ αὐτόν … σπλάγχνα προσλαβοῦ RP</note>
</book>""", tokens)
    [u] = parsed.units
    assert u["unit_type"] == "substitution"
    assert u["start_token_id"] == "sblgnt:n57001012003"
    assert u["end_token_id"] == "sblgnt:n57001012009"
    assert u["base_text"] == "σοι αὐτόν … σπλάγχνα"
    readings = _readings(parsed, u["id"])
    assert readings[1]["reading_text"] == "σὺ δὲ αὐτόν … σπλάγχνα προσλαβοῦ"


def test_parse_occurrence_markers_disambiguate_repeated_words(tmp_path):
    tokens = [
        _tok("1CO", 46, 12, 10, 1, "ἄλλῳ"),
        _tok("1CO", 46, 12, 10, 4, "ἄλλῳ"),
        _tok("1CO", 46, 12, 10, 6, "ἄλλῳ"),
        _tok("1CO", 46, 12, 10, 12, "ἄλλῳ"),
    ]
    parsed = _parse_xml(tmp_path, """<book>
<verse>1 Corinthians 12:10</verse>
<note>10 ⸀ἄλλῳ Holmes ] + δὲ WH Treg NA28 RP</note>
<note>• ⸁ἄλλῳ Treg ] + δὲ WH NA28 RP</note>
<note>• ⸀1 ἄλλῳ Treg ] + δὲ WH NA28 RP</note>
<note>• ⸀2 ἄλλῳ Holmes ] + δὲ WH Treg NA28 RP</note>
</book>""", tokens)
    assert [u["start_token_id"] for u in parsed.units] == [
        "sblgnt:n46012010001", "sblgnt:n46012010004",
        "sblgnt:n46012010006", "sblgnt:n46012010012"]
    assert [u["base_text"] for u in parsed.units] == ["ἄλλῳ"] * 4


def test_parse_multiword_markers_and_deterministic_ids(tmp_path):
    tokens = [
        _tok("1CO", 46, 13, 2, 1, "καὶ"), _tok("1CO", 46, 13, 2, 2, "ἐὰν"),
        _tok("1CO", 46, 13, 2, 6, "καὶ"), _tok("1CO", 46, 13, 2, 7, "ἐὰν"),
    ]
    xml = """<book>
<verse>1 Corinthians 13:2</verse>
<note>13:2 ⸂καὶ ἐὰν⸃ Treg NA28 RP ] κἂν WH</note>
<note>• ⸄καὶ ἐὰν⸅ NA28 RP ] κἂν WH Treg</note>
</book>"""
    first = _parse_xml(tmp_path, xml, tokens)
    second = _parse_xml(tmp_path, xml, tokens)
    assert first.units == second.units
    assert first.readings == second.readings
    assert first.witnesses == second.witnesses
    assert [u["start_token_id"] for u in first.units] == [
        "sblgnt:n46013002001", "sblgnt:n46013002006"]
    assert [u["id"] for u in first.units] == [
        "sblgnt:vu:1CO.13.2.1", "sblgnt:vu:1CO.13.2.2"]


def test_parse_witness_quirks_brackets_margin_and_em(tmp_path):
    tokens = [
        _tok("2CO", 47, 5, 17, 1, "εἰ"), _tok("2CO", 47, 5, 17, 2, "πάντες"),
    ]
    parsed = _parse_xml(tmp_path, """<book>
<verse>2 Corinthians 5:17</verse>
<note>17 εἰ WHmarg Treg ⟦WH⟧ ] + τις Holmes em NA28 RP</note>
</book>""", tokens)
    [u] = parsed.units
    assert u["unit_type"] == "addition"
    base = _readings(parsed, u["id"])[0]
    alt = _readings(parsed, u["id"])[1]
    base_support = {w["siglum"]: w["support_type"] for w in parsed.witnesses
                    if w["reading_id"] == base["id"]}
    alt_support = {w["siglum"]: w["support_type"] for w in parsed.witnesses
                   if w["reading_id"] == alt["id"]}
    assert base_support["WHmarg"] == "margin"
    assert base_support["WH"] == "bracketed"
    assert base_support["SBL"] == "direct"
    assert alt["reading_text"] == "τις"
    assert {"Holmes", "NA28", "RP"} <= set(alt_support)
    assert all(w["witness_kind"] == "edition" for w in parsed.witnesses)
    assert all(w["date_range"] is None for w in parsed.witnesses)


# --- fixture DB -------------------------------------------------------------------

def _count(con, sql: str, params=()):
    return con.execute(sql, list(params)).fetchone()[0]


def test_fixture_apparatus_counts_and_ids(fixture_build, fixture_db):
    _, manifest = fixture_build
    assert manifest["anomalies"]["apparatus.units"] == 41
    assert manifest["anomalies"]["apparatus.unaligned_units"] == 0
    con = duckdb.connect(str(fixture_db), read_only=True)
    try:
        assert _count(con, "SELECT count(*) FROM variant_unit") == 41
        assert _count(con, "SELECT count(*) FROM variant_reading") == 82
        assert _count(con, "SELECT count(*) FROM variant_witness") == 209
        by_book = con.execute("""
            SELECT split_part(id, '.', 1), count(*) FROM variant_unit
            GROUP BY 1 ORDER BY 1""").fetchall()
        assert [(x.replace("sblgnt:vu:", ""), n) for x, n in by_book] == [
            ("2JN", 14), ("3JN", 10), ("PHM", 17)]
        types = dict(con.execute(
            "SELECT unit_type, count(*) FROM variant_unit GROUP BY 1").fetchall())
        assert types == {"substitution": 23, "addition": 8,
                         "transposition": 7, "omission": 3}
        assert _count(con, """
            SELECT count(*) FROM variant_reading WHERE is_base AND reading_ord = 1""") == 41
        assert _count(con, """
            SELECT count(*) FROM variant_reading r
            WHERE r.is_base AND NOT EXISTS (
                SELECT 1 FROM variant_witness w
                WHERE w.reading_id = r.id AND w.siglum = 'SBL')""") == 0
        assert _count(con, """
            SELECT count(DISTINCT unit_id) FROM variant_reading
            WHERE syntax_impact_flag""") == 35
        assert _count(con, """
            SELECT count(*) FROM variant_reading WHERE syntax_impact_flag""") == 70
        unit = con.execute("""
            SELECT id, start_token_id, end_token_id, unit_type
            FROM variant_unit WHERE id = 'sblgnt:vu:PHM.1.12.1'""").fetchone()
        assert unit == ("sblgnt:vu:PHM.1.12.1", "sblgnt:n57001012003",
                        "sblgnt:n57001012009", "substitution")
    finally:
        con.close()


def test_wlc_carries_ketiv_qere_apparatus_and_apparatus_page(
        hebrew_fixture_build, hebrew_fixture_db):
    _, manifest = hebrew_fixture_build
    assert manifest["anomalies"]["apparatus.units"] == 1
    assert manifest["anomalies"]["apparatus.unaligned_units"] == 0
    assert manifest["anomalies"]["apparatus.bhk_pages_mapped"] == 2
    con = duckdb.connect(str(hebrew_fixture_db), read_only=True)
    try:
        tables = {r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables").fetchall()}
        assert {"variant_unit", "variant_reading", "variant_witness",
                "apparatus_page"} <= tables
        assert _count(con, "SELECT count(*) FROM variant_unit") == 1
        assert _count(con, "SELECT count(*) FROM variant_reading") == 2
        assert _count(con, "SELECT count(*) FROM variant_witness") == 2
        assert _count(con, "SELECT count(*) FROM apparatus_page") == 22
    finally:
        con.close()
    assert ids.kind_of("wlc:vu:RUT.1.8.1", editions.WLC) == "variant_unit"
    assert ids.kind_of("wlc:vr:RUT.1.8.1.2", editions.WLC) == "variant_reading"
    assert ids.kind_of("sblgnt:vu:PHM.1.2.1", editions.WLC) is None


# --- saved queries ----------------------------------------------------------------

def _run(fixture_db, name, **params):
    res = queries.run_saved(ROOT, fixture_db, name,
                            {k: str(v) for k, v in params.items()}, limit=10_000)
    return res, [dict(zip(res.columns, r)) for r in res.rows]


def test_variant_saved_queries_headers_and_edition():
    sblgnt = queries.load_all(ROOT, edition=editions.SBLGNT)
    wlc = queries.load_all(ROOT, edition=editions.WLC)
    lxx = queries.load_all(ROOT, edition=editions.LXX)
    for name in ("variants_in_passage", "variants_affecting_syntax",
                 "variants_affecting_participants"):
        assert name in sblgnt and name in wlc
        assert any(p.name == "scope" and p.type == "passage" and p.optional
                   for p in sblgnt[name].params)
        assert sblgnt[name].cites == "variant_unit"
    assert sblgnt["variants_in_passage"].edition == "any"
    assert "variants_in_passage" in lxx
    for name in ("variants_affecting_syntax", "variants_affecting_participants"):
        assert sblgnt[name].edition == "sblgnt,wlc"
        assert name not in lxx
    pages = wlc["apparatus_pages_in_passage"]
    assert pages.edition == "wlc,lxx" and pages.cites == "verse"
    assert "apparatus_pages_in_passage" not in sblgnt
    assert "apparatus_pages_in_passage" in lxx


def test_variants_in_passage_query(fixture_db):
    res, rows = _run(fixture_db, "variants_in_passage")
    assert len(rows) == 82 and len({r["variant_unit_id"] for r in rows}) == 41
    assert {"variant_unit_id", "reading_id"} <= set(res.citable_columns)
    phm, rows = _run(fixture_db, "variants_in_passage", scope="Phlm")
    assert len(rows) == 34 and len({r["variant_unit_id"] for r in rows}) == 17
    first = next(r for r in rows if r["variant_unit_id"] == "sblgnt:vu:PHM.1.2.1")
    assert (first["unit_type"], first["base_text"]) == ("substitution", "ἀδελφῇ")
    assert first["is_base"] and first["reading_ord"] == 1
    assert set(first["witnesses"].split(", ")) == {"SBL", "WH", "Treg", "NA28"}
    alt = next(r for r in rows
               if r["variant_unit_id"] == "sblgnt:vu:PHM.1.2.1" and not r["is_base"])
    assert alt["reading_text"] == "ἀγαπητῇ" and alt["witnesses"] == "RP"
    assert alt["lemma_impact"] and alt["morph_impact"]


def test_variants_affecting_syntax_query(fixture_db):
    _, rows = _run(fixture_db, "variants_affecting_syntax")
    assert len(rows) == 70 and len({r["variant_unit_id"] for r in rows}) == 35
    assert all(r["syntax_impact_flag"] for r in rows)
    _, rows = _run(fixture_db, "variants_affecting_syntax", scope="Phlm")
    assert len(rows) == 24 and len({r["variant_unit_id"] for r in rows}) == 12
    assert "sblgnt:vu:PHM.1.2.1" in {r["variant_unit_id"] for r in rows}


def test_variants_affecting_participants_query(fixture_db):
    _, rows = _run(fixture_db, "variants_affecting_participants")
    assert len(rows) == 52 and len({r["variant_unit_id"] for r in rows}) == 26
    _, rows = _run(fixture_db, "variants_affecting_participants", scope="2 John")
    assert len(rows) == 20 and len({r["variant_unit_id"] for r in rows}) == 10
    assert "sblgnt:vu:2JN.1.5.1" in {r["variant_unit_id"] for r in rows}
    _, rows = _run(fixture_db, "variants_affecting_participants", scope="Phlm")
    assert len(rows) == 16 and len({r["variant_unit_id"] for r in rows}) == 8


# --- lint: one planted violation per apparatus rule, and it fires alone -------------

def _fired(db) -> set[str]:
    return {v.rule for v in lint.lint(db)}


def test_variant_base_reading_fires_alone(db_copy):
    con = duckdb.connect(str(db_copy))
    unit_id = con.execute(
        "SELECT unit_id FROM variant_reading WHERE is_base ORDER BY unit_id LIMIT 1").fetchone()[0]
    con.execute("UPDATE variant_reading SET is_base = false WHERE unit_id = ?", [unit_id])
    con.close()
    assert _fired(db_copy) == {"variant-base-reading"}


def test_variant_witness_present_fires_alone(db_copy):
    con = duckdb.connect(str(db_copy))
    reading_id = con.execute(
        "SELECT id FROM variant_reading ORDER BY id LIMIT 1").fetchone()[0]
    con.execute("DELETE FROM variant_witness WHERE reading_id = ?", [reading_id])
    con.close()
    assert _fired(db_copy) == {"variant-witness-present"}


def test_variant_span_order_fires_alone(db_copy):
    con = duckdb.connect(str(db_copy))
    unit_id, start_id = con.execute("""
        SELECT u.id, u.start_token_id FROM variant_unit u
        JOIN token s ON s.id = u.start_token_id
        WHERE u.end_token_id IS NOT NULL
        ORDER BY u.id LIMIT 1""").fetchone()
    earlier = con.execute(
        "SELECT id FROM token WHERE ord < (SELECT ord FROM token WHERE id = ?) "
        "ORDER BY ord LIMIT 1", [start_id]).fetchone()[0]
    con.execute("UPDATE variant_unit SET end_token_id = ? WHERE id = ?", [earlier, unit_id])
    con.close()
    assert _fired(db_copy) == {"variant-span-order"}


def test_variant_witness_kind_fires_alone(db_copy):
    con = duckdb.connect(str(db_copy))
    reading_id, witness_id = con.execute(
        "SELECT reading_id, witness_id FROM variant_witness ORDER BY reading_id, witness_id "
        "LIMIT 1").fetchone()
    con.execute("""
        UPDATE variant_witness SET witness_kind = 'manuscript'
        WHERE reading_id = ? AND witness_id = ?""", [reading_id, witness_id])
    con.close()
    assert _fired(db_copy) == {"variant-witness-kind"}
