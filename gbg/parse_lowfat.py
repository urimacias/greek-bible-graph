"""MACULA "lowfat" syntax trees -> sentences, word groups, per-token tree facts.

Lowfat nests ``book > sentence > wg* > w``: a word group (``wg``) carries a
class (clause, noun phrase, ...), a rule, and a role in its parent; a word
(``w``) is a token, identified by ``xml:id`` exactly as in the TSV.

Structural facts this parser relies on, measured over all 27 books:

* Every sentence has exactly one root node. In 8,009 of 8,010 it is a word
  group; in one it is a lone word. So "root" means root *node*, and a token
  can have no parent word group.
* Trees are deep -- up to 156 levels -- so the walk is iterative.
* Sentences and verses are independent hierarchies over the same tokens:
  Phlm 1:1-2 is one sentence, Phlm 1:20 is split across two. Verse
  membership is therefore taken from each word's own ``ref``; the
  ``<milestone>`` elements inside ``<p>`` are mis-placed (``PHM 1:2`` sits
  before Παῦλος) and are ignored along with the rest of ``<p>``.
* Tree order is not surface order (words are re-ordered into constituents;
  6,038 are marked ``discontinuous``). ``tree_ord`` records the former;
  surface order comes from the id.
* Word groups have no ids. They are minted as (leftmost token, depth) --
  see ``ids.wg_id`` -- and are build-local, never citable. Macula's own
  ``nodeId`` survives on a minority of groups and is kept as an attribute.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from .editions import SBLGNT, Edition
from .lowfat import (
    XML_ID,
    W_TREE_ATTRS,
    WG_ATTRS,
    LowfatError,
    LowfatResult,
    walk_sentence,
)


def parse_book(path: Path, res: LowfatResult | None = None,
               edition: Edition = SBLGNT) -> LowfatResult:
    res = res or LowfatResult(edition=edition)
    book = None
    for event, el in ET.iterparse(path, events=("start", "end")):
        if event == "start" and el.tag == "book":
            book = el.attrib.get("id")
            if not book:
                raise LowfatError(f"{path}: <book> without id")
        elif event == "end" and el.tag == "sentence":
            walk_sentence(el, book, edition, res)
            el.clear()
    return res


def parse(paths: list[Path], edition: Edition = SBLGNT) -> LowfatResult:
    res = LowfatResult(edition=edition)
    for p in paths:
        parse_book(p, res, edition)
    return res
