"""OTG Ketiv-Qere apparatus, Kittel BHK page pointers, saved queries and lint."""

from __future__ import annotations

import duckdb
import pytest

from conftest import ROOT
from gbg import editions, lint, parse_ketiv_qere, queries


def _tok(book: str, num: int, ch: int, v: int, w: int, surface: str,
         morph_no: int = 1) -> dict:
    xml_id = f"o{num:02d}{ch:03d}{v:03d}{w:03d}{morph_no}"
    return {"id": f"wlc:{xml_id}", "xml_id": xml_id, "book": book,
            "chapter": ch, "verse": v, "word": w, "morph_no": morph_no,
            "surface": surface}


def _parse_xml(tmp_path, xml: str, tokens: list[dict]) -> parse_ketiv_qere.Apparatus:
    p = tmp_path / "Ruth.xml"
    p.write_text(xml, encoding="utf-8")
    return parse_ketiv_qere.parse([p], tokens, editions.WLC)


def _readings(parsed: parse_ketiv_qere.Apparatus, unit_id: str) -> list[dict]:
    return sorted((r for r in parsed.readings if r["unit_id"] == unit_id),
                  key=lambda r: r["reading_ord"])


def _witnesses(parsed: parse_ketiv_qere.Apparatus, reading_id: str) -> list[dict]:
    return [w for w in parsed.witnesses if w["reading_id"] == reading_id]


def _count(con, sql: str, params=()):
    return con.execute(sql, list(params)).fetchone()[0]


# --- parse_ketiv_qere unit tests --------------------------------------------------

def test_parse_standard_ketiv_qere_and_deterministic_ids(tmp_path):
    tokens = [
        _tok("RUT", 8, 1, 8, 1, "יְהוָ֤ה"),
        _tok("RUT", 8, 1, 8, 2, "יַ֣עַשׂ"),
        _tok("RUT", 8, 1, 8, 3, "עִמָּכֶם"),
    ]
    xml = """<osis><osisText><div type="book" osisID="Ruth">
<chapter osisID="Ruth.1"><verse osisID="Ruth.1.8">
<w lemma="3068" morph="HNp">יְהוָ֤ה</w>
<w type="x-ketiv" lemma="6213 a" morph="HVqi3ms">יעשה</w>
<note type="variant"><catchWord>יעשה</catchWord><rdg type="x-qere">
<w lemma="6213 a" morph="HVqj3ms">יַ֣עַשׂ</w></rdg></note>
<w lemma="5973 a" morph="HR/Sp2mp">עִמָּ/כֶם֙</w>
</verse></chapter></div></osisText></osis>"""
    first = _parse_xml(tmp_path, xml, tokens)
    second = _parse_xml(tmp_path, xml, tokens)
    assert first.units == second.units
    assert first.readings == second.readings
    assert first.witnesses == second.witnesses
    assert first.anomalies["apparatus.unaligned_units"] == 0
    assert len(first.units) == 1
    u = first.units[0]
    assert u["id"] == "wlc:vu:RUT.1.8.1"
    assert u["verse_id"] == "wlc:RUT.1.8"
    assert u["start_token_id"] == u["end_token_id"] == "wlc:o080010080021"
    assert (u["anchor_pos"], u["unit_type"]) == ("at", "ketiv_qere")
    assert u["base_text"] == "יַ֣עַשׂ"
    assert u["source_dataset"] == "oshb-morphhb" and u["license"] == "CC-BY-4.0"
    readings = _readings(first, u["id"])
    assert [(r["id"], r["reading_ord"], r["is_base"], r["reading_text"])
            for r in readings] == [
        ("wlc:vr:RUT.1.8.1.1", 1, True, "יַ֣עַשׂ"),
        ("wlc:vr:RUT.1.8.1.2", 2, False, "יעשה"),
    ]
    assert not readings[0]["lemma_impact"] and not readings[0]["morph_impact"]
    assert readings[1]["lemma_impact"] and readings[1]["morph_impact"]
    base_w = _witnesses(first, readings[0]["id"])
    ketiv_w = _witnesses(first, readings[1]["id"])
    assert [(w["witness_id"], w["witness_kind"], w["siglum"], w["support_type"])
            for w in base_w] == [("oshb-morphhb:Qere", "masoretic_note", "Qere", "direct")]
    assert [(w["witness_id"], w["witness_kind"], w["siglum"], w["support_type"])
            for w in ketiv_w] == [("oshb-morphhb:Ketiv", "masoretic_note", "Ketiv",
                                  "direct")]


def test_parse_qere_velo_ketiv(tmp_path):
    tokens = [_tok("RUT", 8, 3, 5, 1, "אֵלַ֖י"),
              _tok("RUT", 8, 3, 5, 2, "אֶעֱשֶֽׂה")]
    parsed = _parse_xml(tmp_path, """<osis><osisText><div type="book" osisID="Ruth">
<chapter osisID="Ruth.3"><verse osisID="Ruth.3.5">
<note type="variant"><rdg type="x-qere">
<w lemma="413" morph="HR/Sp1cs">אֵלַ֖/י</w></rdg></note>
<w lemma="6213 a" morph="HVqi1cs">אֶֽעֱשֶֽׂה</w>
</verse></chapter></div></osisText></osis>""", tokens)
    [u] = parsed.units
    assert u["id"] == "wlc:vu:RUT.3.5.1"
    assert u["anchor_pos"] == "at"
    assert u["start_token_id"] == u["end_token_id"] == "wlc:o080030050011"
    assert u["base_text"] == "אֵלַ֖י"
    readings = _readings(parsed, u["id"])
    assert [(r["reading_ord"], r["is_base"], r["reading_text"]) for r in readings] == [
        (1, True, "אֵלַ֖י"), (2, False, "")]
    assert readings[1]["lemma_impact"] and readings[1]["morph_impact"]


def test_parse_ketiv_velo_qere_anchors_after_and_before(tmp_path):
    tokens = [_tok("RUT", 8, 3, 12, 1, "כִּ֥י"),
              _tok("RUT", 8, 3, 12, 2, "גֹּאֵ֖ל")]
    xml = """<osis><osisText><div type="book" osisID="Ruth">
<chapter osisID="Ruth.3"><verse osisID="Ruth.3.12">
<w lemma="3588 a" morph="HC">כִּ֥י</w>
<w type="x-ketiv" lemma="518 a" morph="HC">אם</w>
<note type="variant"><catchWord>אם</catchWord><rdg type="x-qere"/></note>
<w lemma="1350 a" morph="HVqrmsa">גֹּאֵ֖ל</w>
</verse></chapter></div></osisText></osis>"""
    parsed = _parse_xml(tmp_path, xml, tokens)
    [u] = parsed.units
    assert u["anchor_pos"] == "after"
    assert u["start_token_id"] == "wlc:o080030120011" and u["end_token_id"] is None
    assert u["base_text"] == ""
    readings = _readings(parsed, u["id"])
    assert [(r["reading_ord"], r["is_base"], r["reading_text"]) for r in readings] == [
        (1, True, ""), (2, False, "אם")]
    assert readings[1]["lemma_impact"] and readings[1]["morph_impact"]

    before_tokens = [_tok("RUT", 8, 3, 12, 2, "גֹּאֵ֖ל")]
    before_xml = """<osis><osisText><div type="book" osisID="Ruth">
<chapter osisID="Ruth.3"><verse osisID="Ruth.3.12">
<w type="x-ketiv" lemma="518 a" morph="HC">אם</w>
<note type="variant"><catchWord>אם</catchWord><rdg type="x-qere"/></note>
<w lemma="1350 a" morph="HVqrmsa">גֹּאֵ֖ל</w>
</verse></chapter></div></osisText></osis>"""
    before = _parse_xml(tmp_path, before_xml, before_tokens)
    [bu] = before.units
    assert bu["anchor_pos"] == "before"
    assert bu["start_token_id"] == "wlc:o080030120021" and bu["end_token_id"] is None


def test_parse_multiword_qere_and_morpheme_slashes(tmp_path):
    tokens = [_tok("RUT", 8, 2, 2, 1, "לֹא"),
              _tok("RUT", 8, 2, 2, 2, "יַעֲשֶׂה")]
    parsed = _parse_xml(tmp_path, """<osis><osisText><div type="book" osisID="Ruth">
<chapter osisID="Ruth.2"><verse osisID="Ruth.2.2">
<w type="x-ketiv" lemma="6213 a" morph="HVqp3ms">עשה</w>
<note type="variant"><catchWord>עשה</catchWord><rdg type="x-qere">
<w lemma="3808" morph="HTn">לֹֽא</w><seg type="x-maqqef">־</seg>
<w lemma="6213 a" morph="HVqi3ms">יַעֲשֶׂ֨ה</w>
</rdg></note>
</verse></chapter></div></osisText></osis>""", tokens)
    [u] = parsed.units
    assert u["start_token_id"] == "wlc:o080020020011"
    assert u["end_token_id"] == "wlc:o080020020021"
    assert u["base_text"] == "לֹֽא יַעֲשֶׂ֨ה"
    assert _readings(parsed, u["id"])[1]["reading_text"] == "עשה"

    morph_tokens = [
        _tok("RUT", 8, 3, 3, 1, "שִׂמְלֹתַ֛יִ", morph_no=1),
        _tok("RUT", 8, 3, 3, 1, "ךְ", morph_no=2),
    ]
    morph_parsed = _parse_xml(tmp_path, """<osis><osisText><div type="book" osisID="Ruth">
<chapter osisID="Ruth.3"><verse osisID="Ruth.3.3">
<w type="x-ketiv" lemma="8071" morph="HNcfsc/Sp2fs">שמלת/ך</w>
<note type="variant"><catchWord>שמלת/ך</catchWord><rdg type="x-qere">
<w lemma="8071" morph="HNcfpc/Sp2fs">שִׂמְלֹתַ֛יִ/ךְ</w>
</rdg></note>
</verse></chapter></div></osisText></osis>""", morph_tokens)
    [mu] = morph_parsed.units
    assert mu["start_token_id"] == "wlc:o080030030011"
    assert mu["end_token_id"] == "wlc:o080030030012"
    assert mu["base_text"] == "שִׂמְלֹתַ֛יִךְ"
    assert _readings(morph_parsed, mu["id"])[1]["reading_text"] == "שמלתך"


def test_parse_filters_verses_absent_from_wlc_tokens(tmp_path):
    tokens = [_tok("RUT", 8, 1, 8, 1, "יַ֣עַשׂ")]
    parsed = _parse_xml(tmp_path, """<osis><osisText><div type="book" osisID="Ruth">
<chapter osisID="Ruth.1"><verse osisID="Ruth.1.8">
<w type="x-ketiv" lemma="6213 a" morph="HVqi3ms">יעשה</w>
<note type="variant"><catchWord>יעשה</catchWord><rdg type="x-qere">
<w lemma="6213 a" morph="HVqj3ms">יַ֣עַשׂ</w></rdg></note>
</verse></chapter>
<chapter osisID="Ruth.2"><verse osisID="Ruth.2.1">
<w type="x-ketiv" lemma="3045" morph="HVPsmsa">מידע</w>
<note type="variant"><catchWord>מידע</catchWord><rdg type="x-qere">
<w lemma="4129" morph="HNcmsa">מוֹדַ֣ע</w></rdg></note>
</verse></chapter></div></osisText></osis>""", tokens)
    assert [u["id"] for u in parsed.units] == ["wlc:vu:RUT.1.8.1"]
    assert parsed.anomalies["apparatus.unaligned_units"] == 0


# --- Hebrew fixture database ------------------------------------------------------

def test_hebrew_fixture_ketiv_qere_and_bhk_page_rows(hebrew_fixture_build,
                                                      hebrew_fixture_db):
    _, manifest = hebrew_fixture_build
    assert manifest["anomalies"]["apparatus.units"] == 1
    assert manifest["anomalies"]["apparatus.unaligned_units"] == 0
    assert manifest["anomalies"]["apparatus.bhk_pages_mapped"] == 2
    con = duckdb.connect(str(hebrew_fixture_db), read_only=True)
    try:
        unit = con.execute("""
            SELECT id, edition, verse_id, start_token_id, end_token_id,
                   anchor_pos, unit_type, base_text, source_dataset, license
            FROM variant_unit WHERE id = 'wlc:vu:RUT.1.8.1'""").fetchone()
        assert unit == (
            "wlc:vu:RUT.1.8.1", "wlc", "wlc:RUT.1.8",
            "wlc:o080010080111", "wlc:o080010080111", "at", "ketiv_qere",
            "יַ֣עַשׂ", "oshb-morphhb", "CC-BY-4.0")
        readings = con.execute("""
            SELECT id, reading_ord, is_base, reading_text, normalized_text,
                   lemma_impact, morph_impact, syntax_impact_flag
            FROM variant_reading ORDER BY id""").fetchall()
        assert readings == [
            ("wlc:vr:RUT.1.8.1.1", 1, True, "יַ֣עַשׂ", "יַ֣עַשׂ",
             False, False, True),
            ("wlc:vr:RUT.1.8.1.2", 2, False, "יעשה", "יעשה",
             True, True, True),
        ]
        witnesses = con.execute("""
            SELECT reading_id, witness_id, witness_kind, siglum, date_range, support_type
            FROM variant_witness ORDER BY reading_id, witness_id""").fetchall()
        assert witnesses == [
            ("wlc:vr:RUT.1.8.1.1", "oshb-morphhb:Qere", "masoretic_note",
             "Qere", None, "direct"),
            ("wlc:vr:RUT.1.8.1.2", "oshb-morphhb:Ketiv", "masoretic_note",
             "Ketiv", None, "direct"),
        ]
        page = con.execute("""
            SELECT work_key, title, page_num, source_url, license
            FROM apparatus_page WHERE verse_id = 'wlc:RUT.1.8'""").fetchone()
        assert page == (
            "kittel_bhk_1909_vol2",
            "Biblia Hebraica, Vol. II (Kittel, 1909)", 575,
            "https://archive.org/download/bibliahebraic02kitt/"
            "bibliahebraic02kitt.pdf",
            "LicenseRef-PublicDomain")
        assert _count(con, "SELECT count(*) FROM apparatus_page") == 22
        by_page = dict(con.execute("""
            SELECT page_num, count(*) FROM apparatus_page GROUP BY 1 ORDER BY 1""")
            .fetchall())
        assert by_page == {575: 12, 576: 10}
        assert _count(con, """
            SELECT count(*) FROM apparatus_page
            WHERE verse_id IN ('wlc:RUT.1.13', 'wlc:RUT.1.22')
              AND page_num = 576""") == 2
    finally:
        con.close()


def _run(fixture_db, name, **params):
    res = queries.run_saved(ROOT, fixture_db, name,
                            {k: str(v) for k, v in params.items()}, limit=10_000)
    return res, [dict(zip(res.columns, r)) for r in res.rows]


def test_otg_variant_saved_queries_on_hebrew_fixture(hebrew_fixture_db):
    res, rows = _run(hebrew_fixture_db, "variants_in_passage")
    assert len(rows) == 2 and len({r["variant_unit_id"] for r in rows}) == 1
    assert {"variant_unit_id", "reading_id"} <= set(res.citable_columns)
    assert all(r["unit_type"] == "ketiv_qere" for r in rows)
    base = next(r for r in rows if r["is_base"])
    alt = next(r for r in rows if not r["is_base"])
    assert (base["reading_text"], base["witnesses"]) == ("יַ֣עַשׂ", "Qere")
    assert (alt["reading_text"], alt["witnesses"]) == ("יעשה", "Ketiv")
    assert alt["lemma_impact"] and alt["morph_impact"]
    _, scoped = _run(hebrew_fixture_db, "variants_in_passage", scope="Ruth 1")
    assert scoped == rows

    _, syntax = _run(hebrew_fixture_db, "variants_affecting_syntax")
    assert len(syntax) == 2 and all(r["syntax_impact_flag"] for r in syntax)
    _, syntax_scoped = _run(hebrew_fixture_db, "variants_affecting_syntax",
                            scope="Ruth 1:8")
    assert syntax_scoped == syntax

    _, participants = _run(hebrew_fixture_db, "variants_affecting_participants")
    assert len(participants) == 2
    assert {r["variant_unit_id"] for r in participants} == {"wlc:vu:RUT.1.8.1"}


def test_apparatus_pages_saved_query_on_hebrew_fixture(hebrew_fixture_db):
    res, rows = _run(hebrew_fixture_db, "apparatus_pages_in_passage")
    assert res.columns == ["verse_id", "work_key", "title", "page_num",
                           "source_url", "license"]
    assert "verse_id" in res.citable_columns
    assert len(rows) == 22
    assert rows[0]["verse_id"] == "wlc:RUT.1.1"
    assert rows[-1]["verse_id"] == "wlc:RUT.1.22"
    assert [r["page_num"] for r in rows] == [575] * 12 + [576] * 10
    assert all(r["license"] == "LicenseRef-PublicDomain" for r in rows)
    _, scoped = _run(hebrew_fixture_db, "apparatus_pages_in_passage",
                     scope="Ruth 1:8")
    assert [(r["verse_id"], r["page_num"]) for r in scoped] == [
        ("wlc:RUT.1.8", 575)]


# --- planted lint violations ------------------------------------------------------

def _fired(db) -> set[str]:
    return {v.rule for v in lint.lint(db)}


def test_wlc_variant_base_reading_fires_alone(hebrew_db_copy):
    con = duckdb.connect(str(hebrew_db_copy))
    con.execute("UPDATE variant_reading SET is_base = false WHERE is_base")
    con.close()
    assert _fired(hebrew_db_copy) == {"variant-base-reading"}


def test_wlc_variant_witness_present_fires_alone(hebrew_db_copy):
    con = duckdb.connect(str(hebrew_db_copy))
    reading_id = con.execute(
        "SELECT id FROM variant_reading ORDER BY id LIMIT 1").fetchone()[0]
    con.execute("DELETE FROM variant_witness WHERE reading_id = ?", [reading_id])
    con.close()
    assert _fired(hebrew_db_copy) == {"variant-witness-present"}


def test_wlc_variant_span_order_fires_alone(hebrew_db_copy):
    con = duckdb.connect(str(hebrew_db_copy))
    con.execute("UPDATE variant_unit SET end_token_id = NULL")
    con.close()
    assert _fired(hebrew_db_copy) == {"variant-span-order"}


@pytest.mark.parametrize("update_sql", [
    "UPDATE variant_witness SET witness_kind = 'manuscript' "
    "WHERE rowid = (SELECT min(rowid) FROM variant_witness)",
    "UPDATE variant_witness SET siglum = 'WH' "
    "WHERE rowid = (SELECT min(rowid) FROM variant_witness)",
    "UPDATE variant_witness SET support_type = 'apparatus' "
    "WHERE rowid = (SELECT min(rowid) FROM variant_witness)",
])
def test_wlc_variant_witness_kind_fires_alone(update_sql, hebrew_db_copy):
    con = duckdb.connect(str(hebrew_db_copy))
    con.execute(update_sql)
    con.close()
    assert _fired(hebrew_db_copy) == {"variant-witness-kind"}


@pytest.mark.parametrize("update_sql", [
    "UPDATE apparatus_page SET page_num = 0 "
    "WHERE rowid = (SELECT min(rowid) FROM apparatus_page)",
    "UPDATE apparatus_page SET work_key = '' "
    "WHERE rowid = (SELECT min(rowid) FROM apparatus_page)",
    "UPDATE apparatus_page SET license = 'CC-BY-4.0' "
    "WHERE rowid = (SELECT min(rowid) FROM apparatus_page)",
])
def test_wlc_apparatus_page_valid_fires_alone(update_sql, hebrew_db_copy):
    con = duckdb.connect(str(hebrew_db_copy))
    con.execute(update_sql)
    con.close()
    assert _fired(hebrew_db_copy) == {"apparatus-page-valid"}
