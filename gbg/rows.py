"""Raw MACULA word records -> token rows, many-to-many edges, anomaly counts.

MACULA publishes every word twice: as a row of the flat TSV, and as a ``<w>``
element of the lowfat trees, with the same field names. The build reads both,
builds rows from the TREE copy, and uses the TSV as an independent cross-check
(``store.agreement``). Over the full SBLGNT the two disagree on 19 fields, and
on every one that can be adjudicated the tree copy is right: the TSV glues
punctuation into seven words (``εἰσιν;;``, ``ἀλλ’·``, ``ἐπ᾿`` with a bare-space
``after``, where ~18,000 other rows put it in ``after``), misspells one gloss
("minster"), and drops one word's role. The disagreements are pinned in the
manifest, so a new upstream commit that changes them is a reviewed diff.

Three details here have each cost someone a day elsewhere:

* ``subjref`` / ``referent`` are space-separated id lists, and ``frame`` is
  ``ROLE:id;id ROLE:id`` -- whitespace between roles, ``;`` between the ids
  filling one role. ``n00000000000`` is MACULA's sentinel for an implicit
  participant (an unexpressed argument), not a token: it becomes an edge with
  ``implicit = true`` and a NULL target, never a dangling reference.
* ``subjref`` is COREFERENCE -- the resolved referent of a verb's subject --
  not the syntactic subject. Most of its targets sit outside the verb's
  verse. The syntactic subject lives in the tree (``wg/@role = 's'``). The
  edge is therefore named ``has_subject``, and the schema doc warns about it.
* An empty attribute (``english=""``) and an empty TSV cell are the same
  absence. Both become ``None`` before anything compares them.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from . import books, greek, hebrew, ids
from .editions import SBLGNT, Edition

#: Upstream field -> our column. Upstream names are shared by TSV and lowfat;
#: ``text`` is the TSV column and the ``<w>`` element's text.
COLUMNS = {
    "ref": "ref", "role": "role", "class": "pos", "type": "type",
    "english": "english", "gloss": "gloss", "text": "surface", "after": "after",
    "lemma": "lemma", "normalized": "normalized", "strong": "strong", "morph": "morph",
    "person": "person", "number": "number", "gender": "gender", "case": "gcase",
    "tense": "tense", "voice": "voice", "mood": "mood", "degree": "degree",
}
#: Fields that become edges rather than token attributes.
EDGE_FIELDS = ("frame", "subjref", "referent")
#: Every field a raw word record carries (what the two sources are compared on).
FIELDS = (*COLUMNS, *EDGE_FIELDS)
#: Identity strings: stored NFC, compared NFC.
NFC_FIELDS = ("text", "lemma", "normalized")

#: WLC upstream field -> our column. ``class`` stays ``class`` (Greek maps it to ``pos``).
COLUMNS_HE = {
    "ref": "ref", "class": "class", "pos": "pos", "type": "type",
    "english": "english", "gloss": "gloss", "text": "surface", "after": "after",
    "lemma": "lemma", "strongnumberx": "strong", "morph": "morph",
    "person": "person", "number": "number", "gender": "gender",
    "stem": "stem", "state": "state", "lang": "lang",
    "greek": "greek", "greekstrong": "greek_strong",
}
EDGE_FIELDS_HE = ("frame", "subjref", "participantref")
FIELDS_HE = (*COLUMNS_HE, *EDGE_FIELDS_HE)
NFC_FIELDS_HE = ("text", "lemma")


def columns_for(edition: Edition = SBLGNT) -> dict[str, str]:
    return COLUMNS_HE if edition.name == "wlc" else COLUMNS


def edge_fields_for(edition: Edition = SBLGNT) -> tuple[str, ...]:
    return EDGE_FIELDS_HE if edition.name == "wlc" else EDGE_FIELDS


def fields_for(edition: Edition = SBLGNT) -> tuple[str, ...]:
    return FIELDS_HE if edition.name == "wlc" else FIELDS


def tsv_fields_for(edition: Edition = SBLGNT) -> tuple[str, ...]:
    return fields_for(edition)


def nfc_fields(edition: Edition = SBLGNT) -> tuple[str, ...]:
    return NFC_FIELDS_HE if edition.name == "wlc" else NFC_FIELDS


@dataclass
class Rows:
    tokens: list[dict] = field(default_factory=list)
    refers_to: list[dict] = field(default_factory=list)
    has_subject: list[dict] = field(default_factory=list)
    frame_arg: list[dict] = field(default_factory=list)
    anomalies: Counter = field(default_factory=Counter)


def clean(record: dict, edition: Edition = SBLGNT) -> dict:
    """Empty -> None; identity strings stay as written (NFC happens in build)."""
    return {f: (record.get(f) or None) for f in fields_for(edition)}


def _edge(src: str, target: str, ordinal: int, anomalies: Counter, kind: str,
          edition: Edition = SBLGNT, **extra) -> dict:
    implicit = target == edition.implicit_xmlid
    if not implicit and not ids.xmlid_re(edition).match(target):
        anomalies[f"{kind}.malformed_target"] += 1
    dst = None if implicit else ids.token_id(target, edition)
    if dst == src:
        anomalies[f"{kind}.self_reference"] += 1
    if implicit:
        anomalies[f"{kind}.implicit"] += 1
    return {"src": src, "dst": dst, "implicit": implicit, "ord": ordinal,
            "tier": "data", "confidence": None, "source": edition.source, **extra}


def _norm_target(target: str, edition: Edition) -> str:
    """WLC frame and coreference targets omit the leading ``o``."""
    if edition.name == "wlc" and len(target) == 12 and target.isdigit():
        return "o" + target
    return target


def build(records: dict[str, dict], edition: Edition = SBLGNT) -> Rows:
    """Token and edge rows from ``xml_id -> raw record``, in id (surface) order."""
    res = Rows()
    cols = columns_for(edition)
    identity = nfc_fields(edition)
    norm = hebrew.nfc if edition.normalizer == "hebrew" else greek.nfc
    hebrew_ed = edition.name == "wlc"
    # NFC lemma -> distinct raw lemma strings. A set larger than one is a collision.
    lemma_raw: dict[str, set[str]] = {}
    suffixed_lemmas: set[str] = set()
    exact_lemmas: set[str] = set()
    for xml_id in sorted(records):
        raw = records[xml_id]
        if not ids.xmlid_re(edition).match(xml_id):
            raise ValueError(f"bad xml:id {xml_id!r}")
        tok = {ours: raw.get(up) for up, ours in cols.items()}
        raw_lemma = tok.get("lemma")
        for up in identity:
            ours = cols[up]
            v = tok[ours]
            if v is not None and norm(v) != v:
                res.anomalies[f"input_not_nfc.{up}"] += 1
                tok[ours] = norm(v)
        book = books.by_num(int(xml_id[1:3]), edition)
        if book is None:
            raise ValueError(f"{xml_id}: book number is not in this edition")
        tid = ids.token_id(xml_id, edition)
        tok.update(id=tid, xml_id=xml_id, book=book.code, chapter=int(xml_id[3:6]),
                   verse=int(xml_id[6:9]), word=int(xml_id[9:12]))
        if hebrew_ed:
            tok["morph_no"] = int(xml_id[12])
            tok["surface"] = tok["surface"] or ""
            tok["after"] = tok["after"] or ""
            tok["normalized"] = hebrew.nfc(tok["surface"])
            tok["conjugation"] = tok["type"] if tok["pos"] == "verb" else None
            if xml_id.endswith("ה"):
                res.anomalies["token.elided_article"] += 1
            if tok["lemma"] is None:
                res.anomalies["token.lemma_absent"] += 1
            if raw_lemma is not None and "\u034f" in raw_lemma:
                res.anomalies["lemma.cgj_rows"] += 1
            if raw_lemma is not None:
                lemma_raw.setdefault(tok["lemma"], set()).add(raw_lemma)
            strong = tok["strong"]
            if strong and not strong[-1].isdigit():
                res.anomalies["strong.suffixed"] += 1
                if tok["lemma"] is not None:
                    suffixed_lemmas.add(tok["lemma"])
            elif strong and strong[-1].isdigit() and tok["lemma"] is not None:
                exact_lemmas.add(tok["lemma"])
            if tok["lang"] == "A":
                res.anomalies["token.aramaic"] += 1
        res.tokens.append(tok)

        ref_field = "participantref" if hebrew_ed else "referent"
        for n, t in enumerate((raw.get(ref_field) or "").split(), 1):
            if hebrew_ed:
                t = _norm_target(t, edition)
            res.refers_to.append(_edge(tid, t, n, res.anomalies, "refers_to", edition))
        for n, t in enumerate((raw.get("subjref") or "").split(), 1):
            if hebrew_ed:
                t = _norm_target(t, edition)
            res.has_subject.append(_edge(tid, t, n, res.anomalies, "has_subject", edition))
        n = 0
        for part in (raw.get("frame") or "").split():
            role, sep, targets = part.partition(":")
            if not sep or not role:
                res.anomalies["frame_arg.malformed"] += 1
                continue
            if not targets:
                # Upstream names a role with no filler ("A2:"): twice in the
                # SBLGNT. Counted, not invented.
                res.anomalies["frame_arg.empty_role"] += 1
                continue
            for t in targets.split(";"):
                if hebrew_ed and t == "":
                    res.anomalies["frame_arg.empty_targets_dropped"] += 1
                    continue
                if hebrew_ed:
                    t = _norm_target(t, edition)
                n += 1
                res.frame_arg.append(_edge(tid, t, n, res.anomalies, "frame_arg", edition,
                                           arg_role=role))
    if hebrew_ed:
        res.anomalies["lemma.nfc_collision"] = sum(
            1 for raws in lemma_raw.values() if len(raws) > 1)
        res.anomalies["strong.suffix_only_lemmas"] = len(suffixed_lemmas - exact_lemmas)
    return res
