"""``gbg schema``: the document Claude reads before writing SQL.

Generated from ``graphdef`` -- the same declarations that create the tables --
so it cannot describe a column that does not exist. Two layers:

* **static** (``docs/SCHEMA.md`` for gbg, ``docs/SCHEMA-OTG.md`` for otg, checked
  by ``--check``): tables, columns, relations, ids, macros, and the pitfalls
  section;
* **live** (``gbg schema`` against a built database): adds row counts and the
  actual values of enum-like columns, which is what stops a query from
  filtering on ``gcase = 'Nominative'`` when the data says ``nominative``.

The pitfalls come first on purpose. Each one is a wrong answer that looks
right -- most of all, reading MACULA's coreference ``subjref`` as the
grammatical subject.
"""

from __future__ import annotations

import sys
from pathlib import Path

from . import cli, db as dbmod, graphdef
from .editions import SBLGNT, Edition

PITFALLS = [
    "**`has_subject` is coreference, not grammar -- and mostly for unexpressed subjects.** "
    "It links a verb to the word its subject refers to (MACULA `subjref`), usually in another "
    "verse. It is mainly present when the subject is not written out (90% of such verbs); "
    "only about 6% of verbs with an expressed subject carry one. Its presence is not a test "
    "of whether the subject is expressed -- keep every row a query returns. \"Every verb whose "
    "subject is Paul\" needs both: `has_subject`, plus the tree (`role = 's'`) and "
    "`refers_to` for pronoun subjects like ἐγώ. See the saved queries "
    "`subject_lemma_subjref` and `subject_lemma_tree`.",
    "**Lemmas match exactly, accents and case included.** `WHERE lemma = 'θεός'`. For "
    "accent-free lookup use `lemma_key = gbg_key('θεος')`; a key can match several lemmas "
    "(τίς/τις, εἰς/εἷς) -- report every match, never pick one.",
    "**Roles sit mostly on word groups.** `token.role` is set only when the word is itself a "
    "direct clause constituent; otherwise the role is on the `wg` above it. Check both.",
    "**Implicit participants have no target.** Rows with `implicit = true` in `refers_to`, "
    "`has_subject` and `frame_arg` have `dst IS NULL`; the `edge` view omits them.",
    "**Referent chains can cycle.** Guard every recursive query over `refers_to` with a "
    "visited list (see the saved query `referent_chain`).",
    "**Verses and sentences cross.** A sentence can span verses and a verse can be split "
    "across sentences; never assume one contains the other.",
    "**Cite tokens, verses and lemmas -- never word groups or sentences.** `wg` and "
    "`sentence` ids are build-local and change when upstream re-brackets.",
    "**Not in this build:** Louw-Nida semantic domains (not openly licensed) and the "
    "Septuagint. Say so rather than answering from memory.",
    "**`variant_witness` records printed edition comparisons, never manuscript collations.** "
    "The SBLGNT apparatus compares the SBLGNT with printed editions (SBL, WH, WHmarg, WHapp, "
    "Treg, Tregmarg, NA28, NA27, NIV, RP, TR, Greeven, Holmes). `witness_kind` is always "
    "`edition`; no papyri, uncials, minuscules, versions or fathers are loaded. Never present "
    "an edition siglum as a manuscript witness.",
    "**Meaning comes from two open, imperfect layers -- use both.** `token.english_terms` "
    "are stems of a translator's gloss (saved query `lemmas_by_gloss`: type plain English); "
    "`lemma_proximity` is Clear's Strong's-keyed synonym distance, LOWER = closer, each pair "
    "listed once in one direction (saved query `similar_lemmas`). Neither is a semantic "
    "domain: a passage can be about knowing without any knowing word. Say which layer found "
    "what.",
    "**Topical indexes are human judgements, in two different styles.** `naves_topic` "
    "(Nave's, 1896) is editorial and nested -- search its `path` -- but keyed to the KJV, so "
    "it can cite a verse for wording the SBLGNT lacks. `openbible_topic` comes from readers' "
    "votes: broad and noisy, so weigh `openbible_topic_verse.votes`. Topic ids are not "
    "citable; cite the verses. Saved queries `topics_matching`, `topic_verses`, "
    "`verse_topics`.",
    "**`gcase`, not `case`** (CASE is an SQL keyword).",
    "**Order:** surface order is `token.ord`; constituent order is `tree_ord` within a "
    "sentence. `surface` never includes punctuation -- that is in `after`.",
    "**A few values are upstream error notes.** Six `wg.role` values begin with `err` -- an "
    "annotator's note left where a role belongs. Filter on the documented role codes "
    "(`s`, `v`, `o`, `io`, `adv`, `p`, `vc`, `aux`, `o2`), never on `role IS NOT NULL`.",
    "**Frames are annotated as upstream annotated them.** An A0 list can include coordinated "
    "words and particles (2 John 1: ἐγώ, οὐκ, ἐγώ, ἐγνωκότες). Report what the rows say.",
]

PITFALLS_HE = [
    "**`has_subject` is coreference, not grammar.** It links a verb to the word its subject "
    "refers to (MACULA `subjref`), and the target may lie in another verse. It is not the "
    "syntactic subject. For an expressed subject use the tree (`role = 's'`) and `refers_to` "
    "for pronouns. Its presence is not a test of whether the subject is written out -- keep "
    "every row a query returns.",
    "**A token is a morph.** A word groups one or more morphs. `morph_no` is 1-based inside "
    "the word. `morph` is the morphology code.",
    "**Lemmas keep their points, and a lemma may be NULL.** A bound suffix can have no lemma. "
    "`WHERE lemma = 'דָּבָר'` matches the pointed form. `lemma_key = otg_key(lemma)` drops "
    "the points. A key can match several lemmas -- report every match, never pick one.",
    "**`after` is an empty string when the morph has no suffix.** `surface` is an empty "
    "string on an elided definite article (an `xml:id` that ends in ה).",
    "**Frame edges point at morphs.** Upstream frame targets omit the leading `o`. This "
    "build prefixes `o`, so `dst` is a token id such as `wlc:o080010010011`. Implicit rows "
    "still have `dst IS NULL`, and the `edge` view omits them.",
    "**`lang = 'A'` is Aramaic, not Hebrew.** `lang = 'H'` is Hebrew.",
    "**Not in this build:** SDBH semantic domains (`sdbh`, `lexdomain`, `coredomain`, "
    "`contextualdomain`), excluded by license. Say so rather than answering from memory.",
    "**`type` mixes noun subtype and verb conjugation.** For a verb, read `conjugation`, "
    "not `type`.",
    "**Macros are `otg_key(s)` and `otg_nfc(s)`.** `otg_key` drops points, cantillation, "
    "and Hebrew punctuation for lookup. `otg_nfc` is NFC normalisation.",
    "**`strong` is NULL when the XML omits it** on a morph of a compound proper name. Do "
    "not invent a number for that morph.",
    "**Referent chains can cycle.** Guard every recursive query over `refers_to` with a "
    "visited list.",
    "**Verses and sentences cross.** A sentence can span verses and a verse can be split "
    "across sentences; never assume one contains the other.",
    "**Cite tokens, verses and lemmas -- never word groups or sentences.** `wg` and "
    "`sentence` ids are build-local and change when upstream re-brackets.",
    "**Meaning comes from two open, imperfect layers -- use both.** `token.english_terms` "
    "are stems of a translator's gloss; `lemma_proximity` is Clear's Strong's-keyed synonym "
    "distance, LOWER = closer, each pair listed once in one direction. Neither is a semantic "
    "domain. Say which layer found what.",
    "**Topical indexes are human judgements, in two different styles.** `naves_topic` "
    "(Nave's, 1896) is editorial and nested -- search its `path` -- but keyed to the KJV, so "
    "it can cite a verse for wording the WLC lacks. `openbible_topic` comes from readers' "
    "votes: broad and noisy, so weigh `openbible_topic_verse.votes`. Topic ids are not "
    "citable; cite the verses.",
    "**`otg` base tokens follow the Masoretic Qere, not the Ketiv.** `token` rows follow "
    "the read text, so a word number can skip where a Ketiv was dropped (Ruth 1:8 skips "
    "word 10). `variant_unit` stores the OSHB Ketiv-Qere apparatus: reading 1 is the Qere "
    "base and reading 2 is the Ketiv; a unit can have an empty Qere (Ketiv velo Qere) or "
    "an empty Ketiv (Qere velo Ketiv). `apparatus_page` maps verses to public-domain "
    "Kittel BHK 1909 PDF page numbers; the BHK is not the same edition as the WLC text.",
]


PITFALLS_LXX = [
    "**Tier 1 is text only.** `token.lemma`, `token.lemma_key`, `token.lemma_id` and "
    "`token.morph` are NULL, and the `lemma`, `variant_unit`, `variant_reading` and "
    "`variant_witness` tables are empty. Do not invent morphology or apparatus readings.",
    "**There are no syntax trees.** This build has no `sentence`, `wg`, `dominance`, "
    "`frame_arg`, `refers_to`, `has_subject`, `lemma_proximity` or topical tables. If a "
    "question needs syntax or coreference, say the LXX graph does not carry it.",
    "**Lemmas and Strong's numbers are absent in Tier 1.** Join the LXX to Greek lemmas "
    "only through the shared `lemma:<NFC lemma>` id space once a lemma layer exists; do "
    "not guess a lemma from the surface form.",
    "**`surface` is a clean Greek word; punctuation lives in `after`.** `after` is a "
    "space or the punctuation that followed the word, and `verse.text` reconstructs the "
    "verse with the same convention as the Greek NT graph.",
    "**Tokens are cited by `lxx:<USFM>.<ch>.<v>.w<word>`.** Verses are "
    "`lxx:<USFM>.<ch>.<v>` and books are `lxx:<USFM>`. Native LXX versification is kept; "
    "never rewrite it to MT numbering.",
    "**The LXX text is Brenton's public-domain Greek Septuagint.** It is not Swete, "
    "Rahlfs or Göttingen. `apparatus_page` points at public-domain Swete (1887-1894) and "
    "pre-1931 Brooke-McLean page scans; it is not a critical apparatus text.",
    "**Lemmas match exactly when present.** For accent-free lookup use "
    "`lemma_key = gbg_key('θεος')`; a key can match several lemmas (τίς/τις, εἰς/εἷς) -- "
    "report every match, never pick one.",
    "**Not in this build:** Louw-Nida semantic domains, Rahlfs 1935, and LXX "
    "morphology/syntax. Say so rather than answering from memory.",
    "**Cite tokens, verses and books, not page pointers.** `apparatus_page` rows are "
    "facsimile pointers (work_key, page_num), not chapter-and-verse citations.",
]


def _table_md(t: graphdef.Table) -> list[str]:
    lines = [f"### `{t.name}` ({t.kind})", "", t.doc, "",
             "| column | type | null | links to | source | description |",
             "|---|---|---|---|---|---|"]
    for c in t.columns:
        link = f"`{c.ref}` ({c.label})" if c.ref else ""
        null = "" if c.nullable else "no"
        lines.append(f"| `{c.name}` | {c.type} | {null} | {link} | {c.component} | {c.doc} |")
    return lines + [""]


def _static_doc_he(edition: Edition) -> str:
    name = edition.name
    out = ["# Schema: the WLC corpus graph", "",
           "Generated by `otg schema --write` from `gbg/graphdef.py`. Do not edit by hand.",
           "", "## Read this first", ""]
    out += [f"{i}. {p}" for i, p in enumerate(PITFALLS_HE, 1)]
    out += ["", "## Ids", "",
            "| kind | form | example | cite it? |", "|---|---|---|---|",
            f"| token | `{name}:<xml:id>` | `{name}:o080010010011` | yes |",
            f"| verse | `{name}:<USFM>.<ch>.<v>` | `{name}:RUT.1.1` | yes |",
            f"| book | `{name}:<USFM>` | `{name}:RUT` | yes |",
            "| lemma | `lemma:<NFC lemma>` | `lemma:דָּבָר` | yes (shared across corpora) |",
            f"| sentence | `{name}:s:<leftmost token>` | `{name}:s:o080010010011` | no |",
            f"| word group | `{name}:wg:<leftmost token>.<depth>` | "
            f"`{name}:wg:o080010010011.1` | no |",
            f"| variant unit | `{name}:vu:<USFM>.<ch>.<v>.<ord>` | "
            f"`{name}:vu:RUT.1.8.1` | yes |",
            f"| variant reading | `{name}:vr:<USFM>.<ch>.<v>.<unit_ord>.<reading_ord>` | "
            f"`{name}:vr:RUT.1.8.1.2` | yes |",
            "", '`otg resolve "Ruth 1:1"` turns a reference into ids; `otg ref` shows a passage.',
            "", "## Macros (stored in the database)", "",
            "- `otg_key(s)` -- point-free lookup key (drops vowel points and cantillation).",
            "- `otg_nfc(s)` -- NFC normalisation (the form every stored string is in).",
            "", "## Tables", ""]
    named = graphdef.by_name(edition)
    for t in graphdef.tables(edition):
        out += _table_md(t)
    out += ["## Relations", "",
            "Every relation appears in the `edge(src, dst, label, tier, src_table, dst_table)` "
            "view. Under `otg sql --pgq` the same relations form the property graph "
            f"`{dbmod.PGQ_GRAPH}`, with these labels:", "",
            "| edge-view label | SQL/PGQ label | from | to | defined by |", "|---|---|---|---|---|"]
    for _name, _fill, src, _key, dst, label in dbmod.pgq_edge_tables(edition):
        edge = named.get(label)
        if edge is not None and edge.kind == "edge":
            note = " (explicit targets only)" if any(c.name == "implicit"
                                                     for c in edge.columns) else ""
            out.append(f"| {edge.column('dst').label} | `{label}` | `{src}` "
                       f"| `{dst}` | table `{label}`{note} |")
        else:
            t = named[src]
            col = next(c for c in t.refs if f"{t.name}_{c.label.lower()}" == label)
            out.append(f"| {col.label} | `{label}` | `{src}` | `{dst}` | `{src}.{col.name}` |")
    out.append("| DOMINATES | `dominates` | `wg` | `token` | table `dominance` |")
    out += ["", "Example (`otg sql --pgq`):", "", "```sql",
            f"FROM GRAPH_TABLE ({dbmod.PGQ_GRAPH}",
            "  MATCH (v:token)-[f:frame_arg]->(a:token)",
            "  WHERE v.lemma = 'אָהַב' AND f.arg_role = 'A0'",
            "  COLUMNS (v.id AS verb, v.ref, a.id AS agent, a.surface))", "```", ""]
    return "\n".join(out)



def _static_doc_lxx(edition: Edition) -> str:
    name = edition.name
    out = ["# Schema: the Brenton LXX corpus graph", "",
           "Generated by `lxxg schema --write` from `gbg/graphdef.py`. Do not edit by hand.",
           "", "## Read this first", ""]
    out += [f"{i}. {p}" for i, p in enumerate(PITFALLS_LXX, 1)]
    out += ["", "## Ids", "",
            "| kind | form | example | cite it? |", "|---|---|---|---|",
            f"| token | `{name}:<USFM>.<ch>.<v>.w<word>` | `{name}:RUT.1.1.w1` | yes |",
            f"| verse | `{name}:<USFM>.<ch>.<v>` | `{name}:RUT.1.1` | yes |",
            f"| book | `{name}:<USFM>` | `{name}:RUT` | yes |",
            "| lemma | `lemma:<NFC lemma>` | `lemma:θεός` | yes (shared across corpora) |",
            f"| variant unit | `{name}:vu:<USFM>.<ch>.<v>.<ord>` | "
            f"`{name}:vu:RUT.1.8.1` | yes |",
            f"| variant reading | `{name}:vr:<USFM>.<ch>.<v>.<unit_ord>.<reading_ord>` | "
            f"`{name}:vr:RUT.1.8.1.2` | yes |",
            "", '`lxxg resolve "Ruth 1:1"` turns a reference into ids; `lxxg ref` shows a passage.',
            "", "## Macros (stored in the database)", "",
            "- `gbg_key(s)` -- accent-, breathing-, case- and punctuation-free lookup key.",
            "- `gbg_nfc(s)` -- NFC normalisation (the form every stored string is in).",
            "", "## Tables", ""]
    named = graphdef.by_name(edition)
    for t in graphdef.tables(edition):
        out += _table_md(t)
    out += ["## Relations", "",
            "Every relation appears in the `edge(src, dst, label, tier, src_table, dst_table)` "
            "view. Under `lxxg sql --pgq` the same relations form the property graph "
            f"`{dbmod.PGQ_GRAPH}`, with these labels:", "",
            "| edge-view label | SQL/PGQ label | from | to | defined by |",
            "|---|---|---|---|---|"]
    for _name, _fill, src, _key, dst, label in dbmod.pgq_edge_tables(edition):
        edge = named.get(label)
        if edge is not None and edge.kind == "edge":
            note = " (explicit targets only)" if any(c.name == "implicit"
                                                     for c in edge.columns) else ""
            out.append(f"| {edge.column('dst').label} | `{label}` | `{src}` "
                       f"| `{dst}` | table `{label}`{note} |")
        else:
            t = named[src]
            col = next(c for c in t.refs if f"{t.name}_{c.label.lower()}" == label)
            out.append(f"| {col.label} | `{label}` | `{src}` | `{dst}` | `{src}.{col.name}` |")
    out += ["", "Example (`lxxg sql --pgq`):", "", "```sql",
            f"FROM GRAPH_TABLE ({dbmod.PGQ_GRAPH}",
            "  MATCH (v:verse)-[i:verse_in_book]->(b:book)",
            "  COLUMNS (v.id AS verse_id, b.code AS book_code))", "```", ""]
    return "\n".join(out)


def static_doc(edition: Edition = SBLGNT) -> str:
    if edition.name == "wlc":
        return _static_doc_he(edition)
    if edition.name == "lxx":
        return _static_doc_lxx(edition)
    name = edition.name
    out = ["# Schema: the SBLGNT corpus graph", "",
           "Generated by `gbg schema --write` from `gbg/graphdef.py`. Do not edit by hand.",
           "", "## Read this first", ""]
    out += [f"{i}. {p}" for i, p in enumerate(PITFALLS, 1)]
    out += ["", "## Ids", "",
            "| kind | form | example | cite it? |", "|---|---|---|---|",
            f"| token | `{name}:<xml:id>` | `{name}:n57001001001` | yes |",
            f"| verse | `{name}:<USFM>.<ch>.<v>` | `{name}:PHM.1.20` | yes |",
            f"| book | `{name}:<USFM>` | `{name}:PHM` | yes |",
            "| lemma | `lemma:<NFC lemma>` | `lemma:θεός` | yes (shared across corpora) |",
            f"| sentence | `{name}:s:<leftmost token>` | `{name}:s:n57001001001` | no |",
            f"| word group | `{name}:wg:<leftmost token>.<depth>` | "
            f"`{name}:wg:n57001001001.1` | no |",
            f"| variant unit | `{name}:vu:<USFM>.<ch>.<v>.<ord>` | "
            f"`{name}:vu:PHM.1.2.1` | yes |",
            f"| variant reading | `{name}:vr:<USFM>.<ch>.<v>.<unit_ord>.<reading_ord>` | "
            f"`{name}:vr:PHM.1.2.1.2` | yes |",
            "", "`gbg resolve \"Phlm 10\"` turns a reference into ids; `gbg ref` shows a passage.",
            "", "## Macros (stored in the database)", "",
            "- `gbg_key(s)` -- accent-, breathing-, case- and punctuation-free lookup key.",
            "- `gbg_nfc(s)` -- NFC normalisation (the form every stored string is in).",
            "", "## Tables", ""]
    named = graphdef.by_name(edition)
    for t in graphdef.tables(edition):
        out += _table_md(t)
    out += ["## Relations", "",
            "Every relation appears in the `edge(src, dst, label, tier, src_table, dst_table)` "
            "view. Under `gbg sql --pgq` the same relations form the property graph "
            f"`{dbmod.PGQ_GRAPH}`, with these labels:", "",
            "| edge-view label | SQL/PGQ label | from | to | defined by |", "|---|---|---|---|---|"]
    for _name, _fill, src, _key, dst, label in dbmod.pgq_edge_tables(edition):
        # An edge table's label is its own name; anything else is a foreign key.
        # (Prefix matching misfiles `lemma_proximity` as a column of `lemma`.)
        edge = named.get(label)
        if edge is not None and edge.kind == "edge":
            note = " (explicit targets only)" if any(c.name == "implicit"
                                                     for c in edge.columns) else ""
            out.append(f"| {edge.column('dst').label} | `{label}` | `{src}` "
                       f"| `{dst}` | table `{label}`{note} |")
        else:
            t = named[src]
            col = next(c for c in t.refs if f"{t.name}_{c.label.lower()}" == label)
            out.append(f"| {col.label} | `{label}` | `{src}` | `{dst}` | `{src}.{col.name}` |")
    out.append("| DOMINATES | `dominates` | `wg` | `token` | table `dominance` |")
    out += ["", "Example (`gbg sql --pgq`):", "", "```sql",
            f"FROM GRAPH_TABLE ({dbmod.PGQ_GRAPH}",
            "  MATCH (v:token)-[f:frame_arg]->(a:token)",
            "  WHERE v.lemma = 'ἀγαπάω' AND f.arg_role = 'A0'",
            "  COLUMNS (v.id AS verb, v.ref, a.id AS agent, a.surface))", "```", ""]
    return "\n".join(out)


def _one_line(v, width: int = 60) -> str:
    # Upstream sometimes stores a multi-line annotator note where a value belongs
    # (wg.role, six times); keep the doc readable without hiding that it happens.
    s = " ".join(str(v).split())
    return s if len(s) <= width else s[: width - 1] + "…"


def live_doc(db: Path) -> str:
    con = dbmod.connect(db)
    try:
        build_id, commits = dbmod._meta(con)
        edition = dbmod.edition_of(con) or SBLGNT
        out = ["", "## This build", "",
               f"build `{build_id}`, sources {', '.join(f'{k}@{v[:12]}' for k, v in commits.items())}",
               "", "| table | rows |", "|---|---|"]
        for t in graphdef.tables(edition):
            n = con.execute(f'SELECT count(*) FROM "{t.name}"').fetchone()[0]
            out.append(f"| `{t.name}` | {n} |")
        out += ["", "### Values of enum-like columns", ""]
        for t in graphdef.tables(edition):
            for c in t.columns:
                if not c.enum:
                    continue
                vals = con.execute(f'SELECT "{c.name}", count(*) FROM "{t.name}" GROUP BY 1 '
                                   f"ORDER BY 2 DESC, 1 LIMIT 25").fetchall()
                shown = ", ".join(("NULL" if v is None else f"`{_one_line(v)}`") + f" ({n})"
                                  for v, n in vals)
                out.append(f"- `{t.name}.{c.name}`: {shown}")
        return "\n".join(out) + "\n"
    finally:
        con.close()


def add_arguments(p) -> None:
    cli.add_db(p)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--static", action="store_true", help="structure only (no database)")
    mode.add_argument("--write", action="store_true", help="write docs/SCHEMA.md")
    mode.add_argument("--check", action="store_true",
                      help="exit 2 if docs/SCHEMA.md differs from what graphdef generates")


def run(args) -> int:
    root = cli.root_of(args)
    edition = getattr(args, "_edition", SBLGNT)
    if edition.name == "wlc":
        target = root / "docs" / "SCHEMA-OTG.md"
    elif edition.name == "lxx":
        target = root / "docs" / "SCHEMA-LXX.md"
    else:
        target = root / "docs" / "SCHEMA.md"
    doc = static_doc(edition)
    rel = target.relative_to(root).as_posix()
    if args.write:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(doc, encoding="utf-8")
        print(f"wrote {target}")
        return cli.EXIT_OK
    if args.check:
        if target.is_file() and target.read_text(encoding="utf-8") == doc:
            print(f"schema --check: {rel} matches graphdef")
            return cli.EXIT_OK
        print(f"schema --check: {rel} is stale; regenerate with `{edition.prog} schema --write`",
              file=sys.stderr)
        return cli.EXIT_USAGE
    print(doc, end="")
    db = cli.db_of(args)
    if not args.static and db.is_file():
        print(live_doc(db), end="")
    return cli.EXIT_OK
