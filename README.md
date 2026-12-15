# greek-bible-graph

Two open Bible editions as queryable corpus graphs, plus the bridge between
them. The **SBLGNT** edition is the Greek New Testament (SBLGNT + MACULA Greek:
morphology, glosses, syntax trees, semantic frames, coreference, synonym
distances). The **WLC** edition is the Hebrew/Aramaic Old Testament
(Westminster Leningrad Codex + MACULA Hebrew: morphology, glosses, syntax
trees, frames, coreference, synonym distances, and Septuagint equivalents).
Both build into DuckDB + Parquet. The cross-testament bridge links OT and NT
lemmas by LXX alignment and Clear synonym distance. You query either edition
with SQL, with SQL/PGQ graph patterns, or in plain English through a Claude
Code skill that cites a verse or word id for every claim.

It is a sibling of [auto-zettel-skill](https://github.com/nathanwdavis/auto-zettel-skill).
That repo's citation-grounded notes are designed to cite this graph's ids.
**Why this is a separate substrate** — which of auto-zettel-skill's techniques
carry over and which had to be replaced — is in [`docs/DESIGN.md`](docs/DESIGN.md).

**Status:** NT build. OT build. LXX designed.

## Quickstart

```sh
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/gbg fetch        # pinned upstream, ~134 MB, sha256-verified, cached
.venv/bin/gbg build        # ~30 s: 137,741 words, 7,939 verses, 8,010 sentences
.venv/bin/gbg lint         # integrity gate, ~1 s
```

The NT edition builds to `build/gbg.duckdb` and is queried with `gbg`.

The OT edition (`otg`) uses the same pinned cache and a sibling build directory:

```sh
.venv/bin/otg fetch        # pinned MACULA Hebrew / WLC sources, sha256-verified
.venv/bin/otg build        # Hebrew/Aramaic OT, 39 books -> build-otg/otg.duckdb
.venv/bin/otg lint         # integrity gate
```

The rest of this README writes `gbg` for `.venv/bin/gbg` and `otg` for
`.venv/bin/otg`. If `gbg fetch` fails
with `CERTIFICATE_VERIFY_FAILED` (a python.org Python on macOS has no CA bundle),
run it as `SSL_CERT_FILE=/etc/ssl/cert.pem gbg fetch`.

```text
$ gbg ref "Phlm 2"
PHM 1:2  (sblgnt:PHM.1.2)
καὶ   Ἀπφίᾳ      τῇ     ἀδελφῇ  καὶ   Ἀρχίππῳ       τῷ     συστρατιώτῃ     ἡμῶν   καὶ
καί   Ἀπφία      ὁ      ἀδελφή  καί   Ἄρχιππος      ὁ      συστρατιώτης    ἐγώ    καί
CONJ  N-DSF      T-DSF  N-DSF   CONJ  N-DSM         T-DSM  N-DSM           P-1GP  CONJ
and   to Apphia  our    sister  and   to Archippus  the    fellow soldier  of us  and
...

$ gbg query referent_chain --param "token=PHM 1:12!4"
step  id                   ref         surface   lemma     gloss
0     sblgnt:n57001012004  PHM 1:12!4  αὐτόν     αὐτός     in person
1     sblgnt:n57001010012  PHM 1:10!12 Ὀνήσιμον  Ὀνήσιμος  Onesimus

$ gbg sql "SELECT gcase, count(*) FROM token WHERE lemma = 'θεός' GROUP BY 1 ORDER BY 2 DESC"

$ gbg sql --pgq "FROM GRAPH_TABLE (gbg_graph
    MATCH (v:token)-[f:frame_arg]->(a:token)
    WHERE v.lemma = 'ἀγαπάω' AND f.arg_role = 'A0'
    COLUMNS (v.ref, a.surface AS lover))"
```

### Old Testament (`otg`)

`otg` reads and writes `build-otg/otg.duckdb` by default. Tokens are morphs
with `lang` (`H` Hebrew, `A` Aramaic); lemmas are pointed and matched exactly,
with `otg_key` for point-free lookup.

```text
$ otg ref "Ruth 1:1"
RUT 1:1  (wlc:RUT.1.1)
וַ   יְהִ֗י  בִּ  ימֵי֙     ...
...

$ otg resolve "Ruth 1:1"
Ruth 1:1	RUT 1:1
wlc:RUT.1.1

$ otg query lemma_occurrences --param lemma=חֶסֶד

$ otg sql "SELECT lang, count(*) FROM token GROUP BY 1"
```

### Cross-testament bridge

`otg bridge` (or `gbg bridge`) builds `build-bridge/bridge.duckdb` from a
finished NT graph and OT graph. It holds `lxx_equivalent` (LXX alignment
through MACULA Hebrew's Septuagint equivalents) and `cross_language_proximity`
(Clear synonym distance, not alignment). Query it with either CLI by passing
`--db build-bridge/bridge.duckdb`:

```text
$ gbg sql --db build-bridge/bridge.duckdb \
    "SELECT hebrew_lemma, greek_lemma, n FROM lxx_equivalent ORDER BY n DESC LIMIT 3"
hebrew_lemma  greek_lemma   n
lemma:וְ     lemma:καί      39155
lemma:הַ     lemma:ὁ        17792
lemma:הוּא   lemma:αὐτός   12940

$ gbg query --db build-bridge/bridge.duckdb lxx_equivalents --param lemma=חֶסֶד
hebrew_lemma  greek_lemma        greek_strong  n
lemma:חֶסֶד  lemma:ἔλεος        1656          142
...
```

The bridge tables, cautions and query rules are in
[`docs/SCHEMA-BRIDGE.md`](docs/SCHEMA-BRIDGE.md).

## Commands

| command | what it does |
|---|---|
| `gbg fetch [--offline] [--update --source S]` | download or verify the pinned sources, or re-pin them |
| `gbg build [--check \| --record]` | build; `--check` rebuilds and diffs against the committed manifest (exit 2 on any change) |
| `gbg lint` | 20 integrity rules, `FILE\tRULE\tREASON`, exit 1 on findings |
| `gbg schema [--static \| --write \| --check]` | the schema doc, pitfalls first, with live enum values |
| `gbg ref PASSAGE [--tree \| --tsv \| --json]` | interlinear, syntax trees, or rows with ids |
| `gbg resolve REF [--json]` | reference ↔ ids; exit 0 found, 1 not in this edition, 2 malformed |
| `gbg sql "SELECT…" [--json] [--pgq]` | one read-only SELECT, sandboxed (no files, no writes, timeout, row cap) |
| `gbg query [--list] NAME --param k=v` | 17 saved queries with typed parameters; `--pgq` for SQL/PGQ twins |
| `gbg eval --check-goldens \| --answers F` | the natural-language eval harness |
| `gbg analysis FILE --check \| --render` | check a thematic analysis (ids, cites, labels, funnel), or render it as Markdown |
| `gbg bridge` | build the cross-testament bridge (`build-bridge/bridge.duckdb`) from built NT and OT graphs |

`otg` has the same commands and defaults to the WLC edition and
`build-otg/otg.duckdb` (`otg bridge` builds the same bridge database).

## Asking in plain English

`skills/gbg-query/` is a Claude Code skill. Link it into your skills directory:

```sh
ln -s "$PWD/skills/gbg-query" ~/.claude/skills/gbg-query
```

Then ask questions like "In Philemon 12, who is αὐτόν?", "Which verbs in
Philemon have ἐγώ as their grammatical subject?" or "Which Greek words mean
knowing or hiding?" -- concept questions go through the open glosses
(`lemmas_by_gloss`) and Clear's synonym distances (`similar_lemmas`), since
the semantic domains are not openly licensed. Two human topical indexes, Nave's
Topical Bible and OpenBible.info (`topics_matching`, `topic_verses`,
`verse_topics`), find passages about a subject in any wording.

Thematic questions go further: "find every passage about God's knowledge and
classify each against this taxonomy". The skill runs a recorded funnel:
vocabulary (`lemmas_by_gloss`, `similar_lemmas`), then who does what
(`predicate_participants`, which combines the syntax tree, coreference and
semantic frames, and also catches "no one knows ... except the Father"), then
constructions (`contrary_to_fact`), then context (`hits_in_context`). It writes
the classification to an analysis file that `gbg analysis --check` holds to the
build. Every id must exist, every label must be in your taxonomy, subset rules
like F ⊆ A must hold, and every candidate must be kept or rejected with a
reason. The rows and the reading placed on them stay separate. The skill reads the schema,
prefers saved queries, cites a row id for every claim, and declines what the
build does not contain: Louw–Nida domains, textual variants, and the LXX.
`evals/runs/` records its first end-to-end run: 5/5 answered, with no fabricated ids.

## Development

```sh
.venv/bin/python -m pytest -q          # offline: builds a 798-word fixture
.venv/bin/python -m pytest -m network  # the full NT from pinned upstream
./smoke_test.sh                        # the acceptance checklist; exit 0 or it isn't done
```

Generated files are never edited by hand: `build-manifest.json`,
`build-manifest-otg.json`, `tests/fixtures/`, `docs/SCHEMA.md`,
`docs/SCHEMA-OTG.md`. Regenerate them with the tool that owns them
(`gbg schema --write`, `otg schema --write`). See `.claude/CLAUDE.md`.

## Data and licenses

The code is MIT. The data is licensed by its owners and checked **per field**:
the SBLGNT text is CC BY 4.0, MACULA's Greek annotations are CC BY 4.0, the
Berean glosses are public domain, the Cherith glosses are CC BY 4.0, and Clear's
synonym proximities (part of MACULA) are CC BY 4.0. For the WLC edition, the
Westminster Leningrad Codex text is public domain, MACULA Hebrew's annotations
and Septuagint equivalents are CC BY 4.0, the Cherith Hebrew glosses are CC BY
4.0, and Clear's Hebrew synonyms are CC BY 4.0. The topical indexes are CC BY:
Nave's Topical Bible (1896) as BibleData's CSV, and a dated OpenBible.info
snapshot under `vendor/openbible/`. Two layers are excluded from the build, the
fixtures and every artifact: MACULA Greek's Louw–Nida domains (UBS MARBLE, "used
with permission") and MACULA Hebrew's SDBH fields (`sdbh`, `lexdomain`,
`coredomain`, `contextualdomain`, "used with permission"). See
[`NOTICE.md`](NOTICE.md).
