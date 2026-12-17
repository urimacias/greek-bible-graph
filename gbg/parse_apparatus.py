"""Parse the SBLGNT critical apparatus -> variation units, readings and witnesses.

The Faithlife/SBLGNT XML pairs each printed verse heading (``<verse>``) with
one or more apparatus notes (``<note>``).  A note is ``base reading SIGLA ]
variant reading(s)``: the marked SBLGNT reading comes first, then the
editions that support it, then the alternative readings, with ``;`` between
alternatives and ``•`` between variation units in the same verse.

This module keeps the upstream text and records comparisons between printed
editions only.  It never turns an edition siglum into a manuscript witness.
Every unit is aligned deterministically against the SBLGNT token stream,
including:

* non-breaking spaces and leading verse references (``1:2``, ``9``, ``22–23``);
* apparatus markers ``⸀`` / ``⸁`` / ``⸀1`` / ``⸀2`` (occurrence 1, 2, 3, 4)
  and multiple-word markers ``⸂…⸃`` / ``⸄…⸅`` (first / second occurrence);
* ellipsis spans (``…``) whose start and end segments are matched in order;
* ``+`` additions, ``–`` omissions, ``em`` prefixes and bracketed ``⟦…⟧``
  material (support type ``bracketed``);
* edition sigla SBL, WH, WHmarg, WHapp, Treg, Tregmarg, NA28, NA27, NIV, RP,
  TR, Greeven, Holmes.  SBL is always added to the base reading.
"""

from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import books, greek
from .editions import SBLGNT, Edition

SOURCE = "sblgnt-apparatus"
LICENSE = "CC-BY-4.0"
WITNESS_KIND = "edition"
WITNESS_PREFIX = "sblgnt-apparatus:"

#: Every siglum the pinned apparatus prints.  ``em`` is a prefix on the next
#: siglum, not a witness in its own right.
SIGLA = ("SBL", "WH", "WHmarg", "WHapp", "Treg", "Tregmarg", "NA28", "NA27",
         "NIV", "RP", "TR", "Greeven", "Holmes")
SIGLA_SET = frozenset(SIGLA)
SUPPORT_TYPES = ("direct", "margin", "bracketed")

#: Apparatus XML filename stem -> USFM book code.
APPARATUS_FILES = {
    "1Cor": "1CO", "1John": "1JN", "1Pet": "1PE", "1Thess": "1TH", "1Tim": "1TI",
    "2Cor": "2CO", "2John": "2JN", "2Pet": "2PE", "2Thess": "2TH", "2Tim": "2TI",
    "3John": "3JN", "Acts": "ACT", "Col": "COL", "Eph": "EPH", "Gal": "GAL",
    "Heb": "HEB", "Jas": "JAS", "John": "JHN", "Jude": "JUD", "Luke": "LUK",
    "Mark": "MRK", "Matt": "MAT", "Phil": "PHP", "Phlm": "PHM", "Rev": "REV",
    "Rom": "ROM", "Titus": "TIT",
}
BOOK_FILE = {code: f"{stem}.xml" for stem, code in APPARATUS_FILES.items()}

_MARKS = "⸀⸁⸂⸃⸄⸅"
_ELLIPSIS = "…"
_PUNCT_SYMBOLS = "⟦⟧—–"


@dataclass
class Apparatus:
    units: list[dict] = field(default_factory=list)
    readings: list[dict] = field(default_factory=list)
    witnesses: list[dict] = field(default_factory=list)
    anomalies: Counter = field(default_factory=Counter)


@dataclass
class _Alt:
    sign: str
    text: str
    witnesses: list[tuple[str, str]]  # (siglum, support_type)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _strip_marks(text: str) -> str:
    return text.translate(str.maketrans("", "", _MARKS))


def _strip_edges(word: str) -> str:
    while word and (unicodedata.category(word[0]).startswith("P")
                    or word[0] in _PUNCT_SYMBOLS + _MARKS):
        word = word[1:]
    while word and (unicodedata.category(word[-1]).startswith("P")
                    or word[-1] in _PUNCT_SYMBOLS + _MARKS):
        word = word[:-1]
    return word


def _word_tokens(text: str) -> list[tuple[str, str, bool]]:
    """``(greek_key, NFC surface, abbreviated)`` per word, ignoring ellipses."""
    out = []
    for part in re.split(rf"({_ELLIPSIS})", _norm_ws(text)):
        if part == _ELLIPSIS:
            continue
        for raw in part.split():
            abbreviated = raw.endswith(".")
            word = _strip_edges(raw)
            if not word:
                continue
            word = greek.nfc(word)
            key = greek.search_key(word)
            if key:
                out.append((key, word, abbreviated))
    return out


def _alignment_pieces(text: str) -> list[tuple[str, str, bool]]:
    """``("w", key, abbreviated)`` words and ``("e", "…", False)`` ellipses."""
    pieces: list[tuple[str, str, bool]] = []
    for part in re.split(rf"({_ELLIPSIS})", _norm_ws(text)):
        if part == _ELLIPSIS:
            pieces.append(("e", _ELLIPSIS, False))
            continue
        for raw in part.split():
            abbreviated = raw.endswith(".")
            word = _strip_edges(raw)
            if not word:
                continue
            key = greek.search_key(greek.nfc(word))
            if key:
                pieces.append(("w", key, abbreviated))
    return pieces


def _support_type(siglum: str, bracketed: set[str], bracketed_text: bool) -> str:
    if siglum in bracketed or (bracketed_text and siglum == "WH"):
        return "bracketed"
    if siglum.endswith("marg") or siglum.endswith("app"):
        return "margin"
    return "direct"


def _split_witnesses(text: str, mid_fallback: bool = True) -> tuple[str, list[tuple[str, str]]]:
    """Separate a reading's trailing edition sigla from its Greek text."""
    text = _norm_ws(text)
    bracketed: set[str] = set()

    def bracketed_siglum(m: re.Match) -> str:
        name = m.group(1)
        if name in SIGLA_SET:
            bracketed.add(name)
            return f" {name} "
        return m.group(0)

    text = re.sub(r"⟦\s*([A-Za-z0-9]+)\s*⟧", bracketed_siglum, text)
    bracketed_text = "⟦" in text or "⟧" in text
    if bracketed_text:
        text = text.replace("⟦", " ").replace("⟧", " ")
    toks = text.split()
    i = len(toks) - 1
    witnesses: list[tuple[str, str]] = []
    while i >= 0:
        tok = toks[i].strip(".,;:")
        if tok not in SIGLA_SET:
            break
        witnesses.append((tok, _support_type(tok, bracketed, bracketed_text)))
        i -= 1
        if i >= 0 and toks[i] == "em":
            i -= 1
    witnesses.reverse()
    reading = " ".join(toks[:i + 1]).strip()
    if mid_fallback and not witnesses and reading:
        # One long TR insertion prints the siglum mid-note:
        # "+ 7:53–8:11 RP: 53 καὶ ..." (John 7:52).
        names = "|".join(re.escape(s) for s in SIGLA)
        m = re.search(rf"(?:^|\s)(?:em\s+)?({names})\s*:\s*", reading)
        if m:
            siglum = m.group(1)
            reading = (reading[:m.start()] + ": " + reading[m.end():]).strip()
            witnesses = [(siglum, _support_type(siglum, bracketed, bracketed_text))]
    return reading, witnesses


def _extract_marker(text: str) -> tuple[str, int | None]:
    """Remove apparatus markers; return the occurrence ordinal they encode."""
    occ = None
    s = text.strip()
    m = re.match(r"^([⸀⸁])(\d*)\s*", s)
    if m:
        sym, digits = m.group(1), m.group(2)
        if sym == "⸀":
            occ = 1 if not digits else 2 + int(digits)
        else:
            occ = 2 if not digits else 2 + int(digits)
        s = s[m.end():]
    else:
        m = re.match(r"^([⸂⸄])\s*", s)
        if m:
            occ = 1 if m.group(1) == "⸂" else 2
            s = s[m.end():]
    return _strip_marks(s), occ


def _split_alternatives(right: str) -> list[str]:
    """Split on ';' only where it separates readings, not Greek punctuation."""
    parts = right.split(";")
    chunks: list[str] = []
    cur = parts[0]
    for nxt in parts[1:]:
        _, witnesses = _split_witnesses(cur, mid_fallback=False)
        if witnesses:
            chunks.append(cur)
            cur = nxt
        else:
            cur = cur + ";" + nxt
    chunks.append(cur)
    return chunks


def _dedupe_witnesses(witnesses: list[tuple[str, str]]) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    for siglum, support in witnesses:
        if siglum not in seen:
            seen[siglum] = support
        elif support == "bracketed":
            seen[siglum] = support
    return [(s, st) for s, st in seen.items()]


def _parse_note_body(raw: str, cur_ch: int, cur_v: int):
    body = _norm_ws(raw)
    if body.startswith("•"):
        body = body[1:].strip()
    chapter, start_v, end_v = cur_ch, cur_v, cur_v
    m = re.match(r"^(\d+:\d+|\d+)(?:[–-](\d+))?\s+", body)
    if m:
        first = m.group(1)
        if ":" in first:
            ch, vv = first.split(":", 1)
            chapter, start_v = int(ch), int(vv)
        else:
            start_v = int(first)
        end_v = int(m.group(2)) if m.group(2) else start_v
        body = body[m.end():]
    return chapter, start_v, end_v, body.strip()


def _parse_note(raw: str, cur_ch: int, cur_v: int) -> dict:
    chapter, start_v, end_v, body = _parse_note_body(raw, cur_ch, cur_v)
    if "]" not in body:
        raise ValueError(f"apparatus note has no ']': {raw!r}")
    left, right = body.split("]", 1)
    base_with_mark, occ = _extract_marker(_norm_ws(left))
    base_body, base_wits = _split_witnesses(base_with_mark)
    base_text = _norm_ws(_strip_marks(base_body))
    base_wits = _dedupe_witnesses(base_wits + [("SBL", "direct")])
    if not any(s == "SBL" for s, _ in base_wits):
        base_wits.append(("SBL", "direct"))

    alts: list[_Alt] = []
    for chunk in _split_alternatives(right):
        chunk = _norm_ws(chunk)
        sign = ""
        if chunk.startswith("+"):
            sign, chunk = "+", chunk[1:].strip()
        elif chunk.startswith("–") or chunk.startswith("—"):
            sign, chunk = "-", chunk[1:].strip()
        rtext, rwits = _split_witnesses(chunk)
        rtext = _norm_ws(_strip_marks(rtext))
        if sign == "-":
            rtext = ""
        if sign == "" and not rtext and rwits:
            # "⟦WH⟧" on the right marks the base reading as bracketed by WH.
            base_wits = _dedupe_witnesses(base_wits + rwits)
            continue
        if sign == "" and not rtext and not rwits and not chunk:
            continue
        alts.append(_Alt(sign, rtext, _dedupe_witnesses(rwits)))
    return {"chapter": chapter, "start_v": start_v, "end_v": end_v,
            "base_text": base_text, "base_wits": base_wits, "alts": alts, "occ": occ}


def _relation(base_text: str, alt: _Alt) -> str:
    if alt.sign == "-":
        return "omission"
    if alt.sign == "+":
        return "addition"
    base_wf = _word_tokens(base_text)
    alt_wf = _word_tokens(alt.text)
    base_keys = [k for k, _, _ in base_wf]
    alt_keys = [k for k, _, _ in alt_wf]
    base_forms = [w for _, w, _ in base_wf]
    alt_forms = [w for _, w, _ in alt_wf]
    if alt_keys == base_keys:
        return "edition_diff" if alt_forms == base_forms else "orthography"
    if Counter(alt_keys) == Counter(base_keys):
        return "transposition"
    return "substitution"


def _unit_type(base_text: str, alts: list[_Alt]) -> str:
    if not alts:
        return "edition_diff"
    relations = {_relation(base_text, a) for a in alts}
    return relations.pop() if len(relations) == 1 else "edition_diff"


def _token_window(tokens_by_book: dict[str, list[tuple]], book: str,
                  chapter: int, start_v: int, end_v: int) -> tuple[list[tuple], list[tuple]]:
    """Window from the start verse through two verses past its range end."""
    seq = tokens_by_book.get(book, [])
    start_idx = None
    for i, t in enumerate(seq):
        if t[5] == chapter and t[6] == start_v:  # chapter, verse fields
            start_idx = i
            break
    if start_idx is None:
        return [], []
    max_v = max(end_v, start_v + 2)
    window = []
    for t in seq[start_idx:]:
        if t[5] != chapter:
            break
        if t[6] > max_v:
            break
        window.append(t)
    return seq[start_idx:], window


def _align(window: list[tuple], pieces: list[tuple], occ: int | None):
    segments: list[list[tuple[str, bool]]] = []
    cur: list[tuple[str, bool]] = []
    for kind, key, abbrev in pieces:
        if kind == "w":
            cur.append((key, abbrev))
        elif cur:
            segments.append(cur)
            cur = []
    if cur:
        segments.append(cur)
    if not segments or not window:
        return None

    def seg_match(i: int, seg: list[tuple[str, bool]]) -> bool:
        if i + len(seg) > len(window):
            return False
        for off, (key, abbrev) in enumerate(seg):
            token_key = window[i + off][4]
            if token_key == key:
                continue
            if abbrev and len(key) >= 2 and token_key.startswith(key):
                continue
            return False
        return True

    matches: list[tuple[int, int]] = []

    def walk(si: int, start: int, first: int | None, last: int | None) -> None:
        if si == len(segments):
            matches.append((first, last))  # type: ignore[arg-type]
            return
        seg = segments[si]
        for i in range(start, len(window) - len(seg) + 1):
            if seg_match(i, seg):
                if si == 0:
                    walk(1, i + len(seg), i, i + len(seg) - 1)
                else:
                    walk(si + 1, i + len(seg), first, i + len(seg) - 1)

    walk(0, 0, None, None)
    if not matches:
        return None
    if occ is not None:
        if 1 <= occ <= len(matches):
            return matches[occ - 1]
        return None
    return matches[0]


def parse(paths: list[Path], tokens: list[dict],
          edition: Edition = SBLGNT) -> Apparatus:
    """Parse apparatus XML files and align units to this edition's tokens."""
    res = Apparatus()
    if edition.name != "sblgnt":
        return res
    res.anomalies["apparatus.unaligned_units"] = 0

    # Compact token tuple used by _token_window/_align:
    #   0 id, 1 xml_id, 2 word, 3 surface, 4 search_key, 5 chapter, 6 verse
    compact: dict[str, list[tuple]] = {}
    for tok in tokens:
        surface = greek.nfc(tok["surface"])
        rec = (
            tok["id"], tok.get("xml_id"), int(tok["word"]), surface,
            greek.search_key(surface), int(tok["chapter"]), int(tok["verse"]),
        )
        compact.setdefault(tok["book"], []).append(rec)
    for seq in compact.values():
        seq.sort(key=lambda t: (t[5], t[6], t[2], t[0]))

    verse_ord: Counter = Counter()
    cur_book: str | None = None
    for path in sorted(paths):
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError as exc:
            res.anomalies["apparatus.xml_error"] += 1
            continue
        cur_ch = cur_v = None
        cur_book = None
        for el in root:
            if el.tag == "verse":
                m = re.match(r"^(.+?)\s+(\d+):(\d+)$", _norm_ws(el.text or ""))
                if not m:
                    res.anomalies["apparatus.bad_verse_heading"] += 1
                    continue
                try:
                    book = books.lookup(m.group(1))
                except (books.UnknownBook, books.AmbiguousBook):
                    res.anomalies["apparatus.unknown_book"] += 1
                    continue
                cur_ch, cur_v = int(m.group(2)), int(m.group(3))
                cur_book = book.code
            elif el.tag == "note" and cur_ch is not None and cur_book is not None:
                try:
                    note = _parse_note(el.text or "", cur_ch, cur_v)
                except ValueError:
                    res.anomalies["apparatus.malformed_note"] += 1
                    continue
                chapter = note["chapter"]
                start_v = note["start_v"]
                end_v = note["end_v"]
                base_text = note["base_text"]
                pieces = _alignment_pieces(base_text)
                if not any(kind == "w" for kind, _, _ in pieces):
                    res.anomalies["apparatus.unaligned_units"] += 1
                    continue
                _, window = _token_window(compact, cur_book, chapter, start_v, end_v)
                span = _align(window, pieces, note["occ"])
                if span is None:
                    res.anomalies["apparatus.unaligned_units"] += 1
                    continue
                st, en = span
                start_rec = window[st]
                end_rec = window[en]
                unit_type = _unit_type(base_text, note["alts"])
                anchor_pos = "after" if unit_type == "addition" else "at"
                unit_verse = f"{edition.name}:{cur_book}.{start_rec[5]}.{start_rec[6]}"
                verse_ord[unit_verse] += 1
                uord = verse_ord[unit_verse]
                unit_id = f"{edition.name}:vu:{cur_book}.{start_rec[5]}.{start_rec[6]}.{uord}"
                end_token = None if anchor_pos == "after" else end_rec[0]
                res.units.append({
                    "id": unit_id,
                    "edition": edition.name,
                    "verse_id": unit_verse,
                    "start_token_id": start_rec[0],
                    "end_token_id": end_token,
                    "anchor_pos": anchor_pos,
                    "unit_type": unit_type,
                    "base_text": base_text,
                    "source_dataset": SOURCE,
                    "license": LICENSE,
                })
                base_wf = _word_tokens(base_text)
                base_keys = [k for k, _, _ in base_wf]
                base_forms = [w for _, w, _ in base_wf]

                def add_reading(reading_ord: int, is_base: bool, text: str,
                                wits: list[tuple[str, str]]) -> str:
                    rid = (f"{edition.name}:vr:{cur_book}.{start_rec[5]}."
                           f"{start_rec[6]}.{uord}.{reading_ord}")
                    if is_base:
                        lemma_impact = False
                        morph_impact = False
                    else:
                        awf = _word_tokens(text)
                        akeys = [k for k, _, _ in awf]
                        aforms = [w for _, w, _ in awf]
                        lemma_impact = Counter(akeys) != Counter(base_keys)
                        morph_impact = Counter(aforms) != Counter(base_forms)
                    normalized = greek.nfc(_norm_ws(text))
                    res.readings.append({
                        "id": rid, "unit_id": unit_id, "reading_ord": reading_ord,
                        "is_base": is_base, "reading_text": text,
                        "normalized_text": normalized,
                        "lemma_impact": lemma_impact, "morph_impact": morph_impact,
                        "syntax_impact_flag": False,
                    })
                    seen = set()
                    for siglum, support in wits:
                        if siglum in seen:
                            continue
                        seen.add(siglum)
                        wid = f"{WITNESS_PREFIX}{siglum}"
                        res.witnesses.append({
                            "reading_id": rid, "witness_id": wid,
                            "witness_kind": WITNESS_KIND, "siglum": siglum,
                            "date_range": None, "support_type": support,
                        })
                    return rid

                add_reading(1, True, base_text, note["base_wits"])
                for n, alt in enumerate(note["alts"], 2):
                    add_reading(n, False, alt.text, alt.witnesses)
    return res
