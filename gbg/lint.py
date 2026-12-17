"""``gbg lint``: the built graph's integrity gate, ``FILE\\tRULE\\tREASON``.

auto-zettel-skill's ``lint_links.py`` / ``lint_citations.py`` shape, pointed at
a database: FILE is the table, one line per rule that fails, exit 1 on any.

The build already refuses what it can at write time (coverage mismatches,
non-open fields, a tree that does not parse). These rules re-check the
*result*, so a bug in the build code -- not just bad data -- is caught before
anyone queries the graph. Several of them cannot fire on a correct build
from XML nesting (a tree parsed from nested elements has no cycles), and
that is the point: they guard the code. Each rule has a planted-violation
test that fires it, alone, on a copy of the fixture database.

The rules are deliberately disjoint -- one defect, one rule -- so that the
report names the actual problem instead of its cascade.
"""

from __future__ import annotations

import inspect
import json
import sys

import duckdb

from . import (cli, db as dbmod, graphdef, ids, licenses, parse_apparatus, parse_ketiv_qere,
               parse_lxx)
from .editions import SBLGNT, Edition

MAX_SHOWN = 20


def id_patterns(edition: Edition = SBLGNT) -> dict[str, str]:
    """Node table -> id regex (the Python regexes are RE2-compatible).

    ``kinds`` names one ``topic`` pattern; the graph stores that pattern on
    ``naves_topic`` and ``openbible_topic``.
    """
    patterns = {kind: rx.pattern for kind, rx in ids.kinds(edition).items() if kind != "topic"}
    names = {t.name for t in graphdef.tables(edition)}
    if "naves_topic" in names:
        patterns["naves_topic"] = ids.TOPIC_RE.pattern
    if "openbible_topic" in names:
        patterns["openbible_topic"] = ids.TOPIC_RE.pattern
    return patterns


def _v(table: str, rule: str, rows: list, what: str) -> list[cli.Violation]:
    if not rows:
        return []
    shown = ", ".join(str(r[0]) for r in rows[:MAX_SHOWN])
    more = f" (+{len(rows) - MAX_SHOWN} more)" if len(rows) > MAX_SHOWN else ""
    return [cli.Violation(table, rule, f"{len(rows)} {what}: {shown}{more}")]


def _rows(con, sql: str) -> list:
    return con.execute(sql).fetchall()


# --- ids and order ---------------------------------------------------------------

def id_format(con, edition: Edition = SBLGNT):
    out = []
    for table, pattern in id_patterns(edition).items():
        out += _v(table, "id-format", _rows(con, f"""
            SELECT id FROM "{table}" WHERE NOT regexp_matches(id, '{pattern}') ORDER BY id"""),
            "ids do not match the id grammar")
    return out


def id_ref_mismatch(con, edition: Edition = SBLGNT):
    name = edition.name
    if name == "wlc":
        # A morph id is o + book + chapter + verse + word + morph_no. An elided
        # article appends ה, and that token has an empty surface and class art.
        sql = """
        WITH tok AS (
            SELECT t.id, t.xml_id, t.ref, t.verse_id, t.surface, t.class,
                   t.chapter, t.verse, t.word, b.code,
                   'o' || lpad(b.num::VARCHAR, 2, '0')
                       || lpad(t.chapter::VARCHAR, 3, '0')
                       || lpad(t.verse::VARCHAR, 3, '0')
                       || lpad(t.word::VARCHAR, 3, '0')
                       || t.morph_no::VARCHAR AS base
            FROM token t JOIN book b ON b.id = t.book_id)
        SELECT id FROM tok
        WHERE id <> 'wlc:' || xml_id
           OR NOT (xml_id = base
                OR (xml_id = base || 'ה' AND surface = '' AND class = 'art'))
           OR ref <> code || ' ' || chapter || ':' || verse || '!' || word
           OR verse_id <> 'wlc:' || code || '.' || chapter || '.' || verse
        ORDER BY id"""
    elif name == "lxx":
        sql = """
        SELECT t.id FROM token t JOIN book b ON b.id = t.book_id
        WHERE t.id <> 'lxx:' || b.code || '.' || t.chapter || '.' || t.verse
                       || '.w' || t.word
           OR t.ref <> b.code || ' ' || t.chapter || ':' || t.verse || '!' || t.word
           OR t.verse_id <> 'lxx:' || b.code || '.' || t.chapter || '.' || t.verse
        ORDER BY t.id"""
    else:
        sql = f"""
        SELECT t.id FROM token t JOIN book b ON b.id = t.book_id
        WHERE t.id <> '{name}:' || t.xml_id
           OR t.xml_id <> 'n' || lpad(b.num::VARCHAR, 2, '0')
                            || lpad(t.chapter::VARCHAR, 3, '0')
                            || lpad(t.verse::VARCHAR, 3, '0') || lpad(t.word::VARCHAR, 3, '0')
           OR t.ref <> b.code || ' ' || t.chapter || ':' || t.verse || '!' || t.word
           OR t.verse_id <> '{name}:' || b.code || '.' || t.chapter || '.' || t.verse
        ORDER BY t.id"""
    return _v("token", "id-ref-mismatch", _rows(con, sql),
              "tokens whose id, xml_id, ref and verse disagree")


def token_order(con, edition: Edition = SBLGNT):
    if edition.name == "lxx":
        # Brenton token ids are not zero-padded, so order by ord (which is
        # assigned from book number, chapter, verse and word) rather than by id.
        out = _v("token", "token-order", _rows(con, """
            SELECT id FROM (SELECT id, ord,
                                   row_number() OVER (ORDER BY ord) AS expect,
                                   next_id,
                                   lead(id) OVER (PARTITION BY book_id ORDER BY ord) AS nxt
                            FROM token)
            WHERE ord <> expect OR next_id IS DISTINCT FROM nxt ORDER BY id"""),
            "tokens out of surface order or with a broken next_id chain")
    else:
        out = _v("token", "token-order", _rows(con, """
            SELECT id FROM (SELECT id, ord, row_number() OVER (ORDER BY id) AS expect,
                                   next_id, lead(id) OVER (PARTITION BY book_id ORDER BY ord) AS nxt
                            FROM token)
            WHERE ord <> expect OR next_id IS DISTINCT FROM nxt ORDER BY id"""),
            "tokens out of surface order or with a broken next_id chain")
    if edition.name == "wlc":
        # Word numbers repeat across morphs and may skip; they must stay positive
        # and non-decreasing in surface order.
        out += _v("verse", "token-order", _rows(con, """
            SELECT DISTINCT verse_id FROM (
                SELECT verse_id, word,
                       lag(word) OVER (PARTITION BY verse_id ORDER BY ord) AS prev_word
                FROM token)
            WHERE word < 1 OR (prev_word IS NOT NULL AND word < prev_word)
            ORDER BY verse_id"""),
            "verses whose word numbers are non-positive or decrease")
    else:
        out += _v("verse", "token-order", _rows(con, """
            SELECT verse_id FROM token GROUP BY verse_id
            HAVING min(word) <> 1 OR max(word) <> count(*) OR count(DISTINCT word) <> count(*)
            ORDER BY verse_id"""), "verses whose word numbers are not 1..n")
    return out


def morph_order(con, edition: Edition = SBLGNT):
    """WLC morph numbers are 1..n inside a word, and never decrease in surface order."""
    if edition.name != "wlc":
        return []
    # An elided article shares the word but sits outside the 1..n morph sequence.
    # A verse whose word numbers are already illegal belongs to token-order: moving
    # a morph onto word 0 leaves a hole behind, and that hole is the same defect.
    out = _v("token", "morph-ord", _rows(con, """
        WITH bad_verse AS (
            SELECT DISTINCT verse_id FROM (
                SELECT verse_id, word,
                       lag(word) OVER (PARTITION BY verse_id ORDER BY ord) AS prev_word
                FROM token)
            WHERE word < 1 OR (prev_word IS NOT NULL AND word < prev_word))
        SELECT t.verse_id || '!' || t.word FROM token t
        WHERE NOT (t.xml_id LIKE '%ה' AND t.surface = '' AND t.class = 'art')
          AND t.verse_id NOT IN (SELECT verse_id FROM bad_verse)
        GROUP BY t.verse_id, t.word
        HAVING min(t.morph_no) <> 1 OR max(t.morph_no) <> count(*)
            OR count(DISTINCT t.morph_no) <> count(*)
        ORDER BY t.verse_id, t.word"""),
        "words whose morph numbers are not 1..n")
    # Every token, elided articles included: morph_no stays positive and non-decreasing.
    out += _v("token", "morph-ord", _rows(con, """
        SELECT DISTINCT verse_id || '!' || word FROM (
            SELECT verse_id, word, morph_no,
                   lag(morph_no) OVER (PARTITION BY verse_id, word ORDER BY ord) AS prev
            FROM token)
        WHERE morph_no < 1 OR (prev IS NOT NULL AND morph_no < prev)
        ORDER BY 1"""),
        "words whose morph numbers are non-positive or decrease")
    return out


def lang_value(con, edition: Edition = SBLGNT):
    if edition.name != "wlc":
        return []
    return _v("token", "lang-value", _rows(con, """
        SELECT id FROM token WHERE lang NOT IN ('H', 'A') OR lang IS NULL ORDER BY id"""),
        "tokens with a language code outside H and A")


# --- spans -------------------------------------------------------------------------

_SPAN = """
    SELECT x.id FROM "{table}" x LEFT JOIN (
        SELECT {key} AS k, arg_min(t.id, t.ord) AS f, arg_max(t.id, t.ord) AS l, count(*) AS n
        {src} GROUP BY 1) a ON a.k = x.id
    WHERE a.k IS NULL OR x.first_token <> a.f OR x.last_token <> a.l OR x.n_tokens <> a.n
    {extra} ORDER BY x.id"""


def spans(con, edition: Edition = SBLGNT):
    names = {t.name for t in graphdef.tables(edition)}
    out = _v("verse", "verse-span", _rows(con, _SPAN.format(
        table="verse", key="t.verse_id", src="FROM token t", extra="")),
        "verses whose first/last/count disagree with their tokens")
    if "sentence" in names:
        out += _v("sentence", "sentence-span", _rows(con, _SPAN.format(
            table="sentence", key="t.sentence_id", src="FROM token t", extra="")),
            "sentences whose first/last/count disagree with their tokens")
    if "wg" in names:
        # Word groups absent from dominance are wg-empty's business, not this rule's.
        out += _v("wg", "wg-span", _rows(con, """
            SELECT w.id FROM wg w JOIN (
                SELECT d.wg_id, arg_min(t.id, t.ord) AS f, arg_max(t.id, t.ord) AS l,
                       count(*) AS n, max(t.ord) - min(t.ord) + 1 AS width
                FROM dominance d JOIN token t ON t.id = d.token_id GROUP BY 1) a ON a.wg_id = w.id
            WHERE w.first_token <> a.f OR w.last_token <> a.l OR w.n_tokens <> a.n
               OR w.contiguous <> (a.width = a.n) ORDER BY w.id"""),
            "word groups whose span disagrees with the tokens they dominate")
    return out


# --- edges -------------------------------------------------------------------------

def dangling_edges(con, edition: Edition = SBLGNT):
    """One check per declared reference -- generated from graphdef, never listed."""
    out = []
    for t in graphdef.tables(edition):
        for c in t.refs:
            out += _v(t.name, "dangling-edge", _rows(con, f"""
                SELECT DISTINCT x."{c.name}" FROM "{t.name}" x
                LEFT JOIN "{c.ref}" r ON r.id = x."{c.name}"
                WHERE x."{c.name}" IS NOT NULL AND r.id IS NULL ORDER BY 1"""),
                f"{c.name} values that resolve to no {c.ref}")
    return out


def implicit_target(con, edition: Edition = SBLGNT):
    out = []
    for t in graphdef.tables(edition):
        # Only relations that can name an unexpressed participant carry `implicit`.
        if t.kind == "edge" and any(c.name == "implicit" for c in t.columns):
            out += _v(t.name, "implicit-target", _rows(con, f"""
                SELECT src FROM "{t.name}" WHERE implicit <> (dst IS NULL) ORDER BY src"""),
                "edges where implicit and a NULL target disagree")
    return out


def tiers(con, edition: Edition = SBLGNT):
    out = []
    allowed = ", ".join(f"'{x}'" for x in graphdef.TIERS)
    for t in graphdef.tables(edition):
        if t.kind != "edge":
            continue
        out += _v(t.name, "tier-unknown", _rows(con, f"""
            SELECT src FROM "{t.name}" WHERE tier NOT IN ({allowed}) ORDER BY src"""),
            f"edges with a tier outside {graphdef.TIERS}")
        out += _v(t.name, "computed-in-canonical", _rows(con, f"""
            SELECT src FROM "{t.name}" WHERE tier = 'computed' ORDER BY src"""),
            "computed edges in a canonical table (they belong in a proposed_* table)")
    return out


# --- the syntax forest ---------------------------------------------------------------

def forest(con, edition: Edition = SBLGNT):
    if "sentence" not in {t.name for t in graphdef.tables(edition)}:
        return []
    out = _v("sentence", "forest-root", _rows(con, """
        WITH roots AS (
            SELECT sentence_id, id, 'wg' AS kind FROM wg WHERE parent_wg IS NULL
            UNION ALL
            SELECT sentence_id, id, 'token' FROM token WHERE parent_wg IS NULL)
        SELECT s.id FROM sentence s LEFT JOIN (
            SELECT sentence_id, count(*) AS n, any_value(id) AS root, any_value(kind) AS kind
            FROM roots GROUP BY 1) r ON r.sentence_id = s.id
        WHERE r.n IS DISTINCT FROM 1
           OR (r.kind = 'wg' AND s.root_wg IS DISTINCT FROM r.root)
           OR (r.kind = 'token' AND s.root_wg IS NOT NULL)
        ORDER BY s.id"""), "sentences without exactly one root node")
    for table in ("wg", "token"):
        out += _v(table, "forest-depth", _rows(con, f"""
            SELECT c.id FROM "{table}" c LEFT JOIN wg p ON p.id = c.parent_wg
            WHERE (c.parent_wg IS NULL AND c.depth <> 0)
               OR (p.id IS NOT NULL AND c.depth <> p.depth + 1) ORDER BY c.id"""),
            "nodes whose depth is not their parent's depth + 1")
        out += _v(table, "forest-sentence", _rows(con, f"""
            SELECT c.id FROM "{table}" c JOIN wg p ON p.id = c.parent_wg
            WHERE c.sentence_id <> p.sentence_id ORDER BY c.id"""),
            "nodes in a different sentence from their parent")
    out += _v("wg", "wg-empty", _rows(con, """
        SELECT w.id FROM wg w WHERE NOT EXISTS (SELECT 1 FROM dominance d WHERE d.wg_id = w.id)
        ORDER BY w.id"""), "word groups that dominate no token")
    # The closure has one row per (ancestor, token): sum of token depths. And its
    # distance-1 rows must be exactly the parent links.
    [(n_dom, expect)] = _rows(con, "SELECT (SELECT count(*) FROM dominance), "
                                   "(SELECT coalesce(sum(depth), 0) FROM token)")
    if n_dom != expect:
        out.append(cli.Violation("dominance", "dominance-closure",
                                 f"{n_dom} rows, expected {expect} (sum of token depths)"))
    out += _v("dominance", "dominance-closure", _rows(con, """
        SELECT coalesce(d.token_id, t.id) FROM
          (SELECT token_id, wg_id FROM dominance WHERE dist = 1) d
          FULL JOIN (SELECT id, parent_wg FROM token WHERE parent_wg IS NOT NULL) t
            ON t.id = d.token_id AND t.parent_wg = d.wg_id
        WHERE d.token_id IS NULL OR t.id IS NULL ORDER BY 1"""),
        "tokens whose distance-1 dominance row is not their parent link")
    return out


# --- normalisation -----------------------------------------------------------------

def normalisation(con, edition: Edition = SBLGNT):
    out = []
    if edition.name == "lxx":
        out += _v("token", "not-nfc", _rows(con, """
            SELECT id FROM token
            WHERE surface <> nfc_normalize(surface)
               OR normalized <> nfc_normalize(normalized)
               OR (lemma IS NOT NULL AND lemma <> nfc_normalize(lemma))
            ORDER BY id"""), "rows with a non-NFC identity string")
        out += _v("lemma", "not-nfc", _rows(con, """
            SELECT id FROM lemma WHERE lemma <> nfc_normalize(lemma) ORDER BY id"""),
            "rows with a non-NFC identity string")
        out += _v("token", "surface-key", _rows(con, """
            SELECT id FROM token WHERE surface_key <> gbg_key(surface) ORDER BY id"""),
            "tokens whose surface_key is not gbg_key(surface)")
        out += _v("token", "lemma-key", _rows(con, """
            SELECT id FROM token
            WHERE (lemma IS NULL) <> (lemma_key IS NULL)
               OR (lemma IS NULL) <> (lemma_id IS NULL)
               OR (lemma IS NOT NULL AND lemma_key <> gbg_key(lemma))
            ORDER BY id"""), "tokens whose stored key is not gbg_key() of the value")
        out += _v("lemma", "lemma-key", _rows(con, """
            SELECT id FROM lemma
            WHERE key <> gbg_key(lemma) OR id <> 'lemma:' || lemma ORDER BY id"""),
            "lemmas whose id or key does not derive from the lemma")
        return out
    if edition.name == "wlc":
        # lemma is nullable; normalized is not, so it is always compared.
        out += _v("token", "not-nfc", _rows(con, """
            SELECT id FROM token
            WHERE surface <> otg_nfc(surface)
               OR normalized <> otg_nfc(normalized)
               OR (lemma IS NOT NULL AND lemma <> otg_nfc(lemma))
            ORDER BY id"""), "rows with a non-NFC identity string")
        out += _v("lemma", "not-nfc", _rows(con, """
            SELECT id FROM lemma WHERE lemma <> otg_nfc(lemma) ORDER BY id"""),
            "rows with a non-NFC identity string")
        out += _v("token", "surface-key", _rows(con, """
            SELECT id FROM token WHERE surface_key <> otg_key(surface) ORDER BY id"""),
            "tokens whose surface_key is not otg_key(surface)")
        out += _v("token", "lemma-key", _rows(con, """
            SELECT id FROM token
            WHERE (lemma IS NULL) <> (lemma_key IS NULL)
               OR (lemma IS NULL) <> (lemma_id IS NULL)
               OR (lemma IS NOT NULL AND lemma_key <> otg_key(lemma))
            ORDER BY id"""), "tokens whose stored key is not otg_key() of the value")
        out += _v("lemma", "lemma-key", _rows(con, """
            SELECT id FROM lemma
            WHERE key <> otg_key(lemma) OR id <> 'lemma:' || lemma ORDER BY id"""),
            "lemmas whose id or key does not derive from the lemma")
        return out
    for table, cols in (("token", ("surface", "lemma", "normalized")), ("lemma", ("lemma",))):
        cond = " OR ".join(f'"{c}" <> nfc_normalize("{c}")' for c in cols)
        out += _v(table, "not-nfc", _rows(con, f'SELECT id FROM "{table}" WHERE {cond} ORDER BY id'),
                  "rows with a non-NFC identity string")
    out += _v("token", "lemma-key", _rows(con, """
        SELECT id FROM token WHERE lemma_key <> gbg_key(lemma) OR surface_key <> gbg_key(surface)
        ORDER BY id"""), "tokens whose stored key is not gbg_key() of the value")
    out += _v("lemma", "lemma-key", _rows(con, """
        SELECT id FROM lemma WHERE key <> gbg_key(lemma) OR id <> 'lemma:' || lemma ORDER BY id"""),
        "lemmas whose id or key does not derive from the lemma")
    return out


# --- licensing ---------------------------------------------------------------------

def license_rules(con, edition: Edition = SBLGNT):
    out = []
    comps = json.loads(con.execute("SELECT value FROM meta WHERE key = 'components'").fetchone()[0])
    excluded = {f for c in comps.values() if not licenses.is_open(c["license"]) for f in c["fields"]}
    actual = {}
    for table, column in _rows(con, "SELECT table_name, column_name FROM information_schema.columns "
                                    "WHERE table_schema = 'main' AND table_name <> 'meta' "
                                    "AND table_name <> 'edge'"):
        actual.setdefault(table, set()).add(column)
    for table, cols in sorted(actual.items()):
        declared = graphdef.by_name(edition).get(table)
        for col in sorted(cols):
            if col in excluded:
                out.append(cli.Violation(f"{table}.{col}", "license-not-open",
                                         "column carries a field excluded by license"))
                continue
            if declared is None or col not in {c.name for c in declared.columns}:
                out.append(cli.Violation(f"{table}.{col}", "license-unmapped",
                                         "column is not declared in graphdef, so no license "
                                         "component vouches for it"))
                continue
            comp = declared.column(col).component
            if comp == graphdef.GBG:
                continue
            if comp not in comps:
                out.append(cli.Violation(f"{table}.{col}", "license-unmapped",
                                         f"component {comp!r} is not in the build's lock"))
            elif not licenses.is_open(comps[comp]["license"]):
                out.append(cli.Violation(f"{table}.{col}", "license-not-open",
                                         f"component {comp!r} is {comps[comp]['license']}"))
    for t in graphdef.tables(edition):
        missing = {c.name for c in t.columns} - actual.get(t.name, set())
        if missing:
            out.append(cli.Violation(t.name, "schema-mismatch",
                                     f"declared columns missing: {', '.join(sorted(missing))}"))
    return out


# --- critical apparatus -----------------------------------------------------------

def variant_base_reading(con, edition: Edition = SBLGNT):
    """Every variation unit has exactly one base reading, and it is reading 1."""
    if edition.name not in ("sblgnt", "wlc", "lxx"):
        return []
    return _v("variant_unit", "variant-base-reading", _rows(con, """
        SELECT u.id FROM variant_unit u
        LEFT JOIN (
            SELECT unit_id,
                   count(*) FILTER (WHERE is_base) AS n_base,
                   count(*) FILTER (WHERE is_base AND reading_ord = 1) AS n_base_first
            FROM variant_reading GROUP BY unit_id) r ON r.unit_id = u.id
        WHERE coalesce(r.n_base, 0) <> 1 OR coalesce(r.n_base_first, 0) <> 1
        ORDER BY u.id"""), "variation units without exactly one base reading at reading 1")


def variant_witness_present(con, edition: Edition = SBLGNT):
    """Every reading has at least one supporting witness."""
    if edition.name not in ("sblgnt", "wlc", "lxx"):
        return []
    return _v("variant_reading", "variant-witness-present", _rows(con, """
        SELECT r.id FROM variant_reading r
        LEFT JOIN variant_witness w ON w.reading_id = r.id
        WHERE w.reading_id IS NULL ORDER BY r.id"""),
        "variant readings with no witness")


def variant_span_order(con, edition: Edition = SBLGNT):
    """A unit's start/end token span is ordered and matches anchor_pos."""
    if edition.name not in ("sblgnt", "wlc", "lxx"):
        return []
    return _v("variant_unit", "variant-span-order", _rows(con, """
        SELECT DISTINCT u.id FROM variant_unit u
        JOIN token s ON s.id = u.start_token_id
        LEFT JOIN token e ON e.id = u.end_token_id
        WHERE s.verse_id <> u.verse_id
           OR (e.id IS NOT NULL AND (e.ord < s.ord OR e.book_id <> s.book_id))
           OR (u.anchor_pos = 'at' AND u.end_token_id IS NULL)
           OR (u.anchor_pos <> 'at' AND u.end_token_id IS NOT NULL)
        ORDER BY u.id"""), "variation units with a reversed, misplaced or anchor-inconsistent span")


def variant_witness_kind(con, edition: Edition = SBLGNT):
    """Witnesses carry the edition's own witness kind, known sigla and support types."""
    if edition.name == "sblgnt":
        kind = parse_apparatus.WITNESS_KIND
        sigla = parse_apparatus.SIGLA
        supports = parse_apparatus.SUPPORT_TYPES
    elif edition.name == "wlc":
        kind = parse_ketiv_qere.WITNESS_KIND
        sigla = parse_ketiv_qere.SIGLA
        supports = parse_ketiv_qere.SUPPORT_TYPES
    elif edition.name == "lxx":
        kind = parse_lxx.WITNESS_KIND
        sigla = parse_lxx.SIGLA
        supports = parse_lxx.SUPPORT_TYPES
    else:
        return []
    conds = [f"witness_kind <> '{kind}'"]
    if sigla:
        sigla_sql = ", ".join(f"'{s}'" for s in sigla)
        conds.append(f"siglum NOT IN ({sigla_sql})")
    if supports:
        supports_sql = ", ".join(f"'{s}'" for s in supports)
        conds.append(f"support_type NOT IN ({supports_sql})")
    return _v("variant_witness", "variant-witness-kind", _rows(con, f"""
        SELECT reading_id || ':' || witness_id FROM variant_witness
        WHERE {' OR '.join(conds)}
        ORDER BY 1"""), "witnesses with an unknown kind, siglum or support type")


def apparatus_page_valid(con, edition: Edition = SBLGNT):
    """Page pointers have a valid page, work key and public-domain license."""
    if edition.name not in ("wlc", "lxx"):
        return []
    return _v("apparatus_page", "apparatus-page-valid", _rows(con, """
        SELECT work_key || ':' || verse_id || ':' || page_num FROM apparatus_page
        WHERE page_num IS NULL OR page_num < 1
           OR work_key IS NULL OR work_key = ''
           OR license IS DISTINCT FROM 'LicenseRef-PublicDomain'
        ORDER BY 1"""), "page pointers with an invalid page, work key or license")


RULES = (id_format, id_ref_mismatch, token_order, morph_order, lang_value, spans,
         dangling_edges, implicit_target, tiers, forest, normalisation, license_rules,
         variant_base_reading, variant_witness_present, variant_span_order,
         variant_witness_kind, apparatus_page_valid)


def lint(db_path) -> list[cli.Violation]:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        edition = dbmod.edition_of(con) or SBLGNT
        out: list[cli.Violation] = []
        for rule in RULES:
            if "edition" in inspect.signature(rule).parameters:
                out += rule(con, edition)
            else:
                out += rule(con)
        return out
    finally:
        con.close()


def add_arguments(p) -> None:
    cli.add_db(p)


def run(args) -> int:
    edition = getattr(args, "_edition", SBLGNT)
    db = cli.db_of(args)
    if not db.is_file():
        print(f"error: no database at {db} (run `{edition.prog} build`)", file=sys.stderr)
        return cli.EXIT_USAGE
    return cli.report(lint(db), f"{edition.prog} lint")
