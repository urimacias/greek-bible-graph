"""Shared lowfat tree walk for SBLGNT and WLC.

``book > sentence > wg* > w``. Word groups have no ids. A token can be the
sentence root. The walk is iterative because trees are deep. See
``parse_lowfat`` for the book/file loop.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field

from . import ids, rows
from .editions import SBLGNT, Edition

XML_ID = "{http://www.w3.org/XML/1998/namespace}id"

#: wg attribute -> our column. ``Rule`` (capitalised) appears on the groups
#: that also carry a ``nodeId``; it is the same field and is coalesced.
WG_ATTRS = {"class": "class", "rule": "rule", "Rule": "rule", "role": "role", "type": "type",
            "articular": "articular", "junction": "junction", "predication": "predication",
            "clauseType": "clause_type", "nodeId": "upstream_node_id"}
#: Tree-only token facts lowfat has and the TSV lacks.
W_TREE_ATTRS = {"discontinuous": "discontinuous", "rule": "rule", "junction": "junction"}

WG_ATTRS_HE = {"class": "class", "rule": "rule", "role": "role", "articular": "articular",
               "head": "head", "clausetype": "clause_type"}
W_TREE_ATTRS_HE = {"role": "role"}


class LowfatError(ValueError):
    pass


@dataclass
class LowfatResult:
    sentences: list[dict] = field(default_factory=list)
    wgs: list[dict] = field(default_factory=list)
    #: xml_id -> tree facts for that token
    token_tree: dict[str, dict] = field(default_factory=dict)
    #: xml_id -> raw word record (same field names as the TSV); rows are built
    #: from these, and the TSV's copy is checked against them
    token_attrs: dict[str, dict] = field(default_factory=dict)
    dominance: list[tuple[str, str, int]] = field(default_factory=list)
    anomalies: Counter = field(default_factory=Counter)
    edition: Edition = SBLGNT


def _head(value: str | None) -> bool | None:
    if value == "true":
        return True
    if value == "false":
        return False
    return None


def walk_sentence(sentence: ET.Element, book: str, edition: Edition, res: LowfatResult) -> None:
    roots = [c for c in sentence if c.tag in ("wg", "w")]
    if len(roots) != 1:
        raise LowfatError(f"{book}: a sentence has {len(roots)} root nodes, expected 1")

    # Pass 1: every word under each node, to find leftmost tokens (ids sort in
    # surface order: fixed-width digits). WLC <c> is a compound word, not a group.
    leftmost: dict[int, str] = {}
    words: list[ET.Element] = []
    hebrew = edition.name == "wlc"

    def take_word(node: ET.Element, word: ET.Element, firsts: dict[int, str]) -> None:
        words.append(word)
        x = word.attrib.get(XML_ID)
        if not x:
            raise LowfatError(f"{book}: a word without xml:id")
        if id(node) not in firsts or x < firsts[id(node)]:
            firsts[id(node)] = x

    def collect(el: ET.Element) -> str:
        stack = [(el, iter(el))]
        firsts: dict[int, str] = {}
        if el.tag == "w":
            words.append(el)
            return el.attrib[XML_ID]
        while stack:
            node, it = stack[-1]
            child = next(it, None)
            if child is None:
                stack.pop()
                first = firsts.get(id(node))
                if first is None:
                    raise LowfatError(f"{book}: empty word group")
                leftmost[id(node)] = first
                if stack:
                    parent = stack[-1][0]
                    if id(parent) not in firsts or first < firsts[id(parent)]:
                        firsts[id(parent)] = first
                continue
            if child.tag == "w":
                take_word(node, child, firsts)
            elif child.tag == "wg":
                stack.append((child, iter(child)))
            elif hebrew and child.tag == "c":
                c_words = list(child)
                if not c_words or any(w.tag != "w" for w in c_words):
                    raise LowfatError(f"{book}: <c> must contain one or more <w> elements")
                for w in c_words:
                    take_word(node, w, firsts)
            else:
                raise LowfatError(f"{book}: unexpected <{child.tag}> inside a word group")
        return leftmost[id(el)]

    first = collect(roots[0])
    sid = ids.sentence_id(first, edition)
    root_wg = ids.wg_id(first, 0, edition) if roots[0].tag == "wg" else None
    res.sentences.append({"id": sid, "book": book, "root_wg": root_wg})

    # Pass 2: preorder walk emitting groups, token tree facts and dominance.
    # WLC stack items also carry a compound <c> role for words that have none.
    wg_ord = 0
    tok_ord = 0
    wg_attrs = WG_ATTRS_HE if hebrew else WG_ATTRS
    # stack items: (element, depth, parent_wg_id, ancestors[list of wg ids], child_ord, c_role)
    stack = [(roots[0], 0, None, [], 1, None)]
    while stack:
        el, depth, parent, ancestors, child_ord, c_role = stack.pop()
        if el.tag == "w":
            x = el.attrib[XML_ID]
            tok_ord += 1
            tree = {"sentence_id": sid, "parent_wg": parent, "depth": depth,
                    "child_ord": child_ord, "tree_ord": tok_ord}
            if hebrew:
                if "after" not in el.attrib:
                    res.anomalies["token.after_absent"] += 1
                if el.attrib.get("after") == "":
                    res.anomalies["token.after_empty"] += 1
                for a, col in W_TREE_ATTRS_HE.items():
                    tree[col] = el.attrib.get(a)
                if c_role and el.attrib.get("role") in (None, ""):
                    tree["role"] = c_role
            else:
                tree["discontinuous"] = el.attrib.get("discontinuous") == "true"
                for a, col in W_TREE_ATTRS.items():
                    if col != "discontinuous":
                        tree[col] = el.attrib.get(a)
            if x in res.token_tree:
                raise LowfatError(f"{book}: token {x} appears twice in the trees")
            res.token_tree[x] = tree
            rec = {f: el.attrib.get(f) for f in rows.tsv_fields_for(edition) if f != "text"}
            rec["text"] = el.text
            res.token_attrs[x] = rows.clean(rec, edition=edition)
            n = len(ancestors)
            for i, anc in enumerate(ancestors):
                res.dominance.append((anc, ids.token_id(x, edition), n - i))
            continue
        wg_ord += 1
        wid = ids.wg_id(leftmost[id(el)], depth, edition)
        row = {"id": wid, "sentence_id": sid, "parent_wg": parent, "depth": depth,
               "child_ord": child_ord, "tree_ord": wg_ord}
        for a, col in wg_attrs.items():
            v = el.attrib.get(a)
            if hebrew and a == "head":
                row[col] = _head(v)
                continue
            if v is not None:
                if row.get(col) not in (None, v):
                    res.anomalies["wg.rule_and_Rule_disagree"] += 1
                row[col] = v
        for col in set(wg_attrs.values()):
            row.setdefault(col, None)
        if not hebrew and (row["role"] or "").startswith("err"):
            # Six SBLGNT groups carry an annotator's error note ("err__subordinated
            # simple cl., parent rule: ...") where the role belongs. Kept verbatim --
            # rewriting upstream data here would be a guess -- and counted, so the
            # manifest shows when upstream fixes them.
            res.anomalies["wg.role_is_upstream_error_note"] += 1
        res.wgs.append(row)
        # (element, role inherited from a parent <c>, or None)
        kids: list[tuple[ET.Element, str | None]] = []
        for child in el:
            if child.tag in ("wg", "w"):
                kids.append((child, None))
            elif hebrew and child.tag == "c":
                res.anomalies["wg.compound_c"] += 1
                role = child.attrib.get("role") or None
                for w in child:
                    kids.append((w, role))
        # Push in reverse so the first child is processed first (preorder).
        for k, (child, role) in reversed(list(enumerate(kids, 1))):
            stack.append((child, depth + 1, wid, ancestors + [wid], k, role))
