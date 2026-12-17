"""Parse the OSHB Ketiv-Qere apparatus -> variation units, readings and witnesses.

The Open Scriptures Hebrew Bible (OSHB / morphhb) marks a Ketiv word with
``<w type="x-ketiv">`` and places the Qere reading in the following
``<note type="variant"><rdg type="x-qere">``.  Three shapes occur:

* standard Ketiv/Qere: one or more Ketiv words and one or more Qere words;
* Qere velo Ketiv: a standalone Qere note with no Ketiv word;
* Ketiv velo Qere: a Ketiv word (or words) followed by an empty Qere note.

The WLC token stream follows the read (Qere) text.  A dropped Ketiv leaves a
gap in word numbering, while the Qere words themselves are present in order.
This module aligns each Qere reading to those tokens by point-free word key,
tracking a cursor through the verse so repeated words match in sequence.  A
Ketiv with no Qere is anchored after the preceding matched Qere word (or
before the verse's first token when it starts the verse).

The apparatus records the Masoretic notes only.  It never turns a note into a
manuscript witness, and it never invents a Qere word that the source omits.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import books, hebrew
from .editions import WLC, Edition

SOURCE = "oshb-morphhb"
LICENSE = "CC-BY-4.0"
WITNESS_KIND = "masoretic_note"
SIGLA = ("Qere", "Ketiv")
SUPPORT_TYPES = ("direct", "margin", "bracketed")
PAGE_SOURCE = "bhk-1909-pages"
PAGE_LICENSE = "LicenseRef-PublicDomain"


@dataclass
class Apparatus:
    units: list[dict] = field(default_factory=list)
    readings: list[dict] = field(default_factory=list)
    witnesses: list[dict] = field(default_factory=list)
    anomalies: Counter = field(default_factory=Counter)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _element_text(el: ET.Element) -> str:
    return "".join(el.itertext()).strip()


def _is_ketiv_word(el: ET.Element) -> bool:
    return _local(el.tag) == "w" and el.attrib.get("type") == "x-ketiv"


def _is_ketiv_maqqef(el: ET.Element) -> bool:
    return (_local(el.tag) == "seg" and el.attrib.get("type") == "x-maqqef"
            and el.attrib.get("subType") == "x-ketiv")


def _is_qere_note(el: ET.Element) -> bool:
    if _local(el.tag) != "note":
        return False
    return any(_local(x.tag) == "rdg" and x.attrib.get("type") == "x-qere" for x in el)


def _qere_words(note: ET.Element) -> list[str]:
    out = []
    for rdg in note:
        if _local(rdg.tag) == "rdg" and rdg.attrib.get("type") == "x-qere":
            for w in rdg:
                if _local(w.tag) == "w":
                    out.append(_element_text(w))
    return out


def _clean_word(text: str) -> str:
    """Strip OSHB morpheme slashes and compose NFC."""
    return hebrew.nfc(text.replace("/", "").strip())


def _clean_words(words: list[str]) -> list[str]:
    return [cleaned for w in words if (cleaned := _clean_word(w))]


def _phrase(words: list[str]) -> str:
    return " ".join(words)


def _norm_text(text: str) -> str:
    return hebrew.nfc(" ".join(text.split()))


def _token_groups(tokens: list[dict], edition: Edition) -> dict[str, list[dict]]:
    """Group WLC morphs into words by (verse_id, word), in canonical order."""
    grouped: dict[tuple[str, int], list[dict]] = {}
    for tok in tokens:
        vid = f"{edition.name}:{tok['book']}.{int(tok['chapter'])}.{int(tok['verse'])}"
        grouped.setdefault((vid, int(tok["word"])), []).append(tok)
    by_verse: dict[str, list[dict]] = {}
    for (vid, word), toks in sorted(grouped.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        toks.sort(key=lambda t: (int(t.get("morph_no", 0)), t["id"]))
        joined = hebrew.nfc("".join(t.get("surface") or "" for t in toks))
        by_verse.setdefault(vid, []).append({
            "word": word,
            "tokens": toks,
            "key": hebrew.key(joined),
        })
    return by_verse


def parse(paths: list[Path], tokens: list[dict],
          edition: Edition = WLC) -> Apparatus:
    """Parse OSHB XML files and align Ketiv-Qere units to this edition's tokens."""
    res = Apparatus()
    res.anomalies["apparatus.unaligned_units"] = 0
    if edition.name != "wlc":
        return res

    words_by_verse = _token_groups(tokens, edition)
    book_cache: dict[str, books.Book] = {}

    for path in sorted(paths):
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            res.anomalies["apparatus.xml_error"] += 1
            continue
        for verse in root.iter():
            if _local(verse.tag) != "verse":
                continue
            osis_id = verse.attrib.get("osisID")
            if not osis_id:
                res.anomalies["apparatus.bad_verse_heading"] += 1
                continue
            m = re.match(r"^(.+?)\.(\d+)\.(\d+)$", osis_id)
            if not m:
                res.anomalies["apparatus.bad_verse_heading"] += 1
                continue
            book_name, chapter, verse_num = m.group(1), int(m.group(2)), int(m.group(3))
            book = book_cache.get(book_name)
            if book is None:
                try:
                    book = books.lookup(book_name)
                except (books.UnknownBook, books.AmbiguousBook):
                    res.anomalies["apparatus.unknown_book"] += 1
                    continue
                book_cache[book_name] = book
            vid = f"{edition.name}:{book.code}.{chapter}.{verse_num}"
            wlc_words = words_by_verse.get(vid)
            if not wlc_words:
                # Subset builds include only some books/verses; skip the rest.
                continue

            cursor = 0
            last_matched: int | None = None
            unit_ord = 0

            def emit(ketiv_raw: list[str], qere_raw: list[str]) -> None:
                nonlocal cursor, last_matched, unit_ord
                ketiv_words = _clean_words(ketiv_raw)
                qere_words = _clean_words(qere_raw)
                ketiv_clean = _phrase(ketiv_words)
                qere_clean = _phrase(qere_words)

                if qere_words:
                    qere_keys = [hebrew.key(w) for w in qere_words]
                    found = None
                    last_start = len(wlc_words) - len(qere_keys)
                    for start in range(cursor, last_start + 1):
                        if all(wlc_words[start + i]["key"] == qere_keys[i]
                               for i in range(len(qere_keys))):
                            found = start
                            break
                    if found is None:
                        res.anomalies["apparatus.unaligned_units"] += 1
                        return
                    matched = wlc_words[found:found + len(qere_keys)]
                    anchor_pos = "at"
                    start_token_id = matched[0]["tokens"][0]["id"]
                    end_token_id = matched[-1]["tokens"][-1]["id"]
                    last_matched = found + len(qere_keys) - 1
                    cursor = found + len(qere_keys)
                else:
                    # Ketiv velo Qere: no Qere word exists in the token stream.
                    if last_matched is not None:
                        anchor_pos = "after"
                        start_token_id = wlc_words[last_matched]["tokens"][-1]["id"]
                    else:
                        anchor_pos = "before"
                        start_token_id = wlc_words[0]["tokens"][0]["id"]
                    end_token_id = None

                unit_ord += 1
                unit_id = (f"{edition.name}:vu:{book.code}.{chapter}."
                           f"{verse_num}.{unit_ord}")
                res.units.append({
                    "id": unit_id,
                    "edition": edition.name,
                    "verse_id": vid,
                    "start_token_id": start_token_id,
                    "end_token_id": end_token_id,
                    "anchor_pos": anchor_pos,
                    "unit_type": "ketiv_qere",
                    "base_text": qere_clean,
                    "source_dataset": SOURCE,
                    "license": LICENSE,
                })
                lemma_impact = hebrew.key(qere_clean) != hebrew.key(ketiv_clean)
                morph_impact = hebrew.nfc(qere_clean) != hebrew.nfc(ketiv_clean)
                rid1 = f"{edition.name}:vr:{book.code}.{chapter}.{verse_num}.{unit_ord}.1"
                rid2 = f"{edition.name}:vr:{book.code}.{chapter}.{verse_num}.{unit_ord}.2"
                res.readings.append({
                    "id": rid1, "unit_id": unit_id, "reading_ord": 1,
                    "is_base": True, "reading_text": qere_clean,
                    "normalized_text": _norm_text(qere_clean),
                    "lemma_impact": False, "morph_impact": False,
                    "syntax_impact_flag": False,
                })
                res.readings.append({
                    "id": rid2, "unit_id": unit_id, "reading_ord": 2,
                    "is_base": False, "reading_text": ketiv_clean,
                    "normalized_text": _norm_text(ketiv_clean),
                    "lemma_impact": lemma_impact, "morph_impact": morph_impact,
                    "syntax_impact_flag": False,
                })
                for rid, siglum in ((rid1, "Qere"), (rid2, "Ketiv")):
                    res.witnesses.append({
                        "reading_id": rid,
                        "witness_id": f"{SOURCE}:{siglum}",
                        "witness_kind": WITNESS_KIND,
                        "siglum": siglum,
                        "date_range": None,
                        "support_type": "direct",
                    })

            children = list(verse)
            i = 0
            while i < len(children):
                el = children[i]
                if _is_ketiv_word(el):
                    ketiv_raw: list[str] = []
                    qere_raw: list[str] | None = None
                    j = i
                    while j < len(children):
                        cur = children[j]
                        if _is_ketiv_word(cur):
                            ketiv_raw.append(_element_text(cur))
                            j += 1
                            continue
                        if _is_ketiv_maqqef(cur):
                            j += 1
                            continue
                        if _is_qere_note(cur):
                            qere_raw = _qere_words(cur)
                            j += 1
                            break
                        if _local(cur.tag) == "note":
                            # An annotation between Ketiv words, e.g. OSHB's M note.
                            j += 1
                            continue
                        break
                    if qere_raw is not None:
                        emit(ketiv_raw, qere_raw)
                    else:
                        res.anomalies["apparatus.ketiv_without_qere"] += 1
                    i = j if qere_raw is not None else i + 1
                    continue
                if _is_qere_note(el):
                    emit([], _qere_words(el))
                    i += 1
                    continue
                if _local(el.tag) == "w":
                    # A normal OSHB word advances the WLC cursor too, so a
                    # Ketiv velo Qere anchors after the right read word.
                    word_key = hebrew.key(_clean_word(_element_text(el)))
                    if word_key:
                        for idx in range(cursor, len(wlc_words)):
                            if wlc_words[idx]["key"] == word_key:
                                cursor = idx + 1
                                last_matched = idx
                                break
                i += 1
    return res
