import pytest

from gbg import editions, ids


@pytest.mark.parametrize("ident,kind", [
    ("sblgnt:n57001001001", "token"),
    ("sblgnt:PHM.1.20", "verse"),
    ("sblgnt:1CO.13.4", "verse"),
    ("sblgnt:PHM", "book"),
    ("sblgnt:s:n57001001001", "sentence"),
    ("sblgnt:wg:n57001001001.2", "wg"),
    ("sblgnt:vu:PHM.1.2.1", "variant_unit"),
    ("sblgnt:vr:PHM.1.2.1.2", "variant_reading"),
    ("lemma:θεός", "lemma"),
    ("n57001001001", None),          # bare MACULA id: no edition, not citable
    ("sblgnt:n5700100100", None),    # wrong width
])
def test_kind_of(ident, kind):
    assert ids.kind_of(ident) == kind


def test_minting_round_trips():
    assert ids.token_id("n57001001001") == "sblgnt:n57001001001"
    assert ids.token_parts("sblgnt:n57001020003") == (57, 1, 20, 3)
    assert ids.verse_id("PHM", 1, 20) == "sblgnt:PHM.1.20"
    assert ids.wg_id("n57001001001", 2) == "sblgnt:wg:n57001001001.2"
    assert ids.lemma_id("θεός") == "lemma:θεός"


def test_only_stable_kinds_are_citable():
    assert set(ids.CITABLE) == {
        "token", "verse", "book", "lemma", "variant_unit", "variant_reading"}


def test_wlc_token_parts():
    assert ids.token_parts("wlc:o010010010011", editions.WLC) == (1, 1, 1, 1, 1)


def test_wlc_elided_article_token_kind_and_parts():
    ident = "wlc:o080010010071ה"
    assert ids.kind_of(ident, editions.WLC) == "token"
    assert ids.token_parts(ident, editions.WLC) == (8, 1, 1, 7, 1)


def test_wlc_minting_helpers():
    assert ids.token_id("o010010010011", editions.WLC) == "wlc:o010010010011"
    assert ids.verse_id("GEN", 1, 1, editions.WLC) == "wlc:GEN.1.1"
    assert ids.book_id("GEN", editions.WLC) == "wlc:GEN"
    assert ids.sentence_id("o010010010011", editions.WLC) == "wlc:s:o010010010011"
    assert ids.wg_id("o010010010011", 2, editions.WLC) == "wlc:wg:o010010010011.2"


def test_ids_do_not_mix_editions():
    assert ids.kind_of("wlc:o010010010011", editions.SBLGNT) is None
    assert ids.kind_of("sblgnt:n57001001001", editions.WLC) is None


def test_kind_of_none_edition_accepts_all_for_bridge():
    assert ids.kind_of("wlc:o010010010011", None) == "token"
    assert ids.kind_of("sblgnt:n57001001001", None) == "token"
    assert ids.kind_of("lxx:RUT.1.1.w1", None) == "token"
    assert ids.kind_of("lxx:RUT.1.1", None) == "verse"
    assert ids.kind_of("lemma:θεός", None) == "lemma"


def test_lxx_kind_of_and_token_parts():
    assert ids.kind_of("lxx:RUT.1.1.w1", editions.LXX) == "token"
    assert ids.kind_of("lxx:RUT.1.1", editions.LXX) == "verse"
    assert ids.kind_of("lxx:RUT", editions.LXX) == "book"
    assert ids.kind_of("lxx:vu:RUT.1.8.1", editions.LXX) == "variant_unit"
    assert ids.kind_of("lxx:vr:RUT.1.8.1.2", editions.LXX) == "variant_reading"
    assert ids.token_parts("lxx:RUT.1.1.w12", editions.LXX) == ("RUT", 1, 1, 12)
    assert ids.verse_id("RUT", 1, 1, editions.LXX) == "lxx:RUT.1.1"
    assert ids.book_id("RUT", editions.LXX) == "lxx:RUT"
    assert set(ids.kinds(editions.LXX)) == {
        "token", "verse", "book", "lemma", "variant_unit", "variant_reading"}
    assert ids.kind_of("sblgnt:n57001001001", editions.LXX) is None


def test_wlc_kind_of_covers_all_kinds():
    assert ids.kind_of("wlc:o010010010011", editions.WLC) == "token"
    assert ids.kind_of("wlc:GEN.1.1", editions.WLC) == "verse"
    assert ids.kind_of("wlc:GEN", editions.WLC) == "book"
    assert ids.kind_of("wlc:s:o010010010011", editions.WLC) == "sentence"
    assert ids.kind_of("wlc:wg:o010010010011.0", editions.WLC) == "wg"
    assert ids.kind_of("lemma:דָּבָר", editions.WLC) == "lemma"
    assert ids.kind_of("topic:naves:god/1", editions.WLC) == "topic"
