# Notice: data sources and attribution

The **code** in this repository is MIT-licensed (see `LICENSE`). The **data**
it builds from, and therefore every built artifact (`build/`, Parquet files,
the DuckDB database, query results), is licensed by its owners as below.
Built artifacts are adaptations: the text is NFC-normalised, fields are
renamed and restructured into node and edge tables, and non-open fields are
removed.

## MACULA Greek Linguistic Datasets -- CC BY 4.0

MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/
© 2022-2024 Biblica, Inc., licensed under CC BY 4.0. Pinned by commit in
`sources.lock.json`. MACULA licenses by component; this build uses:

| Component | Fields used | License | Attribution |
|---|---|---|---|
| SBLGNT text | surface text, `after`, `normalized` | CC BY 4.0 | SBL Greek New Testament (SBLGNT), copyright 2010 by the Society of Biblical Literature and Logos Bible Software, https://github.com/LogosBible/SBLGNT |
| Clear (MACULA) | ids, morphology, lemmas, Strong's, syntax trees, roles, semantic frames, participant referents | CC BY 4.0 | MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/ |
| Berean Interlinear | `gloss` | Public domain | Berean Interlinear Bible glosses, placed in the public domain on 2023-04-30, https://interlinearbible.com/ |
| Cherith Glosses | `english` (and the search terms derived from it) | CC BY 4.0 | Cherith Glosses for the Greek New Testament, by Andi Wu, Copyright (C) 2023 by Cherith Analytics |
| Clear synonyms | Strong's-to-Strong's semantic proximity (`lemma_proximity`) | CC BY 4.0 | MACULA Greek Linguistic Datasets (Clear synonyms: Strong's-to-Strong's semantic proximity, sources/Clear/synonyms), available at https://github.com/Clear-Bible/macula-greek/ |

**Excluded:** MACULA's Louw-Nida semantic domains (`domain`, `ln`) come from
the United Bible Societies MARBLE project and are "used with permission", not
under an open license. They are removed at parse time and from the test
fixtures, and no built artifact contains them.

## SBLGNT critical apparatus -- CC BY 4.0

The SBLGNT critical apparatus XML from Faithlife/SBLGNT is pinned by commit in
`sources.lock.json`. It records printed edition comparisons (`variant_unit`,
`variant_reading`, `variant_witness`) and never primary manuscript collations.

| Component | Fields used | License | Attribution |
|---|---|---|---|
| SBLGNT apparatus | `variant_unit`, `variant_reading`, `variant_witness` fields | CC BY 4.0 | SBL Greek New Testament (SBLGNT), copyright 2010 by the Society of Biblical Literature and Logos Bible Software, https://github.com/Faithlife/SBLGNT |

## Open Scriptures Hebrew Bible (OSHB / morphhb) -- CC BY 4.0

The OSHB WLC XML files from Open Scriptures (morphhb) are pinned by commit in
`sources.lock.json`. They supply the Ketiv-Qere apparatus (`variant_unit`,
`variant_reading`, `variant_witness`) for the Hebrew OT.

| Component | Fields used | License | Attribution |
|---|---|---|---|
| OSHB Ketiv-Qere | `unit_type`, `base_text`, `source_dataset`, `license`, `reading_text`, `normalized_text`, `witness_id`, `witness_kind`, `siglum`, `date_range`, `support_type` | CC BY 4.0 | Open Scriptures Hebrew Bible (OSHB / morphhb), CC BY 4.0, https://github.com/openscriptures/morphhb |

## Kittel Biblia Hebraica 1909 page index -- public domain

The Kittel BHK 1909 page index is a public-domain page index vendored under
`vendor/bhk-1909-pages/` and pinned by sha256. It supplies `apparatus_page`
verse-to-PDF-page pointers.

| Component | Fields used | License | Attribution |
|---|---|---|---|
| BHK 1909 pages | `work_key`, `title`, `page_num`, `source_url`, `license` | public domain | Rudolf Kittel, Biblia Hebraica (2nd ed., 1909), public domain page index |

## MACULA Hebrew Linguistic Datasets -- CC BY 4.0

MACULA Hebrew Linguistic Datasets, available at https://github.com/Clear-Bible/macula-hebrew/
Pinned by commit in `sources.lock.json`. MACULA licenses by component; this build uses:

| Component | Fields used | License | Attribution |
|---|---|---|---|
| WLC text | `text`, `unicode`, `after` | public domain | Westminster Leningrad Codex, Groves Center at Westminster Theological Seminary, public-domain / unrestricted use notice |
| Clear (MACULA Hebrew) | ids, morphology, lemmas, Strong's, syntax trees, roles, frames, participant referents | CC BY 4.0 | Clear Bible, MACULA Hebrew, CC BY 4.0 |
| Cherith Glosses | `gloss`, `english`, `transliteration`, `mandarin` | CC BY 4.0 | Cherith Glosses for the Hebrew Old Testament, Andi Wu, CC BY 4.0 |
| Septuagint equivalents | `greek`, `greekstrong` | CC BY 4.0 | Greek equivalents drawn from the Septuagint (MACULA Hebrew) |
| Clear synonyms | `StrongNumberX1`, `StrongNumberX2`, `Distance` | CC BY 4.0 | Clear synonyms (MACULA Hebrew), CC BY 4.0 |

**Excluded:** Semantic Dictionary of Biblical Hebrew fields `sdbh`, `lexdomain`,
`coredomain`, and `contextualdomain` are used with permission, not under an
open license. They are removed at parse time, and no built artifact contains
them.

## Topical indexes -- CC BY

| Source | What | License | Attribution |
|---|---|---|---|
| Nave's Topical Bible | topics, subtopics and the verses they cite (`naves_topic`, `naves_topic_verse`) | CC BY 4.0 | Nave's Topical Bible (Orville J. Nave, 1896), as structured data in BibleData by Brady Stephenson, https://github.com/BradyStephenson/bible-data (CC BY 4.0) |
| OpenBible.info topics | topics and the verses readers voted for (`openbible_topic`, `openbible_topic_verse`) | CC BY | Topical Bible data from OpenBible.info, https://www.openbible.info/topics (CC BY) |

Nave's 1896 text is in the public domain; the structured CSV is licensed CC BY 4.0
by its repository, which does not say how it was digitised. The OpenBible data is
regenerated weekly without version history, so a dated snapshot is committed under
`vendor/openbible/` and pinned by sha256.

The fixture under `tests/fixtures/macula/` is a subset of the above (Philemon,
2 John, 3 John) with the excluded fields removed; see
`tests/fixtures/ATTRIBUTION.md`. The Hebrew fixture under
`tests/fixtures/hebrew/` is a Ruth 1 subset of MACULA Hebrew, the OSHB Ruth XML,
the Kittel BHK 1909 page index and the topical indexes; see
`tests/fixtures/hebrew/ATTRIBUTION.md`. The LXX fixture under
`tests/fixtures/lxx/` is a Ruth subset of the Brenton text, its vref index and
the public-domain LXX page index; see `tests/fixtures/lxx/ATTRIBUTION.md`.

## Brenton Greek Septuagint (LXX) -- public domain

The Brenton LXX text and vref index from BibleNLP/ebible are pinned by commit
in `sources.lock.json`. `brenton-lxx` supplies the Tier 1 `book`, `verse` and
`token` text for the `lxx` edition. There is no LXX morphology, lemma, Strong's
or syntax layer in this build.

| Component | Fields used | License | Attribution |
|---|---|---|---|
| Brenton LXX | `surface`, `after`, `normalized`, `text`, `lemma`, `morph`, and apparatus text fields reserved for later tiers | LicenseRef-PublicDomain | Sir Lancelot C. L. Brenton Greek Septuagint (1851, public domain via eBible.org / BibleNLP/ebible) |

## LXX apparatus page index -- public domain

The Swete (1887-1894) and Brooke-McLean (1906-1930) page index is a
public-domain page index vendored under `vendor/lxx-apparatus-pages/` and
pinned by sha256. It supplies LXX `apparatus_page` verse-to-PDF-page pointers.

| Component | Fields used | License | Attribution |
|---|---|---|---|
| LXX apparatus pages | `work_key`, `title`, `page_num`, `source_url`, `license` | LicenseRef-PublicDomain | Henry Barclay Swete, The Old Testament in Greek (1887-1894) and Brooke-McLean, The Old Testament in Greek (1906-1930), public domain page index |
