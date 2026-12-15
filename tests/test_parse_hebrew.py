"""Tests for the MACULA Hebrew lowfat and TSV readers."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from gbg import parse_hebrew, parse_tsv, rows, store
from gbg.editions import WLC

SDBH = frozenset({"sdbh", "lexdomain", "coredomain", "contextualdomain"})

CHAPTER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<chapter lang="he" id="RUT 1">
   <sentence id="RUT 1:1">
      <p>
         <milestone unit="verse" id="RUT 1:1">RUT 1:1</milestone>
         וַיְהִ֗י
      </p>
      <wg class="cl" rule="PP-V-S" head="true" articular="true" clausetype="verbal">
         <w xml:id="o080010010011"
            ref="RUT 1:1!1"
            class="cj"
            pos="conjunction"
            strongnumberx="2050b"
            lang="H"
            lemma="וְ"
            after=" ">וַ</w>
         <w xml:id="o080010010012"
            ref="RUT 1:1!1"
            class="verb"
            pos="verb"
            strongnumberx="1961"
            lang="H"
            lemma="הָיָה"
            after=" ">יְהִ֗י</w>
         <w role="v"
            xml:id="o080010010021"
            ref="RUT 1:1!2"
            class="verb"
            pos="verb"
            strongnumberx="1961"
            lang="H"
            lemma="הָיָה"
            after="">יְהִ֗י</w>
         <w xml:id="o080010010071ה"
            ref="RUT 1:1!7"
            class="art"
            pos="particle"
            strongnumberx="1886a"
            lang="H"
            lemma="הַ"/>
         <w xml:id="o080010010081"
            ref="RUT 1:1!8"
            class="suffix"
            pos="suffix"
            strongnumberx="2050b"
            lang="H"
            lemma=""
            after=" ">נִי</w>
      </wg>
   </sentence>
</chapter>
"""

TSV_HEADER = [
    "xml:id",
    "ref",
    "class",
    "text",
    "transliteration",
    "after",
    "strongnumberx",
    "stronglemma",
    "sensenumber",
    "greek",
    "greekstrong",
    "gloss",
    "english",
    "mandarin",
    "stem",
    "morph",
    "lang",
    "lemma",
    "pos",
    "person",
    "gender",
    "number",
    "state",
    "type",
    "lexdomain",
    "contextualdomain",
    "coredomain",
    "sdbh",
    "extends",
    "frame",
    "subjref",
    "participantref",
]


def _write_chapter(tmp_path: Path, name: str = "08-Rut-001-lowfat.xml") -> Path:
    path = tmp_path / name
    path.write_text(CHAPTER_XML, encoding="utf-8")
    return path


def _write_tsv(path: Path, records: list[dict[str, str]]) -> Path:
    lines = ["\t".join(TSV_HEADER)]
    for record in records:
        lines.append("\t".join(record.get(name, "") for name in TSV_HEADER))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _hebrew_record(xml_id: str, **values: str) -> dict[str, str]:
    record = {name: "" for name in TSV_HEADER}
    record["xml:id"] = xml_id
    record.update(ref="RUT 1:1!1", lang="H")
    record.update(values)
    return record


def _wlc_record(xml_id: str, **values: str) -> dict[str, str | None]:
    return rows.clean(_hebrew_record(xml_id, **values), edition=WLC)


def test_parse_chapter_writes_wlc_ids_wg_facts_and_anomalies(tmp_path):
    path = _write_chapter(tmp_path)

    res = parse_hebrew.parse_chapter(path)

    assert len(res.sentences) == 1
    assert res.sentences[0]["id"] == "wlc:s:o080010010011"
    assert res.sentences[0]["root_wg"] == "wlc:wg:o080010010011.0"

    wg = res.wgs[0]
    assert wg["id"] == "wlc:wg:o080010010011.0"
    assert wg["head"] is True
    assert wg["articular"] == "true"
    assert wg["clause_type"] == "verbal"

    assert res.token_tree["o080010010021"]["role"] == "v"
    assert res.token_attrs["o080010010081"]["lemma"] is None
    assert res.token_attrs["o080010010071ה"]["text"] is None

    # One <w> has no after attribute (the elided article), and one has
    # after="" (the verb). All other words have after=" ".
    assert res.anomalies["token.after_absent"] == 1
    assert res.anomalies["token.after_empty"] == 1


def test_parse_chapter_flattens_compound_c_and_propagates_role(tmp_path):
    # A <c> inside a <wg> is a compound word: the words it holds belong to
    # the surrounding group, take that group's role, and do not form a group
    # of their own.
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<chapter lang="he" id="RUT 1">
   <sentence id="RUT 1:2">
      <wg class="cl" rule="V-ADV" head="true">
         <w role="v"
            xml:id="o080010190041"
            ref="RUT 1:2!4"
            class="verb"
            pos="verb"
            lang="H"
            after=" ">וַ</w>
         <c role="adv">
            <w xml:id="o080010190051"
               ref="RUT 1:2!5"
               class="adv"
               pos="adverb"
               lang="H"
               after=" "/>
            <w xml:id="o080010190061"
               ref="RUT 1:2!6"
               class="adv"
               pos="adverb"
               lang="H"
               after=" "/>
         </c>
      </wg>
   </sentence>
</chapter>
"""
    path = tmp_path / "08-Rut-001-lowfat.xml"
    path.write_text(xml, encoding="utf-8")

    res = parse_hebrew.parse_chapter(path)

    # The <c> is flattened: one group, not two.
    assert len(res.wgs) == 1
    wg_id = res.wgs[0]["id"]

    compound = ["o080010190051", "o080010190061"]
    for x in compound:
        assert res.token_tree[x]["parent_wg"] == wg_id
        assert res.token_tree[x]["depth"] == 1
        assert res.token_tree[x]["role"] == "adv"
    assert [res.token_tree[x]["child_ord"] for x in compound] == [2, 3]

    assert res.anomalies["wg.compound_c"] == 1


def test_parse_skips_xinclude_index(tmp_path):
    chapter = _write_chapter(tmp_path)
    index = tmp_path / "macula-hebrew-lowfat.xml"
    index.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<maculaHebrew xmlns:xi="http://www.w3.org/2001/XInclude">\n'
        '   <xi:include href="08-Rut-001-lowfat.xml"/>\n'
        "</maculaHebrew>\n",
        encoding="utf-8",
    )

    res = parse_hebrew.parse([chapter, index])

    assert len(res.sentences) == 1
    assert len(res.token_tree) == 5
    assert len(res.token_attrs) == 5
    assert res.sentences[0]["id"] == "wlc:s:o080010010011"


def test_tsv_reader_wlc_drops_excluded_and_cleans_empty(tmp_path):
    path = tmp_path / "macula-hebrew.tsv"
    _write_tsv(
        path,
        [
            _hebrew_record(
                "o080010010011",
                **{
                    "ref": "RUT 1:1!1",
                    "class": "verb",
                    "text": "יְהִ֗י",
                    "after": " ",
                    "strongnumberx": "1961",
                    "stronglemma": "הָיָה",
                    "sensenumber": "1",
                    "greek": "ἐγένετο",
                    "greekstrong": "1096",
                    "gloss": "it.was",
                    "english": "happened",
                    "mandarin": "他是",
                    "transliteration": "yəhiy",
                    "stem": "qal",
                    "morph": "Vqw3ms",
                    "lemma": "הָיָה",
                    "pos": "verb",
                    "type": "wayyiqtol",
                    "sdbh": "002854001003000",
                    "lexdomain": "002002002010",
                    "coredomain": "180",
                    "contextualdomain": "001",
                    "extends": "x",
                },
            ),
            _hebrew_record(
                "o080010010081",
                **{
                    "ref": "RUT 1:1!8",
                    "class": "suffix",
                    "text": "נִי",
                    "lemma": "",
                    "pos": "suffix",
                    "sdbh": "000000000000000",
                    "lexdomain": "000000000000",
                    "coredomain": "000",
                    "contextualdomain": "000",
                    "mandarin": "",
                    "transliteration": "",
                    "stronglemma": "",
                    "sensenumber": "",
                    "extends": "",
                },
            ),
            _hebrew_record(
                "o080010010071ה",
                **{
                    "ref": "RUT 1:1!7",
                    "class": "art",
                    "text": "",
                    "lemma": "הַ",
                    "pos": "particle",
                    "sdbh": "000000000000001",
                    "lexdomain": "000000000001",
                    "coredomain": "001",
                    "contextualdomain": "001",
                },
            ),
        ],
    )

    records, ignored = parse_tsv.read(path, SDBH, edition=WLC)

    assert set(TSV_HEADER) >= set(rows.tsv_fields_for(WLC))
    assert set(records) == {"o080010010011", "o080010010081", "o080010010071ה"}
    for rec in records.values():
        assert SDBH.isdisjoint(rec)
    assert records["o080010010011"]["lemma"] == "הָיָה"
    assert records["o080010010081"]["lemma"] is None
    assert records["o080010010071ה"]["text"] is None
    assert ignored == ["extends", "sensenumber", "stronglemma", "transliteration"]


def test_tsv_reader_rejects_used_field_in_excluded(tmp_path):
    path = tmp_path / "macula-hebrew.tsv"
    _write_tsv(
        path,
        [
            _hebrew_record(
                "o080010010011",
                **{"ref": "RUT 1:1!1", "class": "verb", "lemma": "הָיָה"},
            )
        ],
    )

    with pytest.raises(parse_tsv.TsvError):
        parse_tsv.read(path, frozenset({"lemma"}), edition=WLC)


def test_agreement_wlc_matches_nfc_and_ignores_role():
    xml_id = "o080010010011"
    # Shin + qamats + shin dot vs shin + shin dot + qamats: different raw
    # strings, same NFC form.
    nfc_text = "\u05e9\u05b8\u05c1"
    other_text = "\u05e9\u05c1\u05b8"
    assert other_text != nfc_text

    tsv = {xml_id: _wlc_record(xml_id, text=nfc_text, lemma=nfc_text, morph="Vqw3ms")}
    token_attrs = {xml_id: _wlc_record(xml_id, text=other_text, lemma=other_text, morph="Vqw3ms")}
    token_tree = {xml_id: {"role": "v"}}

    assert token_tree[xml_id]["role"] == "v"
    assert "role" not in token_attrs[xml_id]

    fatal, counts = store.agreement(tsv, token_attrs, edition=WLC)

    assert fatal == []
    assert counts == Counter()


def test_agreement_wlc_counts_field_mismatch():
    xml_id = "o080010010011"
    tsv = {xml_id: _wlc_record(xml_id, morph="Vqw3ms", strongnumberx="1961")}
    token_attrs = {xml_id: _wlc_record(xml_id, morph="Vqp3ms", strongnumberx="1962")}

    fatal, counts = store.agreement(tsv, token_attrs, edition=WLC)

    assert fatal == []
    assert counts["tsv_lowfat_mismatch.morph"] == 1
    assert counts["tsv_lowfat_mismatch.strongnumberx"] == 1


def test_agreement_wlc_reports_coverage_mismatch_as_fatal():
    xml_id = "o080010010011"
    record = _wlc_record(xml_id)

    only_tree, _ = store.agreement({}, {xml_id: record}, edition=WLC)
    only_tsv, _ = store.agreement({xml_id: record}, {}, edition=WLC)

    assert only_tree
    assert only_tsv
