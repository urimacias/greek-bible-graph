STE: 80%

# Old Testament Graph (otg) Decisions — D-18 to D-30

These decisions extend the decision log (`D-1` to `D-17`) in [DESIGN.md](DESIGN.md). Every decision names its alternative, its reason, and when to revisit it.

| # | Decision | Why |
|---|---|---|
| D-18 | One engine, two editions. `otg` is a second console script in the same repo. | The gates, parsers, and queries are shared. A fork of the code duplicates 5,000 lines. |
| D-19 | The edition is a parameter. Remove the global `ids.EDITION` from the build path. | The NT and the OT use different id schemes. A global constant cannot hold both. |
| D-20 | One database per edition, in sibling build directories. NT: `build/` (`build/gbg.duckdb`). OT: `build-otg/` (`build-otg/otg.duckdb`). Bridge: `build-bridge/` (`build-bridge/bridge.duckdb`). Committed manifests: root `build-manifest.json` and root `build-manifest-otg.json`. | `store.build` checks `BUILD_ENTRIES` and runs `shutil.rmtree(out)` on swap. Nesting OT inside `build/otg/` would either make `gbg build` refuse `build/` or delete the OT build on every NT rebuild. |
| D-21 | A token is a morph (one `<w>` element). The token row has `morph` (the morphology code) and `morph_no` (the morph number in the word). The orthographic word is a grouping by `(verse, word)`. | `morph` is already a `VARCHAR` code in the NT table. `morph_no` holds the id digit without a name clash. |
| D-22 | Exclude the SDBH fields: `sdbh`, `lexdomain`, `coredomain`, `contextualdomain`. Include `greek` and `greekstrong` as `greek` and `greek_strong`. | SDBH is "used with permission". The upstream `LICENSE.md` covers the LXX equivalents under CC BY 4.0. |
| D-23 | Keep `strongnumberx` raw. Never guess a base Strong's code. Join `lemma_proximity` only after a canonical transform: `H` or `A` from `lang`, leading zeros removed, suffix kept. Load all intra-OT pairs (`H–H`, `A–A`, `H–A`, `A–H`) in `otg` and all cross-testament pairs (`H–G`, `G–H`, `A–G`, `G–A`) in the bridge. | Raw values are `0871a`. `Proximity.tsv` writes `H2416d`, `A2417a`, `H3289`. A base-code guess would merge homographs. Loading only `H–H` would drop 10,556 Aramaic intra-OT pairs. |
| D-24 | Aramaic is not Hebrew. The token table has `lang` (`H` or `A`). The skill says so. | Daniel and Ezra contain 7,549 Aramaic morphs. |
| D-25 | Build the bridge database at build time, with a `meta` table (`edition = 'bridge'`). Runtime queries stay in the sandbox. | The sandbox blocks `ATTACH` and `db.run_query` requires `meta`. A materialized bridge needs no attach. |
| D-26 | Keep the checkout path in BibleHarness. Add the `otg` binary beside `gbg`. | The path is pinned in SPECS and in the MCP defaults. A rename adds no value. |
| D-27 | `frame`, `subjref`, and `participantref` targets in Hebrew omit the leading `o`. Normalize to `o` + 12 digits. Drop trailing empty frame targets. | Upstream writes `010010010031`. The token `xml:id` is `o010010010031`. Frame roles end with `;`. |
| D-28 | Keep Greek columns and values exact. Hebrew columns are declared separately in `TOKEN_HE` and `WG_HE`. Allow nullable `lemma`, `lemma_key`, and `lemma_id` in `TOKEN_HE` when upstream leaves `lemma` empty (such as bound pronominal suffixes). | The NT manifest and every NT query must stay byte-identical. Pronominal suffixes carry synthetic Strong's codes (`2050b`) without a lexical lemma. |
| D-29 | Tag saved queries with `-- edition: sblgnt \| wlc \| bridge \| any` (default `any`). Filter `query --list` and `run_saved` by the target database edition. | Greek-only queries read `gcase`, `voice`, `mood`, and `tense`, which do not exist in `TOKEN_HE`. Bridge queries read `lxx_equivalent`, which does not exist in `gbg.duckdb`. |
| D-30 | Develop `otg` on branch `feat/otg` and push to remote fork `git@github.com:urimacias/greek-bible-graph.git`. | `SPECS.md` must pin a reproducible commit that other machines can fetch without modifying upstream `origin`. |

---

## Decision Details

### D-18 — One engine, two editions
**Alternative:** Fork the `greek-bible-graph` repository into a separate `hebrew-bible-graph` package.
**Reason:** The license gate, lock verification, manifest hashing, SQL sandbox, reference parser, and saved-query runner are edition-neutral. A separate package duplicates roughly 5,000 lines of tested infrastructure.
**Revisit when:** The OT graph diverges into non-MACULA sources or incompatible table structures that require separate release cadences.

### D-19 — Edition as a parameter
**Alternative:** Keep `ids.EDITION` as a module global or switch it via an environment variable.
**Reason:** Global state breaks in-process tests, bridge builds, and callers that touch both editions. Passing `Edition` explicitly makes every helper pure and testable.
**Revisit when:** Never; explicit parameters remain strictly better than module globals.

### D-20 — Sibling build directories
**Alternative:** Store the OT build under `build/otg/` inside `build/`, or put both editions into one DuckDB file.
**Reason:** `store.build` validates `BUILD_ENTRIES` and replaces the entire `out` directory with `shutil.rmtree(out)`. Nesting OT inside `build/otg/` causes `gbg build` to either fail or wipe the OT build. Sibling directories (`build/`, `build-otg/`, `build-bridge/`) keep each edition atomic and keep `build-manifest.json` byte-identical.
**Revisit when:** Upstream merges NT and OT into one unified release or `store.build` switches to single-file replacement.

### D-21 — Morph-level tokens and orthographic word grouping
**Alternative:** Collapse multiple `<w>` morphs into one orthographic word row.
**Reason:** Upstream `frame`, `subjref`, and `participantref` target individual `<w>` morph IDs (`o010010010011`, `o010010010012`), which share `ref="GEN 1:1!1"`. Storing morphs as tokens preserves every edge without synthetic sub-token tables, while `(verse_id, word)` groups orthographic words cleanly. `morph_no` holds the 1-based digit so `morph` stays the morphology code.
**Revisit when:** Users need a first-class citable `word` node table in v2.

### D-22 — Exclude SDBH, include LXX equivalents
**Alternative:** Drop `greek` and `greekstrong` alongside SDBH, or load SDBH behind a private flag.
**Reason:** The repo enforces open licenses only (`gbg/licenses.py`). SDBH (`sdbh`, `lexdomain`, `coredomain`, `contextualdomain`) is "used with permission" and must stay excluded at parse time. Upstream `LICENSE.md` places the Septuagint equivalents (`greek`, `greekstrong`) under CC BY 4.0, enabling the cross-testament bridge.
**Revisit when:** UBS releases SDBH under an open license (CC BY, CC0, or Public Domain).

### D-23 — Raw `strongnumberx` and exact canonical proximity joins
**Alternative:** Strip suffixes (`a`, `b`, `c`, `d`, `j`, `h`) to match base Strong's numbers, or load only `H–H` rows from `Proximity.tsv`.
**Reason:** Stripping suffixes merges distinct Hebrew homographs across 176,410 morphs. Keeping `strongnumberx` raw and applying an exact `H`/`A` + unpadded digits + suffix transform preserves homograph boundaries. Loading all intra-OT combinations (`H–H`, `A–A`, `H–A`, `A–H`) captures all 76,469 intra-OT synonym rows instead of dropping 10,556 Aramaic pairs.
**Revisit when:** Clear Bible disambiguates suffixed Strong's numbers in a future `Proximity.tsv` release.

### D-24 — Distinguish Aramaic from Hebrew via `lang`
**Alternative:** Treat the entire WLC corpus as Hebrew.
**Reason:** Daniel and Ezra contain 7,549 Aramaic morphs (`lang = 'A'`), which use `A`-prefixed Strong's keys in `Proximity.tsv` and must never be mislabeled as Hebrew in BibleHarness notes.
**Revisit when:** Never; this is a factual boundary of the WLC text.

### D-25 — Materialized bridge database with `meta`
**Alternative:** Use DuckDB `ATTACH` inside `otg sql` at query time.
**Reason:** The query sandbox disables external file access (`SET enable_external_access = false`) and `ATTACH`. Building a standalone `build-bridge/bridge.duckdb` at build time with a standard `meta` table (`edition = 'bridge'`) lets `db.run_query` inspect cross-testament links inside the existing sandbox.
**Revisit when:** A separate multi-database read-only service replaces the CLI sandbox.

### D-26 — Keep checkout path and place `otg` beside `gbg`
**Alternative:** Rename `data/sources/greek-bible-graph` to `bible-graph`.
**Reason:** `SPECS.md`, `gbg_tools.py`, and existing operator docs pin the checkout path. Adding the `otg` entry point in `.venv/bin/otg` requires no path migration.
**Revisit when:** Upstream renames the repository or BibleHarness migrates its MCP substrate.

### D-27 — Normalize 12-digit edge targets and trim empty trailing frame fillers
**Alternative:** Store raw 12-digit edge targets without `o`, or keep empty strings after trailing `;` in `frame`.
**Reason:** `token.xml_id` starts with `o` (`o010010010031`). Prefixing `o` makes every edge target match `xml_id` and mint `wlc:o...` cleanly. Dropping trailing empty parts after `;` prevents fake `dangling-edge` errors.
**Revisit when:** Upstream adds the `o` prefix or drops trailing semicolons in `macula-hebrew`.

### D-28 — Separate `TOKEN_HE`/`WG_HE` with nullable lemma fields
**Alternative:** Share one wide `token` table with NULL Greek columns, or invent synthetic lemmas for empty upstream `lemma` values.
**Reason:** Separate declarations keep SBLGNT byte-identical and prevent misleading NULL Greek columns (`gcase`, `tense`, `voice`, `mood`) in Hebrew schemas. Bound pronominal suffixes (`pos = 'suffix'`) have empty `lemma` upstream, so `lemma`, `lemma_key`, and `lemma_id` must be nullable in `TOKEN_HE` rather than inventing lemmas.
**Revisit when:** Upstream assigns explicit lemma forms to bound pronominal suffixes.

### D-29 — Per-query `-- edition:` header filtering
**Alternative:** Let `otg query --list` show every query and fail at runtime when Greek-only columns are missing.
**Reason:** Greek queries reference `gcase`, `voice`, `mood`, and `tense`, and bridge queries reference `lxx_equivalent`. Filtering `load_all` and `run_saved` by `-- edition:` prevents binder errors and keeps agent tool discovery clean.
**Revisit when:** All saved queries become schema-agnostic or move into edition subdirectories.

### D-30 — Remote fork `urimacias/greek-bible-graph` on branch `feat/otg`
**Alternative:** Keep commits on a local-only branch without pushing to GitHub.
**Reason:** BibleHarness pins the `greek-bible-graph` commit in `SPECS.md`. A remote fork allows any machine to fetch and reproduce the pinned `otg` build.
**Revisit when:** Upstream `nathanwdavis/greek-bible-graph` merges `feat/otg`.
