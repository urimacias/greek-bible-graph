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
    assert set(editions.EDITIONS) == {"sblgnt", "wlc"}


def test_build_directories_are_siblings_and_do_not_nest():
    sblgnt = Path(editions.SBLGNT.out)
    wlc = Path(editions.WLC.out)

    assert sblgnt != wlc
    for a, b in ((sblgnt, wlc), (wlc, sblgnt)):
        with pytest.raises(ValueError):
            a.relative_to(b)

    assert editions.SBLGNT.manifest == "build-manifest.json"
    assert editions.WLC.manifest == "build-manifest-otg.json"
    assert editions.SBLGNT.out == "build"
    assert editions.WLC.out == "build-otg"


def test_wlc_xmlid_re_matches_12_digits():
    assert editions.WLC.xmlid_re.match("o010010010011") is not None
    assert editions.WLC.xmlid_re.match("010010010011") is None


def test_wlc_elided_article_xml_id_allows_trailing_he():
    m = editions.WLC.token_re.match("wlc:o080010010071ה")
    assert m is not None
    assert m.groups() == ("08", "001", "001", "007", "1")
    assert editions.WLC.xmlid_re.match("o080010010071ה") is not None
