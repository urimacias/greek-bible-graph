"""Deterministic, content-derived ids: minting and recognising them.

auto-zettel-skill mints ids from the clock (``YYYYMMDDHHMM``). That is right
for notes a person writes one at a time and wrong here twice over: a corpus
of 137,741 tokens would need 95 days of distinct minutes, and an id that
depends on *when* the build ran makes the build non-reproducible. Every id
below is a pure function of the pinned upstream data.

Two stability classes, and the difference matters to anyone citing:

* **Citable** -- book, verse, token, lemma. Stable across rebuilds and across
  upstream releases that do not renumber words. A zettel note may cite these.
* **Build-local** -- sentence and word-group ids. They are derived from the
  leftmost token a node covers (plus depth, for word groups), which is
  deterministic but moves when upstream re-brackets a clause. Tools render
  them and queries join on them; nothing should ever *cite* them.

The edition prefix is mandatory. MACULA's Nestle1904 uses the same
``n40001001001`` scheme for a different text, and the LXX will bring its own;
an unprefixed id would be a claim about no particular text.
"""

from __future__ import annotations

import re

from .editions import EDITIONS, SBLGNT, Edition

LEMMA_RE = re.compile(r"^lemma:\S.*$")
#: Topical-index nodes: upstream curation, keyed by source. Not citable -- a
#: topic is a reason to look at a verse; the verse is what gets cited.
TOPIC_RE = re.compile(r"^topic:(naves|openbible):[a-z0-9-]+(/\d+)?$")
CITABLE = ("token", "verse", "book", "lemma", "variant_unit", "variant_reading")


def token_re(edition: Edition = SBLGNT) -> re.Pattern:
    return edition.token_re


def xmlid_re(edition: Edition = SBLGNT) -> re.Pattern:
    return edition.xmlid_re


def kinds(edition: Edition = SBLGNT) -> dict[str, re.Pattern]:
    name = edition.name
    xmlid = edition.xmlid_pattern
    out = {
        "token": token_re(edition),
        "verse": re.compile(rf"^{name}:([1-4A-Z][A-Z0-9]{{2}})\.(\d+)\.(\d+)$"),
        "book": re.compile(rf"^{name}:([1-4A-Z][A-Z0-9]{{2}})$"),
        "lemma": LEMMA_RE,
    }
    if name != "lxx":
        out["sentence"] = re.compile(rf"^{name}:s:{xmlid}$")
        out["wg"] = re.compile(rf"^{name}:wg:{xmlid}\.\d+$")
        out["topic"] = TOPIC_RE
    if name in ("sblgnt", "wlc", "lxx"):
        # Critical-apparatus ids, shared by all editions:
        # <name>:vu:<USFM>.<ch>.<v>.<ord> and
        # <name>:vr:<USFM>.<ch>.<v>.<unit_ord>.<reading_ord>.
        out["variant_unit"] = re.compile(
            rf"^{name}:vu:([1-4A-Z][A-Z0-9]{{2}})\.(\d+)\.(\d+)\.(\d+)$")
        out["variant_reading"] = re.compile(
            rf"^{name}:vr:([1-4A-Z][A-Z0-9]{{2}})\.(\d+)\.(\d+)\.(\d+)\.(\d+)$")
    return out


def token_id(xml_id: str, edition: Edition = SBLGNT) -> str:
    return f"{edition.name}:{xml_id}"


def verse_id(book: str, chapter: int, verse: int, edition: Edition = SBLGNT) -> str:
    return f"{edition.name}:{book}.{chapter}.{verse}"


def book_id(book: str, edition: Edition = SBLGNT) -> str:
    return f"{edition.name}:{book}"


def lemma_id(lemma_nfc: str) -> str:
    # Deliberately unprefixed by edition: the NT and (later) the LXX should
    # meet at the same lemma node wherever the NFC strings agree.
    return f"lemma:{lemma_nfc}"


def sentence_id(first_xml_id: str, edition: Edition = SBLGNT) -> str:
    return f"{edition.name}:s:{first_xml_id}"


def wg_id(first_xml_id: str, depth: int, edition: Edition = SBLGNT) -> str:
    # Two word groups at the same depth never share their leftmost token (they
    # would have to overlap), so (leftmost token, depth) is unique -- and an
    # upstream edit only renames groups inside the subtree it touched.
    return f"{edition.name}:wg:{first_xml_id}.{depth}"


def kind_of(ident: str, edition: Edition | None = SBLGNT) -> str | None:
    editions = EDITIONS.values() if edition is None else (edition,)
    for ed in editions:
        for kind, rx in kinds(ed).items():
            if rx.match(ident):
                return kind
    return None


def token_parts(ident: str, edition: Edition = SBLGNT) -> tuple[int | str, ...]:
    """Groups of a token id (book, chapter, verse, word, …).

    Numeric groups become ints.  The LXX token id starts with its USFM book
    code, so that first group stays a string.
    """
    m = edition.token_re.match(ident)
    if not m:
        raise ValueError(f"not a token id: {ident!r}")
    return tuple(int(g) if g.isdigit() else g for g in m.groups())
