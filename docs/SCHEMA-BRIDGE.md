# Schema: the cross-testament bridge

`gbg bridge` builds `build-bridge/bridge.duckdb` from a finished NT graph
(`build/gbg.duckdb`) and a finished OT graph (`build-otg/otg.duckdb`). It reads
both attached databases `READ_ONLY` and writes only the three tables below plus
`meta`.

The bridge has no `token`, `verse` or `lemma` table. Every lemma value is a
citable id of the form `lemma:<NFC lemma>`, shared across editions in NFC.

## Read this first

1. **Two different claims live here.** `lxx_equivalent` is LXX equivalent
   alignment: MACULA Hebrew marks an OT token's Septuagint Greek equivalent in
   `token.greek_strong`, and the bridge links that number to Greek NT lemmas.
   `cross_language_proximity` is Clear synonym distance: `Proximity.tsv` gives a
   distance between two Strong's numbers. A proximity row does NOT say the
   Hebrew and Greek words are translations or LXX equivalents. Never label
   proximity rows as alignment, and say which table found a link.
2. **Alignment joins Greek to Greek Strong's text, never Hebrew to Greek
   Strong's directly.** `ot.main.token.greek_strong` (bare numeric text such as
   `'1722'`) is matched with `list_contains(nt.main.lemma.strongs,
   greek_strong)`. Hebrew Strong's numbers (`H...`/`A...`) are not compared
   with Greek Strong's numbers here.
3. **`n` counts OT tokens, not lemmas or verses.** It is the number of OT
   tokens with that `hebrew_lemma` and `greek_strong` in this build.
4. **Some LXX Greek Strong's numbers have no NT lemma.** Count them in
   `meta.unmapped_greek_strong_count`; those OT tokens produce no
   `lxx_equivalent` row and are not silently reassigned.
5. **Proximity keeps suffixes exact and normalizes only leading zeros and
   orientation.** `H871a` is not `H871`; a suffixed code never falls back to its
   base. OT codes use `H` (Hebrew) or `A` (Aramaic); NT codes use `G`.
   Cross-language pairs in either order (`H-G`, `G-H`, `A-G`, `G-A`) are
   stored with the OT side in `ot_strong` and the NT side in `nt_strong`.
   Same-language pairs (`H-H`, `G-G`) are dropped. `distance` is LOWER =
   closer.
6. **Provenance is in each row.** Both tables carry `tier = 'data'` and
   `source = 'macula-hebrew'` (Clear's proximity file is read from the MACULA
   Hebrew source when available, else MACULA Greek).
7. **Cite lemmas.** `hebrew_lemma` and `greek_lemma` are citable ids; the
   Strong's strings and distances are annotations, not ids.

## Tables

### `lxx_equivalent` (alignment)

One row per distinct `(hebrew_lemma, greek_lemma, greek_strong)` with at least
one OT token carrying both `lemma_id` and non-empty `greek_strong`. Rows are
ordered by `hebrew_lemma, greek_lemma, greek_strong`.

| column | type | null | description |
|---|---|---|---|
| `hebrew_lemma` | VARCHAR | no | OT lemma id, `lemma:<NFC lemma>`. Citable. |
| `greek_lemma` | VARCHAR | no | Greek NT lemma id, `lemma:<NFC lemma>`. Citable. |
| `greek_strong` | VARCHAR | no | Bare numeric Greek Strong's number from `ot.token.greek_strong`. |
| `n` | INTEGER | no | Count of OT tokens with this lemma and `greek_strong`. |
| `tier` | VARCHAR | no | Always `'data'`. |
| `source` | VARCHAR | no | Always `'macula-hebrew'`. |

Saved query: `queries/lxx_equivalents.sql` (`-- edition: bridge`), parameter
`lemma` (Hebrew or Aramaic pointed NFC dictionary form).

### `cross_language_proximity` (synonym distance, not alignment)

Cross-language pairs from Clear's `Proximity.tsv`, mapped to OT lemmas through
`ot.token.strong` and `ot.token.lang`, and to NT lemmas through
`nt.lemma.strongs`. Rows are ordered by `hebrew_lemma, greek_lemma, ot_strong,
nt_strong, distance`.

| column | type | null | description |
|---|---|---|---|
| `hebrew_lemma` | VARCHAR | no | OT lemma id, `lemma:<NFC lemma>`. Citable. (Can be an Aramaic word: see `ot_strong`.) |
| `greek_lemma` | VARCHAR | no | Greek NT lemma id, `lemma:<NFC lemma>`. Citable. |
| `ot_strong` | VARCHAR | no | Canonical OT code: `H` or `A` plus number with leading zeros removed and any suffix kept, e.g. `H871a`. |
| `nt_strong` | VARCHAR | no | Greek code: `G` plus the bare number, e.g. `G2316`. |
| `distance` | DOUBLE | no | Clear synonym distance; lower means closer. NOT LXX alignment. |
| `tier` | VARCHAR | no | Always `'data'`. |
| `source` | VARCHAR | no | Always `'macula-hebrew'`. |

The OT side is built from distinct
`(lemma_id, (CASE WHEN lang = 'A' THEN 'A' ELSE 'H' END) || regexp_replace(strong,
'^0*([0-9])', '\1'))` on `ot.main.token` where `lemma_id`, `strong` and
non-empty `strong` are present. The NT side is `nt.main.lemma.id` paired with
`'G' || unnest(strongs)`.

### `meta` (key/value)

| key | value |
|---|---|
| `build_id` | 16-character SHA-256 prefix over canonical JSON of sorted rows of the bridge tables plus `source_commits`. Deterministic; never reads a clock. |
| `edition` | Always `'bridge'`. |
| `source_commits` | JSON object merging the NT and OT `source_commits` dicts (source name -> commit). |
| `attribution` | Combined, deduplicated attribution strings from the NT and OT builds. |
| `unmapped_greek_strong_count` | Count of distinct non-null, non-empty `ot.main.token.greek_strong` values that appear in no `nt.main.lemma.strongs` value. |

## Querying

The bridge runs under the same locked-down sandbox as `gbg`/`otg`:
`gbg sql --db build-bridge/bridge.duckdb 'SELECT ...'` or
`gbg query --db build-bridge/bridge.duckdb ...`. Saved queries listed for the
bridge are only those with `-- edition: bridge`; corpus queries marked `any`
assume `token`/`verse`/`lemma` tables and are not listed or allowed.
