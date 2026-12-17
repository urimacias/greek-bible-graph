"""``gbg build``: pinned sources -> DuckDB + Parquet + a manifest.

The pipeline, and the auto-zettel-skill rule each step carries over:

1. **Verify inputs** against the lock (sha256 of every file) -- raw/ is
   immutable and verification is recorded.
2. **License gate**: every column ``graphdef`` declares names a component; the
   component must exist in the lock with an open license. The build refuses
   otherwise -- ``capture.py``'s rule, refuse at write time what the gate
   refuses at check time.
3. **Parse** the lowfat trees (tokens, sentences, word groups, dominance,
   coreference, frames) and the TSV (a second copy of every word).
4. **Source agreement**, inside the build: the two must cover exactly the
   same tokens, each token in exactly one sentence -- fatal otherwise.
   Field-level disagreements are counted as anomalies and pinned; rows are
   built from the tree copy, which wins every disagreement that can be
   adjudicated (``rows.py``).
5. **Stage and load**: rows are written to staging TSVs and bulk-loaded with
   ``read_csv`` (binding Python lists as query parameters was ~100x slower).
   Derived tables (verse, sentence, lemma, spans, ordinals) are computed in
   SQL from the loaded rows, so there is one definition of each.
6. **Export** Parquet in primary-key order, with the attribution in its
   metadata, and **fingerprint** every table into the manifest.
7. **Swap in** the finished build directory only at the end: a failed build
   never leaves a half-written database where a good one was.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

import duckdb

from . import (books as books_mod, cli, english, graphdef, greek, hebrew, licenses, manifest,
               parse_apparatus, parse_hebrew, parse_ketiv_qere, parse_lowfat, parse_lxx,
               parse_topics, parse_tsv, rows)
from .editions import SBLGNT, WLC, Edition
from .sources import Lock, load_lock, verify_files

SOURCE = SBLGNT.source
APPARATUS = parse_apparatus.SOURCE
OSHB = parse_ketiv_qere.SOURCE
BHK_PAGES = parse_ketiv_qere.PAGE_SOURCE
BHK_PAGES_PATH = "bhk_1909_pages.tsv"
NAVES, NAVES_PATH = "naves", "NavesTopicalDictionary.csv"
OPENBIBLE, OPENBIBLE_PATH = "openbible-topics", "topic-scores.zip"


def sources_for(edition: Edition = SBLGNT) -> tuple[str, ...]:
    """Every source a build reads, in the order their attributions are listed."""
    if edition.name == "wlc":
        return (edition.source, OSHB, BHK_PAGES, NAVES, OPENBIBLE)
    if edition.name == "lxx":
        return (edition.source, parse_lxx.PAGE_SOURCE)
    return (edition.source, APPARATUS, NAVES, OPENBIBLE)


#: SBLGNT list, kept for callers that still read the constant.
SOURCES = sources_for(SBLGNT)
TSV_PATH = SBLGNT.tsv_path
LOWFAT_PREFIX = SBLGNT.lowfat_prefix
PROXIMITY_PATH = "sources/Clear/synonyms/Proximity.tsv"
PROXIMITY_HEADER = ["StrongNumberX1", "StrongNumberX2", "Distance"]


def build_entries(edition: Edition = SBLGNT) -> set[str]:
    """The only names a build directory of this edition may contain."""
    return {edition.db, f"{edition.db}.wal", edition.parquet, "manifest.json", "staging"}


#: SBLGNT set. Anything else means --out points somewhere it should not.
BUILD_ENTRIES = build_entries(SBLGNT)


class BuildError(Exception):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems[:3]))


# --- license gate --------------------------------------------------------------

def license_problems(lock: Lock, edition: Edition = SBLGNT) -> list[cli.Violation]:
    out = []
    comps = {}
    for name in sources_for(edition):
        src = lock.source(name)
        if not licenses.is_open(src.license):
            out.append(cli.Violation("sources.lock.json", "license-not-open",
                                     f"{name} is {src.license}"))
        for c in src.components:
            if c.name in comps:
                out.append(cli.Violation("sources.lock.json", "license-unmapped",
                                         f"component {c.name!r} is declared by two sources"))
            comps[c.name] = c
    for t in graphdef.tables(edition):
        for c in t.columns:
            if c.component == graphdef.GBG:
                continue
            comp = comps.get(c.component)
            if comp is None:
                out.append(cli.Violation(f"{t.name}.{c.name}", "license-unmapped",
                                         f"component {c.component!r} is not in the lock"))
            elif not licenses.is_open(comp.license):
                out.append(cli.Violation(f"{t.name}.{c.name}", "license-not-open",
                                         f"component {c.component!r} is {comp.license}"))
    return out


# --- source agreement -----------------------------------------------------------

def agreement(tsv: dict[str, dict], tree: dict[str, dict],
              edition: Edition = SBLGNT) -> tuple[list[str], Counter]:
    """Cross-check the TSV's copy of every word against the tree's.

    Coverage must match exactly (fatal otherwise). Field disagreements are
    counted per field and pinned in the manifest -- see ``rows.py`` for what
    they turn out to be in the pinned SBLGNT.
    """
    fatal: list[str] = []
    counts: Counter = Counter()
    if set(tsv) != set(tree):
        only_tsv = sorted(set(tsv) - set(tree))[:10]
        only_tree = sorted(set(tree) - set(tsv))[:10]
        fatal.append(f"TSV and lowfat cover different tokens: only in TSV {only_tsv}, "
                     f"only in lowfat {only_tree}")
        return fatal, counts
    fields = rows.tsv_fields_for(edition)
    nfc_set = rows.nfc_fields(edition)
    nfc = hebrew.nfc if edition.normalizer == "hebrew" else greek.nfc
    for xml_id, t in tree.items():
        other = tsv[xml_id]
        for f in fields:
            a, b = t[f], other[f]
            if f in nfc_set:
                a, b = (nfc(a) if a else a), (nfc(b) if b else b)
            if a != b:
                counts[f"tsv_lowfat_mismatch.{f}"] += 1
    return fatal, counts


def referent_cycles(edges: list[dict]) -> int:
    """Distinct cycles when each word's FIRST referent is followed.

    Counted, not rejected: upstream coreference legitimately contains mutual
    references. But a recursive query over refers_to must guard against them,
    and the schema doc says so -- this count is the evidence.
    """
    nxt = {e["src"]: e["dst"] for e in edges if e["ord"] == 1 and e["dst"]}
    state: dict[str, int] = {}  # 1 = on current path, 2 = done
    cycles = 0
    for start in nxt:
        path = []
        node = start
        while node in nxt and node not in state:
            state[node] = 1
            path.append(node)
            node = nxt[node]
        if node in state and state[node] == 1:
            cycles += 1
        for n in path:
            state[n] = 2
    return cycles


# --- staging ------------------------------------------------------------------

NULL = "\\N"


def _cell(v) -> str:
    if v is None:
        return NULL
    if v is True:
        return "true"
    if v is False:
        return "false"
    return str(v)


def stage(con, staging: Path, name: str, rows, columns: dict[str, str]) -> None:
    """Write rows to a staging TSV and bulk-load them as a temp table."""
    path = staging / f"{name}.tsv"
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        for r in rows:
            w.writerow([_cell(r[c] if isinstance(r, dict) else r[i])
                        for i, c in enumerate(columns)])
    cols = ", ".join(f"'{c}': '{t}'" for c, t in columns.items())
    con.execute(f"""CREATE TEMP TABLE "{name}" AS SELECT * FROM read_csv('{path}',
        delim='\t', header=false, quote='"', escape='"', nullstr='{NULL}',
        columns={{{cols}}}, auto_detect=false, parallel=false)""")


def insert(con, table: str, exprs: dict[str, str], from_sql: str,
           edition: Edition = SBLGNT) -> None:
    """INSERT INTO table with every column given explicitly, in graphdef order."""
    t = graphdef.by_name(edition)[table]
    names = [c.name for c in t.columns]
    if set(exprs) != set(names):
        raise AssertionError(f"{table}: expressions {sorted(set(exprs) ^ set(names))} "
                             "do not match graphdef")
    cols = ", ".join(f'"{n}"' for n in names)
    sel = ",\n  ".join(f'{exprs[n]} AS "{n}"' for n in names)
    order = ", ".join(f'"{k}"' for k in t.pk)
    con.execute(f'INSERT INTO "{table}" ({cols})\nSELECT * FROM (SELECT\n  {sel}\n{from_sql}) '
                f"ORDER BY {order}")


TEXT_AGG = ("rtrim(string_agg(surface || CASE WHEN after = ' ' THEN ' ' ELSE after || ' ' END, "
            "'' ORDER BY ord))")

#: WLC manifest keys. A pinned zero is a finding, so each one is present even at 0.
_WLC_ANOMALY_KEYS = (
    "lemma.nfc_collision", "lemma.cgj_rows", "token.lemma_absent", "token.elided_article",
    "strong.suffixed", "strong.suffix_only_lemmas", "token.aramaic", "token.after_empty",
    "token.after_absent", "token.key_collision", "wg.compound_c",
    "frame_arg.dangling_dst_dropped", "has_subject.dangling_dst_dropped",
    "refers_to.dangling_dst_dropped", "verse.word_gaps",
    "frame_arg.self_reference", "frame_arg.empty_targets_dropped",
    "frame_arg.malformed", "frame_arg.malformed_target",
    "has_subject.first_target_cycles", "has_subject.implicit",
    "apparatus.units", "apparatus.unaligned_units", "apparatus.bhk_pages_mapped",
)


def text_agg(edition: Edition = SBLGNT) -> str:
    """Verse and sentence text. WLC ``after`` already holds the separator."""
    if edition.name == "wlc":
        return "rtrim(string_agg(surface || coalesce(after, ''), '' ORDER BY ord))"
    return TEXT_AGG


def load(con, staging: Path, rw: rows.Rows, lf: parse_lowfat.LowfatResult,
         proximity: Path, edition: Edition = SBLGNT) -> Counter:
    """Load every table; returns the anomalies only the loaded data can count."""
    V, I, B = "VARCHAR", "INTEGER", "BOOLEAN"
    tree_rows = [{"xml_id": x, **t} for x, t in lf.token_tree.items()]
    if edition.name == "wlc":
        stage(con, staging, "_tok", rw.tokens, {
            "id": V, "xml_id": V, "ref": V, "book": V, "chapter": I, "verse": I, "word": I,
            "morph_no": I, "surface": V, "after": V, "normalized": V, "lemma": V, "strong": V,
            "morph": V, "pos": V, "type": V, "person": V, "number": V, "gender": V, "stem": V,
            "state": V, "class": V, "conjugation": V, "lang": V, "gloss": V, "english": V,
            "greek": V, "greek_strong": V})
        stage(con, staging, "_tree", tree_rows, {
            "xml_id": V, "sentence_id": V, "parent_wg": V, "depth": I, "child_ord": I,
            "tree_ord": I, "role": V})
    else:
        stage(con, staging, "_tok", rw.tokens, {
            "id": V, "xml_id": V, "ref": V, "book": V, "chapter": I, "verse": I, "word": I,
            "surface": V, "after": V, "normalized": V, "lemma": V, "strong": V, "morph": V,
            "pos": V, "type": V, "person": V, "number": V, "gender": V, "gcase": V, "tense": V,
            "voice": V, "mood": V, "degree": V, "role": V, "gloss": V, "english": V})
        stage(con, staging, "_tree", tree_rows, {
            "xml_id": V, "sentence_id": V, "parent_wg": V, "depth": I, "child_ord": I,
            "tree_ord": I, "discontinuous": B, "rule": V, "junction": V})
    stage(con, staging, "_sent", lf.sentences, {"id": V, "book": V, "root_wg": V})
    if edition.name == "wlc":
        stage(con, staging, "_wg", lf.wgs, {
            "id": V, "sentence_id": V, "parent_wg": V, "depth": I, "child_ord": I, "tree_ord": I,
            "class": V, "rule": V, "role": V, "articular": V, "head": B, "clause_type": V})
    else:
        stage(con, staging, "_wg", lf.wgs, {
            "id": V, "sentence_id": V, "parent_wg": V, "depth": I, "child_ord": I, "tree_ord": I,
            "class": V, "rule": V, "role": V, "type": V, "articular": V, "junction": V,
            "predication": V, "clause_type": V, "upstream_node_id": V})
    stage(con, staging, "_dom", lf.dominance, {"wg_id": V, "token_id": V, "dist": I})
    edge_cols = {"src": V, "dst": V, "implicit": B, "ord": I, "tier": V,
                 "confidence": "DOUBLE", "source": V}
    stage(con, staging, "_refers_to", rw.refers_to, edge_cols)
    stage(con, staging, "_has_subject", rw.has_subject, edge_cols)
    stage(con, staging, "_frame_arg", rw.frame_arg, {**edge_cols, "arg_role": V})
    # Gloss terms once per distinct gloss (about 9k in the NT), joined back to
    # tokens -- gbg.english is the one definition, so it runs in Python.
    glosses = sorted({t["english"] for t in rw.tokens if t["english"] is not None})
    eng_rows = []
    for g in glosses:
        # Keep eng_rows["english"] = g so the LEFT JOIN on e.english = t.english matches.
        # WLC glosses are dotted and tagged; other editions already match gloss_terms.
        source = english.hebrew_gloss(g) if edition.name == "wlc" else g
        terms, negated = english.gloss_terms(source)
        eng_rows.append({"english": g, "terms": "|".join(terms), "negated": negated})
    stage(con, staging, "_eng", eng_rows, {"english": V, "terms": V, "negated": B})
    present = sorted({t["book"] for t in rw.tokens}, key=lambda c: books_mod.BY_CODE[c].num)
    stage(con, staging, "_book", [{"code": c, "num": books_mod.BY_CODE[c].num,
                                   "name": books_mod.BY_CODE[c].name, "sbl": books_mod.BY_CODE[c].sbl}
                                  for c in present],
          {"code": V, "num": I, "name": V, "sbl": V})

    same = lambda cols: {c: f't."{c}"' for c in cols}  # noqa: E731
    eng_terms = ("CASE WHEN t.english IS NULL THEN NULL "
                 "WHEN coalesce(e.terms, '') = '' THEN []::VARCHAR[] "
                 "ELSE string_split(e.terms, '|') END")
    eng_neg = "CASE WHEN t.english IS NULL THEN NULL ELSE e.negated END"
    tok_from = """FROM _tok t JOIN _tree tr ON tr.xml_id = t.xml_id
         LEFT JOIN _eng e ON e.english = t.english"""
    if edition.name == "wlc":
        insert(con, "token", {
            **same(["id", "xml_id", "ref", "chapter", "verse", "word", "morph_no", "surface",
                    "normalized", "lemma", "strong", "morph", "pos", "type", "person", "number",
                    "gender", "stem", "state", "class", "conjugation", "lang", "gloss",
                    "english", "greek", "greek_strong"]),
            "book_id": f"'{edition.name}:' || t.book",
            "verse_id": f"'{edition.name}:' || t.book || '.' || t.chapter || '.' || t.verse",
            "sentence_id": "tr.sentence_id", "parent_wg": "tr.parent_wg",
            "lemma_id": "CASE WHEN t.lemma IS NULL THEN NULL ELSE 'lemma:' || t.lemma END",
            "next_id": "lead(t.id) OVER (PARTITION BY t.book ORDER BY t.id)",
            "ord": "row_number() OVER (ORDER BY t.id)",
            "depth": "tr.depth", "child_ord": "tr.child_ord", "tree_ord": "tr.tree_ord",
            "after": "coalesce(t.after, '')",
            "surface_key": "otg_key(t.surface)",
            "lemma_key": "CASE WHEN t.lemma IS NULL THEN NULL ELSE otg_key(t.lemma) END",
            "role": "tr.role",
            "english_terms": eng_terms,
            "english_negated": eng_neg,
        }, tok_from, edition)
        insert(con, "lemma", {
            "id": "lemma_id", "lemma": "lemma", "key": "otg_key(lemma)", "n_tokens": "count(*)",
            "strongs": ("coalesce(list_sort(list_distinct(list(strong) FILTER "
                        "(WHERE strong IS NOT NULL))), []::VARCHAR[])"),
        }, "FROM token WHERE lemma_id IS NOT NULL GROUP BY lemma_id, lemma", edition)
    else:
        insert(con, "token", {
            **same(["id", "xml_id", "ref", "chapter", "verse", "word", "surface", "after",
                    "normalized", "lemma", "strong", "morph", "pos", "type", "person", "number",
                    "gender", "gcase", "tense", "voice", "mood", "degree", "role", "gloss",
                    "english"]),
            "book_id": f"'{edition.name}:' || t.book",
            "verse_id": f"'{edition.name}:' || t.book || '.' || t.chapter || '.' || t.verse",
            "sentence_id": "tr.sentence_id", "parent_wg": "tr.parent_wg",
            "lemma_id": "'lemma:' || t.lemma",
            "next_id": "lead(t.id) OVER (PARTITION BY t.book ORDER BY t.id)",
            "ord": "row_number() OVER (ORDER BY t.id)",
            "depth": "tr.depth", "child_ord": "tr.child_ord", "tree_ord": "tr.tree_ord",
            "surface_key": "gbg_key(t.surface)", "lemma_key": "gbg_key(t.lemma)",
            "rule": "tr.rule", "junction": "tr.junction", "discontinuous": "tr.discontinuous",
            "english_terms": eng_terms,
            "english_negated": eng_neg,
        }, tok_from, edition)
        insert(con, "lemma", {
            "id": "lemma_id", "lemma": "lemma", "key": "gbg_key(lemma)", "n_tokens": "count(*)",
            "strongs": "list_sort(list_distinct(list(strong)))",
        }, "FROM token GROUP BY lemma_id, lemma", edition)

    agg = text_agg(edition)
    insert(con, "verse", {
        "id": "verse_id", "book_id": "book_id", "chapter": "chapter", "verse": "verse",
        "ord": "row_number() OVER (ORDER BY min(ord))",
        "first_token": "arg_min(id, ord)", "last_token": "arg_max(id, ord)",
        "n_tokens": "count(*)", "text": agg,
    }, "FROM token GROUP BY verse_id, book_id, chapter, verse", edition)

    insert(con, "sentence", {
        "id": "s.id", "book_id": f"'{edition.name}:' || s.book",
        "ord": "row_number() OVER (ORDER BY a.first_ord)", "root_wg": "s.root_wg",
        "first_token": "a.first_token", "last_token": "a.last_token",
        "n_tokens": "a.n", "text": "a.text",
    }, f"""FROM _sent s JOIN (SELECT sentence_id, min(ord) AS first_ord,
             arg_min(id, ord) AS first_token, arg_max(id, ord) AS last_token,
             count(*) AS n, {agg} AS text
           FROM token GROUP BY sentence_id) a ON a.sentence_id = s.id""", edition)

    insert(con, "dominance", {"wg_id": "wg_id", "token_id": "token_id", "dist": "dist"},
           "FROM _dom", edition)

    wg_cols = (["id", "sentence_id", "parent_wg", "depth", "child_ord", "tree_ord", "class",
                "rule", "role", "articular", "head", "clause_type"] if edition.name == "wlc"
               else ["id", "sentence_id", "parent_wg", "depth", "child_ord", "tree_ord",
                     "class", "rule", "role", "type", "articular", "junction", "predication",
                     "clause_type", "upstream_node_id"])
    insert(con, "wg", {
        **{c: f'w."{c}"' for c in wg_cols},
        "first_token": "a.first_token", "last_token": "a.last_token", "n_tokens": "a.n",
        "contiguous": "(a.max_ord - a.min_ord + 1 = a.n)",
    }, """FROM _wg w JOIN (SELECT d.wg_id, arg_min(t.id, t.ord) AS first_token,
             arg_max(t.id, t.ord) AS last_token, count(*) AS n,
             min(t.ord) AS min_ord, max(t.ord) AS max_ord
           FROM _dom d JOIN token t ON t.id = d.token_id GROUP BY d.wg_id) a
         ON a.wg_id = w.id""", edition)

    insert(con, "book", {
        "id": f"'{edition.name}:' || b.code", "code": "b.code", "num": "b.num",
        "name": "b.name", "sbl": "b.sbl", "ord": "row_number() OVER (ORDER BY b.num)",
        "n_chapters": "a.n_chapters", "n_verses": "a.n_verses", "n_tokens": "a.n_tokens",
    }, f"""FROM _book b JOIN (SELECT book_id, count(DISTINCT chapter) AS n_chapters,
             count(DISTINCT verse_id) AS n_verses, count(*) AS n_tokens
           FROM token GROUP BY book_id) a ON a.book_id = '{edition.name}:' || b.code""",
        edition)

    if edition.name == "wlc":
        wlc_counts = Counter()
        for name in ("refers_to", "has_subject", "frame_arg"):
            (n,) = con.execute(
                f'SELECT count(*) FROM "_{name}" WHERE dst IS NOT NULL '
                "AND dst NOT IN (SELECT id FROM token)").fetchone()
            wlc_counts[f"{name}.dangling_dst_dropped"] = n
            cols = [c.name for c in graphdef.by_name(edition)[name].columns]
            insert(con, name, {c: c for c in cols},
                   f'FROM "_{name}" WHERE dst IS NULL OR dst IN (SELECT id FROM token)',
                   edition)
        (n,) = con.execute("""SELECT count(*) FROM (SELECT verse_id FROM token GROUP BY verse_id
            HAVING min(word) <> 1 OR max(word) <> count(DISTINCT word))""").fetchone()
        wlc_counts["verse.word_gaps"] = n
    else:
        for name in ("refers_to", "has_subject", "frame_arg"):
            cols = [c.name for c in graphdef.by_name(edition)[name].columns]
            insert(con, name, {c: c for c in cols}, f'FROM "_{name}"', edition)

    out = load_proximity(con, proximity, edition)
    if edition.name == "wlc":
        (n,) = con.execute("""SELECT count(*) FROM (SELECT key FROM lemma GROUP BY key
            HAVING count(*) > 1) k""").fetchone()
        out["token.key_collision"] = n
        # update(), not +=: a Counter sum drops zero counts, and a pinned zero is a finding
        out.update(wlc_counts)
    return out


def _update_variant_syntax(con) -> None:
    """Set syntax_impact_flag on readings whose base span touches syntax/participants."""
    # Does any token in the base span touch a clause role, a word-group clause
    # role, a frame argument, coreference or a subject?
    con.execute("""
        UPDATE variant_reading AS vr
        SET syntax_impact_flag = TRUE
        WHERE EXISTS (
            SELECT 1
            FROM variant_unit vu
            JOIN token s ON s.id = vu.start_token_id
            JOIN token e ON e.id = coalesce(vu.end_token_id, vu.start_token_id)
            JOIN token t ON t.ord BETWEEN s.ord AND e.ord
            WHERE vu.id = vr.unit_id
              AND (
                t.role IN ('s', 'v', 'o', 'io', 'o2')
                OR EXISTS (SELECT 1 FROM dominance d
                           JOIN wg w ON w.id = d.wg_id
                           WHERE d.token_id = t.id
                             AND w.role IN ('s', 'v', 'o', 'io', 'o2'))
                OR EXISTS (SELECT 1 FROM frame_arg f
                           WHERE f.src = t.id OR f.dst = t.id)
                OR EXISTS (SELECT 1 FROM refers_to r
                           WHERE r.src = t.id OR r.dst = t.id)
                OR EXISTS (SELECT 1 FROM has_subject h
                           WHERE h.src = t.id OR h.dst = t.id)
              )
        )
    """)


def _stage_variant_tables(con, staging: Path, parsed, edition: Edition) -> None:
    V, I, B = "VARCHAR", "INTEGER", "BOOLEAN"
    stage(con, staging, "_variant_unit", parsed.units, {
        "id": V, "edition": V, "verse_id": V, "start_token_id": V, "end_token_id": V,
        "anchor_pos": V, "unit_type": V, "base_text": V, "source_dataset": V, "license": V,
    })
    stage(con, staging, "_variant_reading", parsed.readings, {
        "id": V, "unit_id": V, "reading_ord": I, "is_base": B, "reading_text": V,
        "normalized_text": V, "lemma_impact": B, "morph_impact": B,
        "syntax_impact_flag": B,
    })
    stage(con, staging, "_variant_witness", parsed.witnesses, {
        "reading_id": V, "witness_id": V, "witness_kind": V, "siglum": V,
        "date_range": V, "support_type": V,
    })
    for table, temp in (("variant_unit", "_variant_unit"),
                        ("variant_reading", "_variant_reading"),
                        ("variant_witness", "_variant_witness")):
        cols = [c.name for c in graphdef.by_name(edition)[table].columns]
        insert(con, table, {c: c for c in cols}, f'FROM "{temp}"', edition)


def load_apparatus(con, staging: Path, parsed: parse_apparatus.Apparatus | None,
                   edition: Edition = SBLGNT) -> Counter:
    """Load the SBLGNT apparatus tables and compute syntax_impact_flag in SQL."""
    if edition.name != "sblgnt" or parsed is None:
        return Counter()
    _stage_variant_tables(con, staging, parsed, edition)
    _update_variant_syntax(con)
    out = Counter(parsed.anomalies)
    out["apparatus.units"] = len(parsed.units)
    out.setdefault("apparatus.unaligned_units", 0)
    return out


def _load_lxx(con, staging: Path, parsed: parse_lxx.Parsed, pages_path: Path,
              edition: Edition) -> Counter:
    """Load Tier 1 Brenton text, empty lemma/apparatus tables, and page pointers."""
    V, I = "VARCHAR", "INTEGER"
    stage(con, staging, "_tok", parsed.tokens, {
        "id": V, "xml_id": V, "ref": V, "book": V, "chapter": I, "verse": I,
        "word": I, "surface": V, "after": V, "normalized": V, "surface_key": V,
    })
    present = sorted({t["book"] for t in parsed.tokens},
                     key=lambda c: books_mod.BY_CODE[c].num)
    stage(con, staging, "_book", [{
        "code": c, "num": books_mod.BY_CODE[c].num,
        "name": books_mod.BY_CODE[c].name, "sbl": books_mod.BY_CODE[c].sbl,
    } for c in present], {"code": V, "num": I, "name": V, "sbl": V})

    insert(con, "token", {
        "id": "t.id",
        "ref": "t.ref",
        "book_id": f"'{edition.name}:' || t.book",
        "verse_id": f"'{edition.name}:' || t.book || '.' || t.chapter || '.' || t.verse",
        "next_id": "lead(t.id) OVER (PARTITION BY t.book ORDER BY t.chapter, t.verse, t.word)",
        "ord": "row_number() OVER (ORDER BY b.num, t.chapter, t.verse, t.word)",
        "chapter": "t.chapter", "verse": "t.verse", "word": "t.word",
        "surface": "t.surface", "after": "t.after", "normalized": "t.normalized",
        "surface_key": "t.surface_key",
        "lemma": "CAST(NULL AS VARCHAR)",
        "lemma_key": "CAST(NULL AS VARCHAR)",
        "lemma_id": "CAST(NULL AS VARCHAR)",
        "morph": "CAST(NULL AS VARCHAR)",
    }, "FROM _tok t JOIN _book b ON b.code = t.book", edition)
    insert(con, "verse", {
        "id": "verse_id", "book_id": "book_id", "chapter": "chapter", "verse": "verse",
        "ord": "row_number() OVER (ORDER BY min(ord))",
        "first_token": "arg_min(id, ord)", "last_token": "arg_max(id, ord)",
        "n_tokens": "count(*)", "text": text_agg(edition),
    }, "FROM token GROUP BY verse_id, book_id, chapter, verse", edition)
    insert(con, "book", {
        "id": f"'{edition.name}:' || b.code", "code": "b.code", "num": "b.num",
        "name": "b.name", "sbl": "b.sbl", "ord": "row_number() OVER (ORDER BY b.num)",
        "n_chapters": "a.n_chapters", "n_verses": "a.n_verses", "n_tokens": "a.n_tokens",
    }, f"""FROM _book b JOIN (SELECT book_id, count(DISTINCT chapter) AS n_chapters,
             count(DISTINCT verse_id) AS n_verses, count(*) AS n_tokens
           FROM token GROUP BY book_id) a ON a.book_id = '{edition.name}:' || b.code""",
        edition)

    stage(con, staging, "_lxx_page", _read_bhk_pages(pages_path), {
        "work_key": V, "title": V, "canon": V, "c1": I, "v1": I, "c2": I, "v2": I,
        "page_num": I, "source_url": V,
    })
    insert(con, "apparatus_page", {
        "work_key": "p.work_key",
        "verse_id": "v.id",
        "page_num": "p.page_num",
        "title": "p.title",
        "source_url": "p.source_url",
        "license": _sql_str(parse_lxx.PAGE_LICENSE),
    }, """FROM _lxx_page p
          JOIN book b ON b.code = p.canon
          JOIN verse v ON v.book_id = b.id
            AND (v.chapter > p.c1 OR (v.chapter = p.c1 AND v.verse >= p.v1))
            AND (v.chapter < p.c2 OR (v.chapter = p.c2 AND v.verse <= p.v2))""", edition)
    (n_pages,) = con.execute("""SELECT count(*) FROM (
        SELECT DISTINCT work_key, page_num FROM apparatus_page)""").fetchone()
    out = Counter()
    out["lxx.books"] = con.execute("SELECT count(*) FROM book").fetchone()[0]
    out["lxx.verses"] = con.execute("SELECT count(*) FROM verse").fetchone()[0]
    out["lxx.tokens"] = con.execute("SELECT count(*) FROM token").fetchone()[0]
    out["apparatus.lxx_pages_mapped"] = n_pages
    return out


def _build_lxx(lock: Lock, root: Path, out: Path, *, edition: Edition,
               books: set[str] | None, log=print) -> dict:
    """Build the Tier 1 LXX graph from Brenton and the page index."""
    if books is not None:
        codes = {c.strip().upper() for c in books}
        if not codes or "" in codes:
            raise BuildError(["books is empty"])
        errors = _subset_book_errors(codes, edition)
        if errors:
            raise BuildError(errors)
        books = codes
    sources = sources_for(edition)
    src = lock.source(edition.source)
    problems = []
    for name in sources:
        problems += verify_files(lock, name, root)
    if problems:
        raise BuildError(problems)
    lic = license_problems(lock, edition)
    if lic:
        raise BuildError([v.render() for v in lic])

    base = lock.source_dir(edition.source, root)
    pages_path = lock.source_dir(parse_lxx.PAGE_SOURCE, root) / parse_lxx.PAGES_PATH
    log(f"parsing {edition.source} @ {src.commit[:12]}")
    try:
        parsed = parse_lxx.parse(base / parse_lxx.CORPUS_PATH, base / parse_lxx.VREF_PATH,
                                 edition=edition, books=books)
    except parse_lxx.LxxError as exc:
        raise BuildError([str(exc)]) from None

    if out.exists():
        stray = {p.name for p in out.iterdir()} - build_entries(edition)
        if stray:
            raise BuildError([f"{out} contains {sorted(stray)}; refusing to replace a "
                              "directory that is not a gbg build"])
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{out.name}.", dir=out.parent))
    try:
        staging = tmp / "staging"
        staging.mkdir()
        con = duckdb.connect(str(tmp / edition.db))
        con.execute(greek.SQL_KEY_MACRO)
        con.execute(greek.SQL_NFC_MACRO)
        for t in graphdef.tables(edition):
            con.execute(graphdef.ddl(t))
        log("loading")
        anomalies = Counter(parsed.anomalies)
        anomalies.update(_load_lxx(con, staging, parsed, pages_path, edition))
        con.execute(graphdef.edge_view_sql(edition))

        log("fingerprinting")
        excluded = src.excluded_fields()
        man = {
            "generated_by": f"{edition.prog} build",
            "edition": edition.name,
            "sources": {name: {"commit": lock.source(name).commit,
                               "files": {f.path: f.sha256 for f in lock.source(name).files}}
                        for name in sources},
            "excluded_fields": sorted(excluded),
            "ignored_fields": [],
            "tables": {t.name: manifest.table_fingerprint(con, t)
                       for t in graphdef.tables(edition)},
            "anomalies": dict(sorted(anomalies.items())),
        }
        text = manifest.serialize(man)
        comps = {c.name: {"license": c.license, "fields": list(c.fields)}
                 for name in sources for c in lock.source(name).components}
        attribution = "; ".join(lock.source(name).attribution for name in sources)
        con.execute("CREATE TABLE meta (key VARCHAR PRIMARY KEY, value VARCHAR NOT NULL)")
        con.executemany("INSERT INTO meta VALUES (?, ?)", [
            ("build_id", manifest.build_id(text)),
            ("edition", edition.name),
            ("manifest", text),
            ("components", json.dumps(comps, sort_keys=True)),
            ("attribution", attribution),
            ("source_commits", json.dumps({name: lock.source(name).commit
                                           for name in sources})),
        ])

        log("exporting parquet")
        pq = tmp / edition.parquet
        pq.mkdir()
        note = _sql_str(f"{attribution}; see NOTICE.md. "
                        f"Excluded: {', '.join(sorted(excluded))}.")
        for t in graphdef.tables(edition):
            order = ", ".join(f'"{k}"' for k in t.pk)
            con.execute(f"COPY (SELECT * FROM \"{t.name}\" ORDER BY {order}) TO "
                        f"'{pq / (t.name + '.parquet')}' (FORMAT parquet, "
                        f"KV_METADATA {{attribution: {note}}})")
        con.execute("CHECKPOINT")
        con.close()
        shutil.rmtree(staging)
        (tmp / "manifest.json").write_text(text, encoding="utf-8")

        if out.exists():
            shutil.rmtree(out)
        os.replace(tmp, out)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    return man


def _read_bhk_pages(path: Path) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            rows.append({
                "work_key": r["work_key"],
                "title": r["title"],
                "canon": r["canon"],
                "c1": int(r["chapter_start"]),
                "v1": int(r["verse_start"]),
                "c2": int(r["chapter_end"]),
                "v2": int(r["verse_end"]),
                "page_num": int(r["page_num"]),
                "source_url": r.get("source_url") or None,
            })
    return rows


def load_apparatus_he(con, staging: Path, parsed: parse_ketiv_qere.Apparatus | None,
                      pages_path: Path, edition: Edition = WLC) -> Counter:
    """Load OSHB Ketiv-Qere tables and Kittel BHK 1909 page pointers."""
    if edition.name != "wlc" or parsed is None:
        return Counter()
    _stage_variant_tables(con, staging, parsed, edition)
    _update_variant_syntax(con)
    out = Counter(parsed.anomalies)
    out["apparatus.units"] = len(parsed.units)
    out.setdefault("apparatus.unaligned_units", 0)

    V, I = "VARCHAR", "INTEGER"
    stage(con, staging, "_bhk_page", _read_bhk_pages(pages_path), {
        "work_key": V, "title": V, "canon": V, "c1": I, "v1": I, "c2": I, "v2": I,
        "page_num": I, "source_url": V,
    })
    # Compare (chapter, verse) tuples so multi-chapter ranges include every
    # verse between their endpoints, even when an endpoint is not in a subset.
    insert(con, "apparatus_page", {
        "work_key": "p.work_key",
        "verse_id": "v.id",
        "page_num": "p.page_num",
        "title": "p.title",
        "source_url": "p.source_url",
        "license": _sql_str(parse_ketiv_qere.PAGE_LICENSE),
    }, """FROM _bhk_page p
          JOIN book b ON b.code = p.canon
          JOIN verse v ON v.book_id = b.id
            AND (v.chapter > p.c1 OR (v.chapter = p.c1 AND v.verse >= p.v1))
            AND (v.chapter < p.c2 OR (v.chapter = p.c2 AND v.verse <= p.v2))""", edition)
    (n_pages,) = con.execute("""SELECT count(*) FROM (
        SELECT DISTINCT work_key, page_num FROM apparatus_page)""").fetchone()
    out["apparatus.bhk_pages_mapped"] = n_pages
    return out


def load_topics(con, staging: Path, name: str, parsed: parse_topics.Topics,
                edition: Edition = SBLGNT) -> Counter:
    """One topical source -> <name>_topic + <name>_topic_verse, spans resolved in SQL.

    A span is placed only if its book is in this edition and both ends resolve
    to verses; everything else is counted -- an Old Testament reference in a NT
    build, a verse this edition lacks (Rom 16:25-27 is not in the SBLGNT).
    """
    V, I = "VARCHAR", "INTEGER"
    stage(con, staging, f"_{name}_topics", parsed.topics,
          {"id": V, "title": V, "parent": V, "depth": I, "line": I, "path": V})
    stage(con, staging, f"_{name}_spans", parsed.spans,
          {"topic": V, "ord": I, "ref": V, "book": V, "c1": I, "v1": I, "c2": I, "v2": I,
           "votes": I})
    con.execute(f"""CREATE TEMP TABLE "_{name}_placed" AS
        SELECT s.*, b.id AS book_id,
          CASE WHEN s.c1 IS NULL THEN (SELECT min(ord) FROM verse WHERE book_id = b.id)
               WHEN s.v1 IS NULL THEN (SELECT min(ord) FROM verse
                                       WHERE book_id = b.id AND chapter = s.c1)
               ELSE (SELECT ord FROM verse WHERE book_id = b.id AND chapter = s.c1
                     AND verse = s.v1) END AS o1,
          CASE WHEN s.c2 IS NULL THEN (SELECT max(ord) FROM verse WHERE book_id = b.id)
               WHEN s.v2 IS NULL THEN (SELECT max(ord) FROM verse
                                       WHERE book_id = b.id AND chapter = s.c2)
               ELSE (SELECT ord FROM verse WHERE book_id = b.id AND chapter = s.c2
                     AND verse = s.v2) END AS o2
        FROM "_{name}_spans" s LEFT JOIN book b ON b.code = s.book""")
    table = "naves" if name == "naves" else "openbible"
    source = NAVES if name == "naves" else OPENBIBLE
    exprs = {"src": "p.topic", "dst": "v.id", "ord": "p.ord", "ref": "p.ref", "tier": "'data'",
             "confidence": "NULL", "source": f"'{source}'"}
    if table == "openbible":
        exprs["votes"] = "p.votes"
    insert(con, f"{table}_topic_verse", exprs, f"""FROM "_{name}_placed" p
        JOIN verse v ON v.book_id = p.book_id AND v.ord BETWEEN p.o1 AND p.o2""", edition)
    counted = f"""(SELECT src, count(DISTINCT dst) AS n FROM "{table}_topic_verse"
                   GROUP BY src) c ON c.src = t.id"""
    if table == "naves":
        insert(con, "naves_topic", {
            "id": "t.id", "title": "t.title", "parent_id": "t.parent", "depth": "t.depth",
            "path": "t.path", "n_verses": "coalesce(c.n, 0)",
        }, f'FROM "_{name}_topics" t LEFT JOIN {counted}', edition)
    else:
        insert(con, "openbible_topic", {"id": "t.id", "title": "t.title",
                                        "n_verses": "coalesce(c.n, 0)"},
               f'FROM "_{name}_topics" t LEFT JOIN {counted}', edition)
    other, unplaced = con.execute(f"""SELECT count(*) FILTER (WHERE book_id IS NULL),
        count(*) FILTER (WHERE book_id IS NOT NULL
                         AND (o1 IS NULL OR o2 IS NULL OR o1 > o2))
        FROM "_{name}_placed" """).fetchone()
    out = Counter(parsed.anomalies)
    out.update({f"{table}.spans_book_not_in_edition": other,
                f"{table}.spans_verse_not_in_edition": unplaced})
    return out


def load_proximity(con, path: Path, edition: Edition = SBLGNT) -> Counter:
    """Clear's Strong's-keyed proximity -> lemma_proximity, via lemma.strongs.

    Upstream pairs are Strong's numbers across Greek, Hebrew and Aramaic, and
    a number can belong to several lemmas (G1492: οἶδα and ὁράω). Only
    Greek-Greek rows whose numbers some lemma carries can become edges; every
    other row is counted, never silently dropped, and never "repaired" (a
    suffixed G4894a is not guessed to be 4894).

    WLC maps ``token.strong`` with the same expression as
    ``hebrew.canonical_strong`` (``H`` or ``A``, leading zeros removed, suffix
    kept) and loads every intra-OT pair both sides resolve to.
    """
    if edition.name == "wlc":
        return _load_proximity_wlc(con, path, edition)
    with open(path, encoding="utf-8") as fh:
        header = fh.readline().rstrip("\n").split("\t")
    if header != PROXIMITY_HEADER:
        raise BuildError([f"{path}: header {header}, expected {PROXIMITY_HEADER}"])
    con.execute(f"""CREATE TEMP TABLE _prox AS SELECT StrongNumberX1 AS a,
        StrongNumberX2 AS b, Distance AS d FROM read_csv('{path}', delim='\t', header=true,
        quote='', columns={{'StrongNumberX1': 'VARCHAR', 'StrongNumberX2': 'VARCHAR',
        'Distance': 'DOUBLE'}}, auto_detect=false, parallel=false)""")
    con.execute("CREATE TEMP TABLE _lemma_strong AS "
                "SELECT id AS lemma_id, 'G' || unnest(strongs) AS strong FROM lemma")
    insert(con, "lemma_proximity", {
        "src": "s.lemma_id", "dst": "d.lemma_id", "src_strong": "p.a", "dst_strong": "p.b",
        "distance": "p.d", "tier": "'data'", "confidence": "NULL",
        "source": f"'{edition.source}'",
    }, """FROM _prox p JOIN _lemma_strong s ON s.strong = p.a
         JOIN _lemma_strong d ON d.strong = p.b""", edition)
    counts = con.execute("""SELECT
        count(*) FILTER (WHERE a NOT LIKE 'G%' OR b NOT LIKE 'G%'),
        count(*) FILTER (WHERE a LIKE 'G%' AND b LIKE 'G%'
            AND (a NOT IN (SELECT strong FROM _lemma_strong)
                 OR b NOT IN (SELECT strong FROM _lemma_strong))),
        count(*) FILTER (WHERE a IN (SELECT strong FROM _lemma_strong)
            AND b IN (SELECT strong FROM _lemma_strong))
        FROM _prox""").fetchone()
    edges, selfs = con.execute("SELECT count(*), count(*) FILTER (WHERE src = dst) "
                               "FROM lemma_proximity").fetchone()
    return Counter({
        "lemma_proximity.rows_not_greek": counts[0],
        "lemma_proximity.rows_greek_unmapped": counts[1],
        # one upstream row becomes several edges when a number has several lemmas
        "lemma_proximity.edges_beyond_rows": edges - counts[2],
        "lemma_proximity.self_pairs": selfs,
    })


def _load_proximity_wlc(con, path: Path, edition: Edition) -> Counter:
    """Clear proximity for WLC: canonical Strong's on ``token``, then lemma edges."""
    with open(path, encoding="utf-8") as fh:
        header = fh.readline().rstrip("\n").split("\t")
    if header != PROXIMITY_HEADER:
        raise BuildError([f"{path}: header {header}, expected {PROXIMITY_HEADER}"])
    con.execute(f"""CREATE TEMP TABLE _prox AS SELECT StrongNumberX1 AS a,
        StrongNumberX2 AS b, Distance AS d FROM read_csv('{path}', delim='\t', header=true,
        quote='', columns={{'StrongNumberX1': 'VARCHAR', 'StrongNumberX2': 'VARCHAR',
        'Distance': 'DOUBLE'}}, auto_detect=false, parallel=false)""")
    con.execute("""CREATE TEMP TABLE _lemma_strong AS
        SELECT DISTINCT lemma_id,
            (CASE WHEN lang = 'A' THEN 'A' ELSE 'H' END)
            || regexp_replace(strong, '^0*([0-9])', '\\1') AS strong
        FROM token
        WHERE lemma_id IS NOT NULL AND strong IS NOT NULL AND strong <> ''""")
    insert(con, "lemma_proximity", {
        "src": "s.lemma_id", "dst": "d.lemma_id", "src_strong": "p.a", "dst_strong": "p.b",
        "distance": "p.d", "tier": "'data'", "confidence": "NULL",
        "source": _sql_str(edition.source),
    }, """FROM _prox p JOIN _lemma_strong s ON s.strong = p.a
         JOIN _lemma_strong d ON d.strong = p.b""", edition)
    counts = con.execute("""SELECT
        count(*) FILTER (WHERE (a NOT LIKE 'H%' AND a NOT LIKE 'A%')
                             OR (b NOT LIKE 'H%' AND b NOT LIKE 'A%')),
        count(*) FILTER (WHERE (a LIKE 'H%' OR a LIKE 'A%')
                             AND (b LIKE 'H%' OR b LIKE 'A%')
                             AND (a NOT IN (SELECT strong FROM _lemma_strong)
                                  OR b NOT IN (SELECT strong FROM _lemma_strong))),
        count(*) FILTER (WHERE a IN (SELECT strong FROM _lemma_strong)
                             AND b IN (SELECT strong FROM _lemma_strong))
        FROM _prox""").fetchone()
    edges, selfs = con.execute("SELECT count(*), count(*) FILTER (WHERE src = dst) "
                               "FROM lemma_proximity").fetchone()
    suffixed = con.execute("""SELECT count(*) FROM token
        WHERE strong IS NOT NULL AND strong <> ''
          AND regexp_matches(strong, '[A-Za-z]$')
          AND ((CASE WHEN lang = 'A' THEN 'A' ELSE 'H' END)
               || regexp_replace(strong, '^0*([0-9])', '\\1'))
              NOT IN (SELECT a FROM _prox UNION SELECT b FROM _prox)""").fetchone()[0]
    return Counter({
        "lemma_proximity.rows_not_ot": counts[0],
        "lemma_proximity.rows_ot_unmapped": counts[1],
        "lemma_proximity.edges_beyond_rows": edges - counts[2],
        "lemma_proximity.self_pairs": selfs,
        "lemma_proximity.suffixed_unmapped_morphs": suffixed,
    })


# --- the build ------------------------------------------------------------------

def _sql_str(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _lowfat_name_prefix(num: int, edition: Edition) -> str:
    """``{file:02d}-`` on the lowfat filename for this MACULA book number.

    WLC chapters are ``08-Rut-001-lowfat.xml`` (book 8). SBLGNT books are
    ``01-matthew.xml`` … ``27-revelation.xml`` while MACULA numbers them
    40–66, so the file index is ``num - 39``. A name like
    ``macula-hebrew-lowfat.xml`` has no such prefix and is not a chapter.
    """
    file_num = num - 39 if edition.name == "sblgnt" else num
    return f"{file_num:02d}-"


def _lowfat_name_prefixes(codes: set[str], edition: Edition) -> tuple[str, ...]:
    return tuple(_lowfat_name_prefix(books_mod.BY_CODE[c].num, edition) for c in sorted(codes))


def _subset_book_errors(codes: set[str], edition: Edition) -> list[str]:
    if not codes:
        return ["books is empty"]
    errors = []
    for code in sorted(codes):
        book = books_mod.BY_CODE.get(code)
        if book is None:
            errors.append(f"unknown book code {code}")
        elif book.num not in edition.book_nums:
            errors.append(f"{code} is not a book of edition {edition.name}")
    return errors


def build(lock_path: Path, root: Path, out: Path, *, edition: Edition = SBLGNT,
          books: set[str] | None = None, log=print) -> dict:
    """Build into ``out``. Returns the manifest. Raises BuildError on refusal.

    ``books`` is a set of USFM codes. ``None`` builds the whole edition.
    """
    lock = load_lock(lock_path)
    if edition.name == "lxx":
        return _build_lxx(lock, root, out, edition=edition, books=books, log=log)
    sources = sources_for(edition)
    src = lock.source(edition.source)
    ref_prefixes = None
    only_paths = None
    apparatus_only = None
    oshb_only = None
    lowfat_entries = [f for f in src.files if f.path.startswith(edition.lowfat_prefix)]
    if books is not None:
        codes = {c.strip().upper() for c in books}
        if not codes or "" in codes:
            raise BuildError(["books is empty"])
        errors = _subset_book_errors(codes, edition)
        if errors:
            raise BuildError(errors)
        name_prefixes = _lowfat_name_prefixes(codes, edition)
        lowfat_entries = [f for f in lowfat_entries
                          if Path(f.path).name.startswith(name_prefixes)]
        only_paths = {f.path for f in lowfat_entries} | {edition.tsv_path, PROXIMITY_PATH}
        ref_prefixes = tuple(f"{c} " for c in sorted(codes))
        if edition.name == "sblgnt":
            wanted = {parse_apparatus.BOOK_FILE[c] for c in codes
                      if c in parse_apparatus.BOOK_FILE}
            apparatus_only = {f.path for f in lock.source(APPARATUS).files
                              if Path(f.path).name in wanted}
        elif edition.name == "wlc":
            wanted = {f"{books_mod.BY_CODE[c].osis}.xml" for c in codes}
            oshb_only = {f.path for f in lock.source(OSHB).files
                         if f.path.startswith("wlc/") and Path(f.path).name in wanted}
    apparatus_entries = []
    if edition.name == "sblgnt":
        apparatus_entries = [
            f for f in lock.source(APPARATUS).files
            if f.path.startswith("data/sblgntapp/xml/")
            and (apparatus_only is None or f.path in apparatus_only)]
    oshb_entries = []
    if edition.name == "wlc":
        oshb_entries = [
            f for f in lock.source(OSHB).files
            if f.path.startswith("wlc/") and (oshb_only is None or f.path in oshb_only)]
    problems = []
    for name in sources:
        paths = None
        if name == edition.source:
            paths = only_paths
        elif name == APPARATUS and edition.name == "sblgnt":
            paths = apparatus_only
        elif name == OSHB and edition.name == "wlc":
            paths = oshb_only
        problems += verify_files(lock, name, root, only_paths=paths)
    if problems:
        raise BuildError(problems)
    lic = license_problems(lock, edition)
    if lic:
        raise BuildError([v.render() for v in lic])

    base = lock.source_dir(edition.source, root)
    excluded = src.excluded_fields()
    log(f"parsing {edition.source} @ {src.commit[:12]}")
    tsv, ignored = parse_tsv.read(base / edition.tsv_path, excluded, edition=edition,
                                  ref_prefixes=ref_prefixes)
    lowfat_files = [base / f.path for f in lowfat_entries]
    if edition.layout == "chapter":
        lf = parse_hebrew.parse(lowfat_files)
    else:
        lf = parse_lowfat.parse(lowfat_files, edition)
    fatal, mismatches = agreement(tsv, lf.token_attrs, edition=edition)
    if fatal:
        raise BuildError(fatal)
    rw = rows.build(lf.token_attrs, edition)
    apparatus = None
    if edition.name == "sblgnt":
        app_base = lock.source_dir(APPARATUS, root)
        apparatus = parse_apparatus.parse(
            [app_base / f.path for f in apparatus_entries], rw.tokens, edition)
    elif edition.name == "wlc":
        oshb_base = lock.source_dir(OSHB, root)
        apparatus = parse_ketiv_qere.parse(
            [oshb_base / f.path for f in oshb_entries], rw.tokens, edition)
    naves = parse_topics.parse_naves(lock.source_dir(NAVES, root) / NAVES_PATH)
    openbible = parse_topics.parse_openbible(lock.source_dir(OPENBIBLE, root) / OPENBIBLE_PATH)

    anomalies = Counter(rw.anomalies) + Counter(lf.anomalies) + mismatches
    anomalies["refers_to.first_target_cycles"] = referent_cycles(rw.refers_to)
    if edition.name == "wlc":
        anomalies["has_subject.first_target_cycles"] = referent_cycles(rw.has_subject)

    if out.exists():
        stray = {p.name for p in out.iterdir()} - build_entries(edition)
        if stray:
            raise BuildError([f"{out} contains {sorted(stray)}; refusing to replace a "
                              "directory that is not a gbg build"])
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{out.name}.", dir=out.parent))
    try:
        staging = tmp / "staging"
        staging.mkdir()
        con = duckdb.connect(str(tmp / edition.db))
        if edition.normalizer == "hebrew":
            con.execute(hebrew.SQL_KEY_MACRO)
            con.execute(hebrew.SQL_NFC_MACRO)
        else:
            con.execute(greek.SQL_KEY_MACRO)
            con.execute(greek.SQL_NFC_MACRO)
        for t in graphdef.tables(edition):
            con.execute(graphdef.ddl(t))
        log("loading")
        # update(), not +=: a Counter sum drops zero counts, and a pinned zero is a finding
        anomalies.update(load(con, staging, rw, lf, base / PROXIMITY_PATH, edition))
        if edition.name == "sblgnt":
            anomalies.update(load_apparatus(con, staging, apparatus, edition))
        elif edition.name == "wlc":
            pages_path = lock.source_dir(BHK_PAGES, root) / BHK_PAGES_PATH
            anomalies.update(load_apparatus_he(con, staging, apparatus, pages_path, edition))
        anomalies.update(load_topics(con, staging, "naves", naves, edition))
        anomalies.update(load_topics(con, staging, "openbible", openbible, edition))
        if edition.name == "wlc":
            for key in _WLC_ANOMALY_KEYS:
                anomalies.setdefault(key, 0)
        con.execute(graphdef.edge_view_sql(edition))

        log("fingerprinting")
        man = {
            "generated_by": f"{edition.prog} build",
            "edition": edition.name,
            "sources": {name: {"commit": lock.source(name).commit,
                               "files": {f.path: f.sha256 for f in lock.source(name).files}}
                        for name in sources},
            "excluded_fields": sorted(excluded),
            "ignored_fields": ignored,
            "tables": {t.name: manifest.table_fingerprint(con, t)
                       for t in graphdef.tables(edition)},
            "anomalies": dict(sorted(anomalies.items())),
        }
        text = manifest.serialize(man)
        comps = {c.name: {"license": c.license, "fields": list(c.fields)}
                 for name in sources for c in lock.source(name).components}
        attribution = "; ".join(lock.source(name).attribution for name in sources)
        con.execute("CREATE TABLE meta (key VARCHAR PRIMARY KEY, value VARCHAR NOT NULL)")
        con.executemany("INSERT INTO meta VALUES (?, ?)", [
            ("build_id", manifest.build_id(text)),
            ("edition", edition.name),
            ("manifest", text),
            ("components", json.dumps(comps, sort_keys=True)),
            ("attribution", attribution),
            ("source_commits", json.dumps({name: lock.source(name).commit
                                           for name in sources})),
        ])

        log("exporting parquet")
        pq = tmp / edition.parquet
        pq.mkdir()
        note = _sql_str(f"{attribution}; see NOTICE.md. "
                        f"Excluded: {', '.join(sorted(excluded))}.")
        for t in graphdef.tables(edition):
            order = ", ".join(f'"{k}"' for k in t.pk)
            con.execute(f"COPY (SELECT * FROM \"{t.name}\" ORDER BY {order}) TO "
                        f"'{pq / (t.name + '.parquet')}' (FORMAT parquet, "
                        f"KV_METADATA {{attribution: {note}}})")
        con.execute("CHECKPOINT")
        con.close()
        shutil.rmtree(staging)
        (tmp / "manifest.json").write_text(text, encoding="utf-8")

        if out.exists():
            shutil.rmtree(out)
        os.replace(tmp, out)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    return man


# --- CLI ----------------------------------------------------------------------

def add_arguments(p) -> None:
    cli.add_root(p)
    p.add_argument("--lock", type=Path, default=None,
                   help="lock file (default: <root>/sources.lock.json)")
    p.add_argument("--out", type=Path, default=None,
                   help="build directory (default: <root>/build for gbg, <root>/build-otg for otg, "
                        "<root>/build-lxx for lxxg)")
    p.add_argument("--manifest", type=Path, default=None,
                   help="committed manifest (default: the edition manifest beside the lock)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="rebuild in a temp dir and compare with the committed manifest "
                           "(exit 2 on any difference)")
    mode.add_argument("--record", action="store_true",
                      help="build, then write the manifest to the committed location")
    p.add_argument("--books", type=str, default=None,
                   help="comma-separated USFM book codes for a subset build (e.g. RUT); "
                        "cannot combine with --check or --record")


def _books_from_args(text: str, edition: Edition) -> set[str]:
    codes = [part.strip().upper() for part in text.split(",")]
    if not codes or any(not code for code in codes):
        raise cli.UsageError("--books needs one or more USFM book codes")
    errors = _subset_book_errors(set(codes), edition)
    if errors:
        raise cli.UsageError("--books: " + "; ".join(errors))
    return set(codes)


def run(args) -> int:
    edition = getattr(args, "_edition", SBLGNT)
    root = cli.root_of(args)
    lock_path = (args.lock or root / "sources.lock.json").resolve()
    committed = args.manifest or lock_path.parent / edition.manifest
    quiet = (lambda *_: None) if args.check else print
    book_set = None
    if args.books is not None:
        if args.check or args.record:
            raise cli.UsageError("--books cannot be combined with --check or --record")
        book_set = _books_from_args(args.books, edition)
    try:
        if args.check:
            with tempfile.TemporaryDirectory() as td:
                man = build(lock_path, root, Path(td) / "build", edition=edition,
                            books=book_set, log=quiet)
        else:
            out = (args.out or root / edition.out).resolve()
            man = build(lock_path, root, out, edition=edition, books=book_set, log=quiet)
    except BuildError as exc:
        for p in exc.problems:
            print(f"error: {p}", file=sys.stderr)
        return cli.EXIT_VIOLATION
    fresh = manifest.serialize(man)
    if args.record:
        committed.write_text(fresh, encoding="utf-8")
        print(f"recorded {committed}")
    old = committed.read_text(encoding="utf-8") if committed.is_file() else None
    if args.check:
        if old == fresh:
            print(f"build --check: {committed.name} matches")
            return cli.EXIT_OK
        print(manifest.diff(old or "", fresh, committed.name))
        print(f"build --check: the rebuilt data differs from {committed}.\n"
              f"Find out why before regenerating it with `{edition.prog} build --record`; never "
              "hand-edit a generated manifest to make it match.", file=sys.stderr)
        return cli.EXIT_USAGE
    if old is not None and old != fresh:
        print(f"note: build differs from {committed} "
              f"(run `{edition.prog} build --check` for the diff)")
    t = man["tables"]
    parts = [f"{t['token']['rows']} tokens", f"{t['verse']['rows']} verses"]
    if "sentence" in t:
        parts.append(f"{t['sentence']['rows']} sentences")
    if "wg" in t:
        parts.append(f"{t['wg']['rows']} word groups")
    parts.append(f"{t['lemma']['rows']} lemmas")
    print("built: " + ", ".join(parts))
    return cli.EXIT_OK
