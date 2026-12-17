"""Edition registry: token ids, build directories, and XML id shapes."""

from pathlib import Path

import pytest

from gbg import editions


def test_wlc_token_id_splits_book_chapter_verse_word_morph():
    m = editions.WLC.token_re.match("wlc:o010010010011")
    assert m.groups() == ("01", "001", "001", "001", "1")


def test_sblgnt_token_id_keeps_the_old_shape():
    m = editions.SBLGNT.token_re.match("sblgnt:n57001001001")
    assert m.groups() == ("57", "001", "001", "001")


def test_edition_names_are_the_id_prefixes():
    assert set(editions.EDITIONS) == {"sblgnt", "wlc", "lxx"}


def test_build_directories_are_siblings_and_do_not_nest():
    sblgnt = Path(editions.SBLGNT.out)
    wlc = Path(editions.WLC.out)

    assert sblgnt != wlc
    for a, b in ((sblgnt, wlc), (wlc, sblgnt)):
        with pytest.raises(ValueError):
            a.relative_to(b)

    lxx = Path(editions.LXX.out)
    assert sblgnt != wlc and lxx not in (sblgnt, wlc)
    for a in (sblgnt, wlc):
        with pytest.raises(ValueError):
            a.relative_to(lxx)
        with pytest.raises(ValueError):
            lxx.relative_to(a)

    assert editions.SBLGNT.manifest == "build-manifest.json"
    assert editions.WLC.manifest == "build-manifest-otg.json"
    assert editions.LXX.manifest == "build-manifest-lxx.json"
    assert editions.SBLGNT.out == "build"
    assert editions.WLC.out == "build-otg"
    assert editions.LXX.out == "build-lxx"
    assert editions.LXX.db == "lxxg.duckdb"
    assert editions.LXX.source == "brenton-lxx"


def test_wlc_xmlid_re_matches_12_digits():
    assert editions.WLC.xmlid_re.match("o010010010011") is not None
    assert editions.WLC.xmlid_re.match("010010010011") is None


def test_lxx_token_pattern_and_book_numbers():
    m = editions.LXX.token_re.match("lxx:RUT.1.1.w12")
    assert m is not None and m.groups() == ("RUT", "1", "1", "12")
    assert editions.LXX.xmlid_re.match("RUT.1.1.w12") is not None
    assert editions.LXX.book_nums == frozenset(range(1, 40)) | frozenset(range(67, 86))
    assert 82 in editions.LXX.book_nums  # MAN


def test_wlc_elided_article_xml_id_allows_trailing_he():
    m = editions.WLC.token_re.match("wlc:o080010010071ה")
    assert m is not None
    assert m.groups() == ("08", "001", "001", "007", "1")
    assert editions.WLC.xmlid_re.match("o080010010071ה") is not None
