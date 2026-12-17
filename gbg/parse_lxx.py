"""Parse the Brenton LXX verse text and vref index.

BibleNLP/ebible publishes the Brenton Greek Septuagint as two line-aligned
files: ``corpus/grc-grcbrent.txt`` holds one verse per line and
``metadata/vref.txt`` names that verse (``RUT 1:1``).  This module pairs them,
keeps only books this edition owns (MACULA numbers 1-39 and 67-85), and
tokenizes each verse into clean Greek words.

The build has no morphology or lemma layer for Brenton.  Tokens therefore
carry only the surface word, its trailing punctuation (``after``), and the
NFC normalisation.  IDs are deterministic from the verse reference and the
1-based word number::

    lxx:<USFM>.<ch>.<v>.w<word_no>
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import books as books_mod, greek
from .editions import LXX, Edition

SOURCE = "brenton-lxx"
PAGE_SOURCE = "lxx-apparatus-pages"
PAGE_LICENSE = "LicenseRef-PublicDomain"
CORPUS_PATH = "corpus/grc-grcbrent.txt"
VREF_PATH = "metadata/vref.txt"
PAGES_PATH = "lxx_apparatus_pages.tsv"

#: Brenton has no critical apparatus in Tier 1.  These constants still let the
#: shared lint rule run against the empty variant tables and make a future
#: Swete/Brenton comparison easy to load.
WITNESS_KIND = "edition"
SIGLA = ("Brenton", "Swete", "Brooke-McLean")
SUPPORT_TYPES = ("direct", "margin", "bracketed")

_VREF = re.compile(r"^([1-4A-Z][A-Z0-9]{2}) (\d+):(\d+)$")


class LxxError(ValueError):
    pass


@dataclass
class Parsed:
    tokens: list[dict] = field(default_factory=list)
    anomalies: Counter = field(default_factory=Counter)


def _is_word_char(ch: str) -> bool:
    """True for Greek letters, combining marks, and elision marks."""
    return (ch.isalpha() or unicodedata.category(ch).startswith("M")
            or ch in greek.ELISION)


def _split_punctuation(raw: str) -> tuple[str, str, str]:
    """Split ``raw`` into (leading punctuation, word core, trailing punctuation)."""
    i = 0
    while i < len(raw) and not _is_word_char(raw[i]):
        i += 1
    j = len(raw)
    while j > i and not _is_word_char(raw[j - 1]):
        j -= 1
    return raw[:i], raw[i:j], raw[j:]


def _tokenize(line: str) -> tuple[list[tuple[str, str]], int]:
    """Return ``[(surface, after), ...]`` and a count of orphan punctuation runs."""
    out: list[list[str]] = []
    orphan = 0
    for raw in line.split():
        lead, core, trail = _split_punctuation(raw)
        if not core:
            if out:
                out[-1][1] += greek.nfc(raw)
            else:
                orphan += 1
            continue
        if lead:
            if out:
                out[-1][1] += greek.nfc(lead)
            else:
                orphan += 1
        surface = greek.nfc(core)
        after = greek.nfc(trail) if trail else " "
        out.append([surface, after])
    return [(surface, after) for surface, after in out], orphan


def parse(corpus_path: Path, vref_path: Path, edition: Edition = LXX,
          books: set[str] | None = None) -> Parsed:
    """Pair a Brenton corpus with its vref index and return token rows.

    ``books`` restricts output to those USFM codes.  Lines for books
    outside this edition, or for the empty books Brenton publishes with blank
    verses, are skipped.
    """
    if edition.name != "lxx":
        raise LxxError(f"parse_lxx requires the lxx edition, got {edition.name!r}")
    wanted = None if books is None else {c.strip().upper() for c in books}
    corpus = Path(corpus_path).read_text(encoding="utf-8").splitlines()
    vrefs = Path(vref_path).read_text(encoding="utf-8").splitlines()
    if len(corpus) != len(vrefs):
        raise LxxError(
            f"{corpus_path}: {len(corpus)} text lines vs {len(vrefs)} vref lines")

    res = Parsed()
    for lineno, (vref_line, text) in enumerate(zip(vrefs, corpus), start=1):
        m = _VREF.match(vref_line.strip())
        if not m:
            raise LxxError(f"{vref_path}:{lineno}: bad vref {vref_line!r}")
        book_code, chapter, verse = m.group(1), int(m.group(2)), int(m.group(3))
        if wanted is not None and book_code not in wanted:
            continue
        book = books_mod.BY_CODE.get(book_code)
        if book is None or book.num not in edition.book_nums:
            continue
        if not text.strip():
            continue
        words, orphan = _tokenize(text.strip())
        if orphan:
            res.anomalies["lxx.orphan_punctuation"] += orphan
        for word_no, (surface, after) in enumerate(words, start=1):
            xml_id = f"{book_code}.{chapter}.{verse}.w{word_no}"
            res.tokens.append({
                "id": f"{edition.name}:{xml_id}",
                "xml_id": xml_id,
                "ref": f"{book_code} {chapter}:{verse}!{word_no}",
                "book": book_code,
                "chapter": chapter,
                "verse": verse,
                "word": word_no,
                "surface": surface,
                "after": after,
                "normalized": greek.nfc(surface),
                "surface_key": greek.search_key(surface),
            })

    res.tokens.sort(key=lambda t: (
        books_mod.BY_CODE[t["book"]].num, t["chapter"], t["verse"], t["word"]))
    return res


def parse_book(corpus_path: Path, vref_path: Path, book: str,
               edition: Edition = LXX) -> Parsed:
    """Convenience wrapper for a one-book subset."""
    return parse(corpus_path, vref_path, edition=edition, books={book})
