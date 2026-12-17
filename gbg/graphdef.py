"""THE graph: every table, column and edge, declared once.

This borrows auto-zettel-skill's hardest-won structural rule
(``scripts/zettel_lib/graph.py``): four tools walked the note graph four
slightly different ways until the walk lived in one module, because "a graph
read four slightly different ways is a graph nobody can reason about". Here
the same principle is taken one step further -- the graph is *data*, and
everything that needs to know its shape is generated from this module:

* the DDL the build creates (``store.py``);
* the ``edge`` view that unions every relation, and the ``--pgq`` property
  graph (``db.py``);
* the ``dangling-edge`` lint, one check per declared reference (``lint.py``);
* the license lint: every column names the upstream component its data comes
  from, or ``gbg`` for values this build computes (``lint.py``);
* the schema document Claude reads before writing SQL (``schemadoc.py``).

Relations come in two shapes, deliberately. A 1:1 relation (a token's verse,
its parent word group, its lemma) is a foreign-key column: Claude writes
``token.lemma = 'θεός'``, not a three-way join. Only many-to-many or
attributed relations get their own edge table. That also sidesteps a
polymorphic "child" edge (word group -> word group | token), which neither
SQL/PGQ nor typed property-graph engines accept: the tree is two foreign keys,
``wg.parent_wg`` and ``token.parent_wg``.

Every edge table carries ``tier`` -- where the edge came from, mirroring
graph.py's split between curated links and observed mentions:

    data      asserted by the upstream dataset (everything in the NT build)
    asserted  asserted by a person in a note (reserved: zettel citations)
    computed  proposed by an algorithm; NEVER in a canonical table -- it
              belongs in a proposed_* table awaiting review

and a nullable ``confidence``, because "upstream data" is not always certain
(the LXX morphology is statistical). Tier says who; confidence says how sure.
"""

from __future__ import annotations

from dataclasses import dataclass

from .editions import SBLGNT, Edition

TIERS = ("data", "asserted", "computed")
#: The component name for values this build computes (ids, ordinals, counts).
GBG = "gbg"


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    doc: str
    component: str                 # upstream component, or GBG
    ref: str | None = None         # referenced table (its ``id``), if a foreign key
    label: str | None = None       # edge label when ``ref`` is set
    nullable: bool = True
    enum: bool = False             # schema doc lists the distinct values


@dataclass(frozen=True)
class Table:
    name: str
    kind: str                      # "node" | "edge" | "index"
    doc: str
    columns: tuple[Column, ...]
    pk: tuple[str, ...]            # canonical row order, for hashing and export

    def column(self, name: str) -> Column:
        for c in self.columns:
            if c.name == name:
                return c
        raise KeyError(name)

    @property
    def refs(self) -> tuple[Column, ...]:
        return tuple(c for c in self.columns if c.ref)


def C(name, type_, doc, component=GBG, **kw) -> Column:
    return Column(name, type_, doc, component, **kw)


MC = "macula-clear"
TXT = "sblgnt-text"
APPARATUS = "sblgnt-apparatus"
OSHB_KQ = "oshb-ketiv-qere"
WLC_TXT = "wlc-text"
MC_HE = "macula-hebrew-clear"
CHERITH_HE = "cherith-gloss"
LXX_EQ = "septuagint-equivalents"
SYN = "clear-synonyms"
BHK_PAGES = "bhk-1909-pages"
LXX_TXT = "brenton-lxx"
LXX_PAGES = "lxx-apparatus-pages"

EDGE_COLS = (
    C("tier", "VARCHAR", "Where the edge came from: data | asserted | computed.",
      nullable=False, enum=True),
    C("confidence", "DOUBLE", "Certainty in [0,1] when the source states one; NULL otherwise."),
    C("source", "VARCHAR", "Source that asserted the edge (a sources.lock.json name).",
      nullable=False, enum=True),
)

TABLES_GR: tuple[Table, ...] = (
    Table("book", "node", "The 27 books of the SBLGNT.", (
        C("id", "VARCHAR", "Book id, e.g. sblgnt:PHM.", nullable=False),
        C("code", "VARCHAR", "USFM code, e.g. PHM.", nullable=False),
        C("num", "INTEGER", "MACULA book number (MAT=40 .. REV=66).", nullable=False),
        C("name", "VARCHAR", "English name.", nullable=False),
        C("sbl", "VARCHAR", "SBL Handbook abbreviation, e.g. Phlm.", nullable=False),
        C("ord", "INTEGER", "Canonical order, 1-based.", nullable=False),
        C("n_chapters", "INTEGER", "Chapters in this edition.", nullable=False),
        C("n_verses", "INTEGER", "Verses in this edition.", nullable=False),
        C("n_tokens", "INTEGER", "Words in this edition.", nullable=False),
    ), ("id",)),

    Table("verse", "node",
          "One verse. Verses and sentences are INDEPENDENT hierarchies over the same "
          "tokens: a sentence may span verses and a verse may be split across sentences.", (
        C("id", "VARCHAR", "Verse id, e.g. sblgnt:PHM.1.20. Citable.", nullable=False),
        C("book_id", "VARCHAR", "Book.", ref="book", label="IN_BOOK", nullable=False),
        C("chapter", "INTEGER", "Chapter number.", nullable=False),
        C("verse", "INTEGER", "Verse number.", nullable=False),
        C("ord", "INTEGER", "Global verse order, 1-based.", nullable=False),
        C("first_token", "VARCHAR", "First token (surface order).", ref="token",
          label="FIRST_TOKEN", nullable=False),
        C("last_token", "VARCHAR", "Last token (surface order).", ref="token",
          label="LAST_TOKEN", nullable=False),
        C("n_tokens", "INTEGER", "Words in the verse.", nullable=False),
        C("text", "VARCHAR", "The verse's Greek text with punctuation.", TXT, nullable=False),
    ), ("id",)),

    Table("sentence", "node",
          "One sentence as MACULA's syntax trees divide the text. Ids are build-local: "
          "do not cite them.", (
        C("id", "VARCHAR", "Sentence id, sblgnt:s:<leftmost token>. Not citable.", nullable=False),
        C("book_id", "VARCHAR", "Book.", ref="book", label="IN_BOOK", nullable=False),
        C("ord", "INTEGER", "Global sentence order, 1-based.", nullable=False),
        C("root_wg", "VARCHAR", "Root word group; NULL when the root is a lone word.",
          ref="wg", label="ROOT"),
        C("first_token", "VARCHAR", "First token (surface order).", ref="token",
          label="FIRST_TOKEN", nullable=False),
        C("last_token", "VARCHAR", "Last token (surface order).", ref="token",
          label="LAST_TOKEN", nullable=False),
        C("n_tokens", "INTEGER", "Words in the sentence.", nullable=False),
        C("text", "VARCHAR", "The sentence's Greek text with punctuation.", TXT, nullable=False),
    ), ("id",)),

    Table("wg", "node",
          "A word group (syntactic constituent) in MACULA's trees. Ids are build-local: "
          "do not cite them; cite the tokens a group covers.", (
        C("id", "VARCHAR", "Word-group id, sblgnt:wg:<leftmost token>.<depth>. Not citable.",
          nullable=False),
        C("sentence_id", "VARCHAR", "Sentence.", ref="sentence", label="IN_SENTENCE",
          nullable=False),
        C("parent_wg", "VARCHAR", "Parent word group; NULL for a sentence root.", ref="wg",
          label="CHILD_OF"),
        C("depth", "INTEGER", "0 for the sentence root.", nullable=False),
        C("child_ord", "INTEGER", "Position among the parent's children, 1-based.",
          nullable=False),
        C("tree_ord", "INTEGER", "Preorder position among word groups in the sentence.",
          nullable=False),
        C("class", "VARCHAR", "Constituent class: cl (clause), np, vp, pp, adjp, advp, ...",
          MC, enum=True),
        C("rule", "VARCHAR", "MACULA phrase-structure rule, e.g. S-V-O, NpaNp.", MC),
        C("role", "VARCHAR", "Role in the parent clause: s (subject), v, o, io, adv, p, "
          "vc, aux, o2.", MC, enum=True),
        C("type", "VARCHAR", "Group type, e.g. apposition, group.", MC, enum=True),
        C("articular", "VARCHAR", "'true' when the group is articular.", MC, enum=True),
        C("junction", "VARCHAR", "Junction type, e.g. apposition, coordinate.", MC, enum=True),
        C("predication", "VARCHAR", "'elided' when the clause's predicate is elided.", MC,
          enum=True),
        C("clause_type", "VARCHAR", "Clause type where MACULA states one.", MC, enum=True),
        C("upstream_node_id", "VARCHAR", "MACULA's nodeId, on the minority of groups that "
          "keep one.", MC),
        C("first_token", "VARCHAR", "Leftmost covered token (surface order).", ref="token",
          label="FIRST_TOKEN", nullable=False),
        C("last_token", "VARCHAR", "Rightmost covered token (surface order).", ref="token",
          label="LAST_TOKEN", nullable=False),
        C("n_tokens", "INTEGER", "Tokens the group dominates.", nullable=False),
        C("contiguous", "BOOLEAN", "False when the group's tokens are not adjacent in the text.",
          nullable=False),
    ), ("id",)),

    Table("token", "node", "One word of the SBLGNT, with MACULA's annotations.", (
        C("id", "VARCHAR", "Token id, sblgnt:<xml:id>, e.g. sblgnt:n57001001001. Citable.",
          nullable=False),
        C("xml_id", "VARCHAR", "MACULA's xml:id.", MC, nullable=False),
        C("ref", "VARCHAR", "MACULA ref, BOOK C:V!W, e.g. PHM 1:1!1.", MC, nullable=False),
        C("book_id", "VARCHAR", "Book.", ref="book", label="IN_BOOK", nullable=False),
        C("verse_id", "VARCHAR", "Verse.", ref="verse", label="IN_VERSE", nullable=False),
        C("sentence_id", "VARCHAR", "Sentence.", ref="sentence", label="IN_SENTENCE",
          nullable=False),
        C("parent_wg", "VARCHAR", "Parent word group in the tree; NULL for a lone-word "
          "sentence.", ref="wg", label="CHILD_OF"),
        C("lemma_id", "VARCHAR", "Lemma node.", ref="lemma", label="HAS_LEMMA", nullable=False),
        C("next_id", "VARCHAR", "Next token in the same book (surface order).", ref="token",
          label="NEXT"),
        C("ord", "INTEGER", "Global surface order, 1-based.", nullable=False),
        C("chapter", "INTEGER", "Chapter.", nullable=False),
        C("verse", "INTEGER", "Verse.", nullable=False),
        C("word", "INTEGER", "Word number within the verse, 1-based.", nullable=False),
        C("depth", "INTEGER", "Depth in the syntax tree (parent's depth + 1).", nullable=False),
        C("child_ord", "INTEGER", "Position among the parent's children, 1-based.",
          nullable=False),
        C("tree_ord", "INTEGER", "Position in tree (constituent) order within the sentence.",
          nullable=False),
        C("surface", "VARCHAR", "The word as printed, NFC.", TXT, nullable=False),
        C("after", "VARCHAR", "What follows the word: a space, or punctuation (then a space).",
          TXT, nullable=False, enum=True),
        C("normalized", "VARCHAR", "Normalised surface form (NFC).", TXT, nullable=False),
        C("surface_key", "VARCHAR", "gbg_key(surface): accent/case-free lookup key.", TXT,
          nullable=False),
        C("lemma", "VARCHAR", "Dictionary form, NFC. Accent- and case-sensitive.", MC,
          nullable=False),
        C("lemma_key", "VARCHAR", "gbg_key(lemma): accent/case-free lookup key (one-to-many).",
          MC, nullable=False),
        C("strong", "VARCHAR", "Strong's number(s); compounds look like 1537+4053.", MC,
          nullable=False),
        C("morph", "VARCHAR", "Robinson-style morphology code, e.g. N-NSM, V-AAI-3S.", MC,
          nullable=False),
        C("pos", "VARCHAR", "Part of speech: noun, verb, det, conj, pron, prep, adj, adv, "
          "ptcl, num, intj.", MC, nullable=False, enum=True),
        C("type", "VARCHAR", "Sub-type, e.g. proper / common for nouns.", MC, enum=True),
        C("person", "VARCHAR", "first | second | third.", MC, enum=True),
        C("number", "VARCHAR", "singular | plural.", MC, enum=True),
        C("gender", "VARCHAR", "masculine | feminine | neuter.", MC, enum=True),
        C("gcase", "VARCHAR", "Grammatical case (named gcase: CASE is an SQL keyword).", MC,
          enum=True),
        C("tense", "VARCHAR", "aorist, present, imperfect, perfect, future, pluperfect.", MC,
          enum=True),
        C("voice", "VARCHAR", "active | middle | passive (and deponent variants).", MC,
          enum=True),
        C("mood", "VARCHAR", "indicative, subjunctive, imperative, optative, infinitive, "
          "participle.", MC, enum=True),
        C("degree", "VARCHAR", "comparative | superlative.", MC, enum=True),
        C("role", "VARCHAR", "The word's own role when it is a direct clause constituent "
          "(v, s, o, adv, ...). NULL when the role belongs to a group above it.", MC,
          enum=True),
        C("rule", "VARCHAR", "Rule, on words that stand as a constituent on their own.", MC),
        C("junction", "VARCHAR", "Junction type on the word, where stated.", MC, enum=True),
        C("discontinuous", "BOOLEAN", "True when the word sits away from its constituent.",
          MC, nullable=False),
        C("gloss", "VARCHAR", "Berean Interlinear contextual gloss (public domain).", "berean"),
        C("english", "VARCHAR", "Cherith English gloss (CC BY 4.0).", "cherith"),
        C("english_terms", "VARCHAR[]", "Search stems of the Cherith gloss (gbg/english.py): "
          "knew/known/knowing -> know; stopwords and [insertions] dropped. NULL when there "
          "is no gloss. Match with list_has_any(english_terms, [...]) or the saved query "
          "lemmas_by_gloss; never type stems by hand.", "cherith"),
        C("english_negated", "BOOLEAN", "True when the gloss negates its content (\"not "
          "know\", \"without knowing\"): the word is ABOUT the terms, negatively.", "cherith"),
    ), ("id",)),

    Table("lemma", "node", "One dictionary form. Shared across corpora by NFC string.", (
        C("id", "VARCHAR", "Lemma id, lemma:<NFC lemma>. Citable.", nullable=False),
        C("lemma", "VARCHAR", "The lemma, NFC.", MC, nullable=False),
        C("key", "VARCHAR", "gbg_key(lemma). Several lemmas can share a key (τίς/τις).", MC,
          nullable=False),
        C("n_tokens", "INTEGER", "Occurrences in this edition.", nullable=False),
        C("strongs", "VARCHAR[]", "Distinct Strong's numbers its tokens carry (sorted).", MC,
          nullable=False),
    ), ("id",)),

    Table("refers_to", "edge",
          "Coreference: the word (usually a pronoun) refers to the target word. From "
          "MACULA's referent column. Chains can cycle: guard recursive queries.", (
        C("src", "VARCHAR", "Referring token.", ref="token", label="REFERS_TO", nullable=False),
        C("dst", "VARCHAR", "Referent token; NULL when implicit.", ref="token",
          label="REFERS_TO"),
        C("implicit", "BOOLEAN", "True for an unexpressed participant (dst is NULL).",
          nullable=False),
        C("ord", "INTEGER", "Position in the upstream list.", nullable=False),
        *EDGE_COLS,
    ), ("src", "ord")),

    Table("has_subject", "edge",
          "Coreference-resolved subject of a verb, from MACULA's subjref column. It mainly "
          "covers verbs whose subject is not expressed (90% of those have one), but about 6% "
          "of verbs with an expressed subject have one too, and no filter is applied: every "
          "upstream edge is kept. It is not the syntactic subject, and its target usually "
          "lies in another verse. For expressed subjects use the tree (a sibling constituent "
          "with role = 's') and, for pronouns, refers_to.", (
        C("src", "VARCHAR", "Verb token.", ref="token", label="HAS_SUBJECT", nullable=False),
        C("dst", "VARCHAR", "Subject referent token; NULL when implicit.", ref="token",
          label="HAS_SUBJECT"),
        C("implicit", "BOOLEAN", "True for an unexpressed participant (dst is NULL).",
          nullable=False),
        C("ord", "INTEGER", "Position in the upstream list.", nullable=False),
        *EDGE_COLS,
    ), ("src", "ord")),

    Table("frame_arg", "edge",
          "Semantic-frame argument of a predicate (usually a verb), from MACULA's frame "
          "column. A0 = agent/causer, A1 = patient/theme, A2 / AA2 = further arguments.", (
        C("src", "VARCHAR", "Predicate token.", ref="token", label="FRAME_ARG", nullable=False),
        C("dst", "VARCHAR", "Argument token; NULL when implicit.", ref="token",
          label="FRAME_ARG"),
        C("arg_role", "VARCHAR", "A0 | A1 | A2 | AA2.", MC, nullable=False, enum=True),
        C("implicit", "BOOLEAN", "True for an unexpressed participant (dst is NULL).",
          nullable=False),
        C("ord", "INTEGER", "Position in the upstream frame.", nullable=False),
        *EDGE_COLS,
    ), ("src", "ord")),

    Table("lemma_proximity", "edge",
          "Semantic proximity between two lemmas, from MACULA's Clear synonyms data "
          "(sources/Clear/synonyms/Proximity.tsv), which is keyed by Strong's number and "
          "mapped here to every lemma carrying that number. LOWER distance = CLOSER "
          "(γινώσκω-οἶδα 0.26). Each pair is listed once, in upstream's direction: treat "
          "the relation as undirected and query both columns. Upstream also pairs Greek with "
          "Hebrew/Aramaic numbers; those rows, and Greek numbers no lemma carries (e.g. "
          "suffixed G4894a), are counted in the manifest, not loaded.", (
        C("src", "VARCHAR", "Lemma (upstream StrongNumberX1).", ref="lemma",
          label="PROXIMATE_TO", nullable=False),
        C("dst", "VARCHAR", "Lemma (upstream StrongNumberX2).", ref="lemma",
          label="PROXIMATE_TO", nullable=False),
        C("src_strong", "VARCHAR", "Upstream Strong's number of src, e.g. G1097.",
          "clear-synonyms", nullable=False),
        C("dst_strong", "VARCHAR", "Upstream Strong's number of dst.", "clear-synonyms",
          nullable=False),
        C("distance", "DOUBLE", "Upstream distance in [0, 1]; lower is closer.",
          "clear-synonyms", nullable=False),
        *EDGE_COLS,
    ), ("src", "dst", "src_strong", "dst_strong")),

    Table("naves_topic", "node",
          "A topic or subtopic of Nave's Topical Bible (1896): human curation that finds "
          "passages about a subject whatever their wording. Subtopics nest under their "
          "subject (GOD > KNOWLEDGE OF). Keyed to the KJV: a reference can point at a verse "
          "whose SBLGNT wording lacks the point (1 Tim 1:17 'wise' is a variant).", (
        C("id", "VARCHAR", "Topic id: topic:naves:<subject slug>, or .../<line> for a "
          "subtopic (its line in the upstream entry).", nullable=False),
        C("title", "VARCHAR", "The subject, or the subtopic's own words.", "naves",
          nullable=False),
        C("parent_id", "VARCHAR", "The enclosing topic; NULL for a subject.", ref="naves_topic",
          label="SUBTOPIC_OF"),
        C("depth", "INTEGER", "0 for a subject, 1.. for nested subtopics.", nullable=False),
        C("path", "VARCHAR", "Titles from the subject down, joined by ' > '. Search this.",
          "naves", nullable=False),
        C("n_verses", "INTEGER", "Verses of this edition the topic itself cites (not its "
          "subtopics).", nullable=False),
    ), ("id",)),

    Table("naves_topic_verse", "edge",
          "A verse Nave's cites under a topic. Only references this edition contains; Old "
          "Testament, absent and malformed references are counted in the manifest.", (
        C("src", "VARCHAR", "Topic.", ref="naves_topic", label="CITES", nullable=False),
        C("dst", "VARCHAR", "Verse.", ref="verse", label="CITES", nullable=False),
        C("ord", "INTEGER", "Position of the reference in the upstream line.", nullable=False),
        C("ref", "VARCHAR", "The reference as upstream wrote it (book carried over).",
          "naves", nullable=False),
        *EDGE_COLS,
    ), ("src", "ord", "dst")),

    Table("openbible_topic", "node",
          "A topic of OpenBible.info's topical Bible: flat, built from readers' votes on "
          "which passages answer a search. Broad and noisy -- weigh each verse by its votes.", (
        C("id", "VARCHAR", "Topic id: topic:openbible:<title slug>.", nullable=False),
        C("title", "VARCHAR", "The topic as searched, e.g. 'omniscience of god'.",
          "openbible", nullable=False),
        C("n_verses", "INTEGER", "Verses of this edition linked to the topic.",
          nullable=False),
    ), ("id",)),

    Table("openbible_topic_verse", "edge",
          "A verse linked to an OpenBible topic, with its vote score. A range is expanded to "
          "its verses, each carrying the range's score.", (
        C("src", "VARCHAR", "Topic.", ref="openbible_topic", label="CITES", nullable=False),
        C("dst", "VARCHAR", "Verse.", ref="verse", label="CITES", nullable=False),
        C("ord", "INTEGER", "Position of the range among the topic's upstream rows.",
          nullable=False),
        C("ref", "VARCHAR", "The OSIS range as upstream wrote it.", "openbible",
          nullable=False),
        C("votes", "INTEGER", "Upstream quality score (share of readers' votes); higher is "
          "better supported.", "openbible", nullable=False),
        *EDGE_COLS,
    ), ("src", "ord", "dst")),

    Table("dominance", "index",
          "Transitive closure of the tree: every word group and every token it dominates. "
          "Turns tree questions into plain joins.", (
        C("wg_id", "VARCHAR", "Dominating word group.", ref="wg", label="DOMINATES",
          nullable=False),
        C("token_id", "VARCHAR", "Dominated token.", ref="token", label="DOMINATES",
          nullable=False),
        C("dist", "INTEGER", "Levels between them (1 = parent).", nullable=False),
    ), ("wg_id", "token_id")),

    Table("variant_unit", "node",
          "One variation unit of the SBLGNT critical apparatus: the SBLGNT base reading "
          "aligned to the tokens it spans, with the variant readings of the compared "
          "printed editions. Ids are deterministic from the verse and unit order.", (
        C("id", "VARCHAR", "Variation-unit id, e.g. sblgnt:vu:PHM.1.2.1 "
          "(sblgnt:vu:<USFM>.<ch>.<v>.<ord>, ord 1-based within verse). Citable.",
          nullable=False),
        C("edition", "VARCHAR", "Edition whose tokens the unit is aligned to (sblgnt).",
          nullable=False),
        C("verse_id", "VARCHAR", "Verse containing the unit's start token.", ref="verse",
          label="IN_VERSE", nullable=False),
        C("start_token_id", "VARCHAR", "First SBLGNT token of the base reading (or the "
          "adjacent anchor token for an addition).", ref="token", label="STARTS_AT",
          nullable=False),
        C("end_token_id", "VARCHAR", "Last SBLGNT token of the base reading; NULL for an "
          "addition anchored after its token.", ref="token", label="ENDS_AT"),
        C("anchor_pos", "VARCHAR", "Where the unit sits relative to its token anchor: "
          "at | before | after.", nullable=False, enum=True),
        C("unit_type", "VARCHAR", "Kind of difference between base and variant readings: "
          "substitution | omission | addition | transposition | orthography | edition_diff.",
          APPARATUS, nullable=False, enum=True),
        C("base_text", "VARCHAR", "The SBLGNT base reading as printed in the apparatus (NFC).",
          APPARATUS, nullable=False),
        C("source_dataset", "VARCHAR", "Upstream dataset name (sblgnt-apparatus).",
          APPARATUS, nullable=False, enum=True),
        C("license", "VARCHAR", "License of the apparatus data (CC-BY-4.0).", APPARATUS,
          nullable=False, enum=True),
    ), ("id",)),

    Table("variant_reading", "node",
          "One reading of a variation unit. Reading order 1 is always the SBLGNT base "
          "reading. Lemma, morphology and syntax impact flags mark what the reading "
          "changes relative to the base.", (
        C("id", "VARCHAR", "Reading id, e.g. sblgnt:vr:PHM.1.2.1.2 "
          "(sblgnt:vr:<USFM>.<ch>.<v>.<unit_ord>.<reading_ord>). Citable.",
          nullable=False),
        C("unit_id", "VARCHAR", "Variation unit.", ref="variant_unit", label="IN_UNIT",
          nullable=False),
        C("reading_ord", "INTEGER", "Position among the unit's readings, 1-based "
          "(1 = SBLGNT base).", nullable=False),
        C("is_base", "BOOLEAN", "True for the SBLGNT base reading.", nullable=False),
        C("reading_text", "VARCHAR", "Reading text without apparatus markers or sigla "
          "(NFC); empty for an omission.", APPARATUS, nullable=False),
        C("normalized_text", "VARCHAR", "NFC/whitespace-normalised reading text.", APPARATUS,
          nullable=False),
        C("lemma_impact", "BOOLEAN", "True when the reading differs from the base in its "
          "lemma-level word keys.", nullable=False),
        C("morph_impact", "BOOLEAN", "True when the reading's word forms differ from the "
          "base's word forms.", nullable=False),
        C("syntax_impact_flag", "BOOLEAN", "True when the base span touches syntax or "
          "participant data: token.role, dominance+wg.role (s, v, o, io, o2), frame_arg, "
          "refers_to or has_subject.", nullable=False),
    ), ("id",)),

    Table("variant_witness", "index",
          "An edition supporting a variant reading. SBLGNT apparatus witnesses are printed "
          "edition comparisons only (SBL, WH, WHmarg, WHapp, Treg, Tregmarg, NA28, NA27, "
          "NIV, RP, TR, Greeven, Holmes) -- never primary manuscript collations.", (
        C("reading_id", "VARCHAR", "Variant reading attested by this witness.",
          ref="variant_reading", label="ATTESTS", nullable=False),
        C("witness_id", "VARCHAR", "Witness id, e.g. sblgnt-apparatus:WH.", APPARATUS,
          nullable=False),
        C("witness_kind", "VARCHAR", "Kind of witness; always edition.", APPARATUS,
          nullable=False, enum=True),
        C("siglum", "VARCHAR", "Edition siglum as printed: SBL, WH, WHmarg, WHapp, Treg, "
          "Tregmarg, NA28, NA27, NIV, RP, TR, Greeven, Holmes.", APPARATUS, nullable=False,
          enum=True),
        C("date_range", "VARCHAR", "Date range where the source states one; NULL for "
          "printed editions.", APPARATUS),
        C("support_type", "VARCHAR", "How the edition supports the reading: "
          "direct | margin | bracketed.", APPARATUS, nullable=False, enum=True),
    ), ("reading_id", "witness_id")),
)

BOOK_HE = Table("book", "node", "The 39 books of the WLC.", (
    C("id", "VARCHAR", "Book id, e.g. wlc:RUT.", nullable=False),
    C("code", "VARCHAR", "USFM code, e.g. RUT.", nullable=False),
    C("num", "INTEGER", "MACULA book number (GEN=01 .. MAL=39).", nullable=False),
    C("name", "VARCHAR", "English name.", nullable=False),
    C("sbl", "VARCHAR", "SBL Handbook abbreviation, e.g. Ruth.", nullable=False),
    C("ord", "INTEGER", "Canonical order, 1-based.", nullable=False),
    C("n_chapters", "INTEGER", "Chapters in this edition.", nullable=False),
    C("n_verses", "INTEGER", "Verses in this edition.", nullable=False),
    C("n_tokens", "INTEGER", "Words in this edition.", nullable=False),
), ("id",))

VERSE_HE = Table(
    "verse", "node",
    "One verse. Verses and sentences are INDEPENDENT hierarchies over the same "
    "tokens: a sentence may span verses and a verse may be split across sentences.", (
        C("id", "VARCHAR", "Verse id, e.g. wlc:RUT.1.1. Citable.", nullable=False),
        C("book_id", "VARCHAR", "Book.", ref="book", label="IN_BOOK", nullable=False),
        C("chapter", "INTEGER", "Chapter number.", nullable=False),
        C("verse", "INTEGER", "Verse number.", nullable=False),
        C("ord", "INTEGER", "Global verse order, 1-based.", nullable=False),
        C("first_token", "VARCHAR", "First token (surface order).", ref="token",
          label="FIRST_TOKEN", nullable=False),
        C("last_token", "VARCHAR", "Last token (surface order).", ref="token",
          label="LAST_TOKEN", nullable=False),
        C("n_tokens", "INTEGER", "Words in the verse.", nullable=False),
        C("text", "VARCHAR", "The verse's Hebrew/Aramaic text with punctuation.", WLC_TXT,
          nullable=False),
    ), ("id",))

SENTENCE_HE = Table(
    "sentence", "node",
    "One sentence as MACULA's syntax trees divide the text. Ids are build-local: "
    "do not cite them.", (
        C("id", "VARCHAR", "Sentence id, wlc:s:<leftmost token>. Not citable.", nullable=False),
        C("book_id", "VARCHAR", "Book.", ref="book", label="IN_BOOK", nullable=False),
        C("ord", "INTEGER", "Global sentence order, 1-based.", nullable=False),
        C("root_wg", "VARCHAR", "Root word group; NULL when the root is a lone word.",
          ref="wg", label="ROOT"),
        C("first_token", "VARCHAR", "First token (surface order).", ref="token",
          label="FIRST_TOKEN", nullable=False),
        C("last_token", "VARCHAR", "Last token (surface order).", ref="token",
          label="LAST_TOKEN", nullable=False),
        C("n_tokens", "INTEGER", "Words in the sentence.", nullable=False),
        C("text", "VARCHAR", "The sentence's Hebrew/Aramaic text with punctuation.", WLC_TXT,
          nullable=False),
    ), ("id",))

WG_HE = Table(
    "wg", "node",
    "A word group (syntactic constituent) in MACULA's trees. Ids are build-local: "
    "do not cite them; cite the tokens a group covers.", (
        C("id", "VARCHAR", "Word-group id, wlc:wg:<leftmost token>.<depth>. Not citable.",
          nullable=False),
        C("sentence_id", "VARCHAR", "Sentence.", ref="sentence", label="IN_SENTENCE",
          nullable=False),
        C("parent_wg", "VARCHAR", "Parent word group; NULL for a sentence root.", ref="wg",
          label="CHILD_OF"),
        C("depth", "INTEGER", "0 for the sentence root.", nullable=False),
        C("child_ord", "INTEGER", "Position among the parent's children, 1-based.",
          nullable=False),
        C("tree_ord", "INTEGER", "Preorder position among word groups in the sentence.",
          nullable=False),
        C("class", "VARCHAR", "Constituent class: cl (clause), np, vp, pp, ...",
          MC_HE, enum=True),
        C("rule", "VARCHAR", "MACULA phrase-structure rule.", MC_HE),
        C("role", "VARCHAR", "Role in the parent clause.", MC_HE, enum=True),
        C("articular", "VARCHAR", "'true' when the group is articular.", MC_HE, enum=True),
        C("head", "BOOLEAN", "True when MACULA marks this group as the head.", MC_HE,
          nullable=True, enum=True),
        C("clause_type", "VARCHAR", "Clause type where MACULA states one.", MC_HE, enum=True),
        C("first_token", "VARCHAR", "Leftmost covered token (surface order).", ref="token",
          label="FIRST_TOKEN", nullable=False),
        C("last_token", "VARCHAR", "Rightmost covered token (surface order).", ref="token",
          label="LAST_TOKEN", nullable=False),
        C("n_tokens", "INTEGER", "Tokens the group dominates.", nullable=False),
        C("contiguous", "BOOLEAN", "False when the group's tokens are not adjacent in the text.",
          nullable=False),
    ), ("id",))

TOKEN_HE = Table("token", "node", "One morph of the WLC, with MACULA's annotations.", (
    C("id", "VARCHAR", "Token id, wlc:<xml:id>, e.g. wlc:o080010010011. Citable.",
      nullable=False),
    C("xml_id", "VARCHAR", "MACULA's xml:id.", MC_HE, nullable=False),
    C("ref", "VARCHAR", "MACULA ref, BOOK C:V!W, e.g. RUT 1:1!1.", MC_HE, nullable=False),
    C("book_id", "VARCHAR", "Book.", ref="book", label="IN_BOOK", nullable=False),
    C("verse_id", "VARCHAR", "Verse.", ref="verse", label="IN_VERSE", nullable=False),
    C("sentence_id", "VARCHAR", "Sentence.", ref="sentence", label="IN_SENTENCE",
      nullable=False),
    C("parent_wg", "VARCHAR", "Parent word group in the tree; NULL for a lone-word sentence.",
      ref="wg", label="CHILD_OF", nullable=True),
    C("lemma_id", "VARCHAR", "Lemma node. NULL when the token has no lemma.", ref="lemma",
      label="HAS_LEMMA", nullable=True),
    C("next_id", "VARCHAR", "Next token in the same book (surface order).", ref="token",
      label="NEXT", nullable=True),
    C("ord", "INTEGER", "Global surface order, 1-based.", nullable=False),
    C("chapter", "INTEGER", "Chapter.", nullable=False),
    C("verse", "INTEGER", "Verse.", nullable=False),
    C("word", "INTEGER", "Word number within the verse, 1-based.", nullable=False),
    C("morph_no", "INTEGER", "Morph number within the word, 1-based.", nullable=False),
    C("depth", "INTEGER", "Depth in the syntax tree (parent's depth + 1).", nullable=False),
    C("child_ord", "INTEGER", "Position among the parent's children, 1-based.",
      nullable=False),
    C("tree_ord", "INTEGER", "Position in tree (constituent) order within the sentence.",
      nullable=False),
    C("surface", "VARCHAR", "The word as printed, NFC.", WLC_TXT, nullable=False),
    C("after", "VARCHAR", "What follows the word: a space, or punctuation (then a space).",
      WLC_TXT, nullable=False, enum=True),
    C("normalized", "VARCHAR", "Normalised surface form (NFC).", WLC_TXT, nullable=False),
    C("surface_key", "VARCHAR", "otg_key(surface): point-free lookup key.", WLC_TXT,
      nullable=False),
    C("lemma", "VARCHAR", "Dictionary form, NFC. NULL when upstream gives none.", MC_HE,
      nullable=True),
    C("lemma_key", "VARCHAR", "otg_key(lemma). NULL when lemma is NULL.", MC_HE, nullable=True),
    C("strong", "VARCHAR", "Strong's number, kept raw, including a suffix.", MC_HE,
      nullable=True),
    C("morph", "VARCHAR", "MACULA morphology code.", MC_HE, nullable=False),
    C("pos", "VARCHAR", "Part of speech.", MC_HE, nullable=False, enum=True),
    C("lang", "VARCHAR", "H (Hebrew) or A (Aramaic).", MC_HE, nullable=False, enum=True),
    C("type", "VARCHAR", "Sub-type, where MACULA states one.", MC_HE, nullable=True, enum=True),
    C("person", "VARCHAR", "first | second | third.", MC_HE, nullable=True, enum=True),
    C("number", "VARCHAR", "singular | plural | dual.", MC_HE, nullable=True, enum=True),
    C("gender", "VARCHAR", "masculine | feminine | common.", MC_HE, nullable=True, enum=True),
    C("stem", "VARCHAR", "Verb stem (binyan), where MACULA states one.", MC_HE,
      nullable=True, enum=True),
    C("state", "VARCHAR", "absolute | construct, where MACULA states one.", MC_HE,
      nullable=True, enum=True),
    C("class", "VARCHAR", "Word class, where MACULA states one.", MC_HE, nullable=True,
      enum=True),
    C("conjugation", "VARCHAR", "Conjugation, where MACULA states one.", MC_HE,
      nullable=True, enum=True),
    C("role", "VARCHAR", "The word's own role when it is a direct clause constituent. "
      "NULL when the role belongs to a group above it.", MC_HE, nullable=True, enum=True),
    C("gloss", "VARCHAR", "Cherith contextual gloss (CC BY 4.0).", CHERITH_HE, nullable=True),
    C("english", "VARCHAR", "Cherith English gloss (CC BY 4.0).", CHERITH_HE, nullable=True),
    C("english_terms", "VARCHAR[]", "Search stems of the Cherith gloss (gbg/english.py). "
      "NULL when there is no gloss.", CHERITH_HE, nullable=True),
    C("english_negated", "BOOLEAN", "True when the gloss negates its content.", CHERITH_HE,
      nullable=True),
    C("greek", "VARCHAR", "Septuagint equivalent of this morph.", LXX_EQ, nullable=True),
    C("greek_strong", "VARCHAR", "Strong's number of the Septuagint equivalent.", LXX_EQ,
      nullable=True),
), ("id",))

LEMMA_HE = Table("lemma", "node", "One dictionary form. Shared across corpora by NFC string.", (
    C("id", "VARCHAR", "Lemma id, lemma:<NFC lemma>. Citable.", nullable=False),
    C("lemma", "VARCHAR", "The lemma, NFC.", MC_HE, nullable=False),
    C("key", "VARCHAR", "otg_key(lemma). Several lemmas can share a key.", MC_HE,
      nullable=False),
    C("n_tokens", "INTEGER", "Occurrences in this edition.", nullable=False),
    C("strongs", "VARCHAR[]", "Distinct Strong's numbers its tokens carry (sorted).", MC_HE,
      nullable=False),
), ("id",))

REFERS_TO_HE = Table(
    "refers_to", "edge",
    "Coreference: the word (usually a pronoun) refers to the target word. From "
    "MACULA's referent column. Chains can cycle: guard recursive queries.", (
        C("src", "VARCHAR", "Referring token.", ref="token", label="REFERS_TO", nullable=False),
        C("dst", "VARCHAR", "Referent token; NULL when implicit.", ref="token",
          label="REFERS_TO"),
        C("implicit", "BOOLEAN", "True for an unexpressed participant (dst is NULL).",
          nullable=False),
        C("ord", "INTEGER", "Position in the upstream list.", nullable=False),
        *EDGE_COLS,
    ), ("src", "ord"))

HAS_SUBJECT_HE = Table(
    "has_subject", "edge",
    "Coreference-resolved subject of a verb, from MACULA's subjref column. It is not "
    "the syntactic subject, and its target may lie in another verse. For an expressed "
    "subject use the tree (a sibling constituent with role = 's') and, for pronouns, "
    "refers_to.", (
        C("src", "VARCHAR", "Verb token.", ref="token", label="HAS_SUBJECT", nullable=False),
        C("dst", "VARCHAR", "Subject referent token; NULL when implicit.", ref="token",
          label="HAS_SUBJECT"),
        C("implicit", "BOOLEAN", "True for an unexpressed participant (dst is NULL).",
          nullable=False),
        C("ord", "INTEGER", "Position in the upstream list.", nullable=False),
        *EDGE_COLS,
    ), ("src", "ord"))

FRAME_ARG_HE = Table(
    "frame_arg", "edge",
    "Semantic-frame argument of a predicate (usually a verb), from MACULA's frame "
    "column. A0 = agent/causer, A1 = patient/theme, A2 / AA2 = further arguments.", (
        C("src", "VARCHAR", "Predicate token.", ref="token", label="FRAME_ARG", nullable=False),
        C("dst", "VARCHAR", "Argument token; NULL when implicit.", ref="token",
          label="FRAME_ARG"),
        C("arg_role", "VARCHAR", "A0 | A1 | A2 | AA2.", MC_HE, nullable=False, enum=True),
        C("implicit", "BOOLEAN", "True for an unexpressed participant (dst is NULL).",
          nullable=False),
        C("ord", "INTEGER", "Position in the upstream frame.", nullable=False),
        *EDGE_COLS,
    ), ("src", "ord"))

LEMMA_PROXIMITY_HE = Table(
    "lemma_proximity", "edge",
    "Semantic proximity between two lemmas, from MACULA Hebrew Clear synonyms "
    "(sources/Clear/synonyms/Proximity.tsv). The file is keyed by Strong's number "
    "and mapped here to every lemma that carries that number. LOWER distance = "
    "CLOSER. Each pair is listed once, in upstream's direction: treat the relation "
    "as undirected and query both columns. Pairs whose numbers no lemma in this "
    "edition carries are counted in the manifest, not loaded.", (
        C("src", "VARCHAR", "Lemma (upstream StrongNumberX1).", ref="lemma",
          label="PROXIMATE_TO", nullable=False),
        C("dst", "VARCHAR", "Lemma (upstream StrongNumberX2).", ref="lemma",
          label="PROXIMATE_TO", nullable=False),
        C("src_strong", "VARCHAR", "Upstream Strong's number of src, e.g. H430.",
          SYN, nullable=False),
        C("dst_strong", "VARCHAR", "Upstream Strong's number of dst.", SYN, nullable=False),
        C("distance", "DOUBLE", "Upstream distance in [0, 1]; lower is closer.",
          SYN, nullable=False),
        *EDGE_COLS,
    ), ("src", "dst", "src_strong", "dst_strong"))

NAVES_TOPIC_HE = Table(
    "naves_topic", "node",
    "A topic or subtopic of Nave's Topical Bible (1896): human curation that finds "
    "passages about a subject whatever their wording. Subtopics nest under their "
    "subject (GOD > KNOWLEDGE OF). Keyed to the KJV: a reference can point at a verse "
    "whose WLC wording lacks the point.", (
        C("id", "VARCHAR", "Topic id: topic:naves:<subject slug>, or .../<line> for a "
          "subtopic (its line in the upstream entry).", nullable=False),
        C("title", "VARCHAR", "The subject, or the subtopic's own words.", "naves",
          nullable=False),
        C("parent_id", "VARCHAR", "The enclosing topic; NULL for a subject.", ref="naves_topic",
          label="SUBTOPIC_OF"),
        C("depth", "INTEGER", "0 for a subject, 1.. for nested subtopics.", nullable=False),
        C("path", "VARCHAR", "Titles from the subject down, joined by ' > '. Search this.",
          "naves", nullable=False),
        C("n_verses", "INTEGER", "Verses of this edition the topic itself cites (not its "
          "subtopics).", nullable=False),
    ), ("id",))

NAVES_TOPIC_VERSE_HE = Table(
    "naves_topic_verse", "edge",
    "A verse Nave's cites under a topic. Only references this edition contains; "
    "absent and malformed references are counted in the manifest.", (
        C("src", "VARCHAR", "Topic.", ref="naves_topic", label="CITES", nullable=False),
        C("dst", "VARCHAR", "Verse.", ref="verse", label="CITES", nullable=False),
        C("ord", "INTEGER", "Position of the reference in the upstream line.", nullable=False),
        C("ref", "VARCHAR", "The reference as upstream wrote it (book carried over).",
          "naves", nullable=False),
        *EDGE_COLS,
    ), ("src", "ord", "dst"))

OPENBIBLE_TOPIC_HE = Table(
    "openbible_topic", "node",
    "A topic of OpenBible.info's topical Bible: flat, built from readers' votes on "
    "which passages answer a search. Broad and noisy -- weigh each verse by its votes.", (
        C("id", "VARCHAR", "Topic id: topic:openbible:<title slug>.", nullable=False),
        C("title", "VARCHAR", "The topic as searched, e.g. 'knowledge of god'.",
          "openbible", nullable=False),
        C("n_verses", "INTEGER", "Verses of this edition linked to the topic.",
          nullable=False),
    ), ("id",))

OPENBIBLE_TOPIC_VERSE_HE = Table(
    "openbible_topic_verse", "edge",
    "A verse linked to an OpenBible topic, with its vote score. A range is expanded to "
    "its verses, each carrying the range's score.", (
        C("src", "VARCHAR", "Topic.", ref="openbible_topic", label="CITES", nullable=False),
        C("dst", "VARCHAR", "Verse.", ref="verse", label="CITES", nullable=False),
        C("ord", "INTEGER", "Position of the range among the topic's upstream rows.",
          nullable=False),
        C("ref", "VARCHAR", "The OSIS range as upstream wrote it.", "openbible",
          nullable=False),
        C("votes", "INTEGER", "Upstream quality score (share of readers' votes); higher is "
          "better supported.", "openbible", nullable=False),
        *EDGE_COLS,
    ), ("src", "ord", "dst"))

DOMINANCE_HE = Table(
    "dominance", "index",
    "Transitive closure of the tree: every word group and every token it dominates. "
    "Turns tree questions into plain joins.", (
        C("wg_id", "VARCHAR", "Dominating word group.", ref="wg", label="DOMINATES",
          nullable=False),
        C("token_id", "VARCHAR", "Dominated token.", ref="token", label="DOMINATES",
          nullable=False),
        C("dist", "INTEGER", "Levels between them (1 = parent).", nullable=False),
    ), ("wg_id", "token_id"))

VARIANT_UNIT_HE = Table(
    "variant_unit", "node",
    "One variation unit of the OSHB Ketiv-Qere apparatus: the WLC Qere base reading "
    "aligned to the tokens it spans, with the Ketiv reading recorded alongside it. "
    "Ids are deterministic from the verse and unit order.", (
        C("id", "VARCHAR", "Variation-unit id, e.g. wlc:vu:RUT.1.8.1 "
          "(wlc:vu:<USFM>.<ch>.<v>.<ord>, ord 1-based within verse). Citable.",
          nullable=False),
        C("edition", "VARCHAR", "Edition whose tokens the unit is aligned to (wlc).",
          nullable=False),
        C("verse_id", "VARCHAR", "Verse containing the unit's anchor token.",
          ref="verse", label="IN_VERSE", nullable=False),
        C("start_token_id", "VARCHAR", "First WLC token of the base reading (or the "
          "adjacent anchor token for a Ketiv with no Qere).", ref="token",
          label="STARTS_AT", nullable=False),
        C("end_token_id", "VARCHAR", "Last WLC token of the base reading; NULL for a "
          "Ketiv with no Qere anchored before or after its token.", ref="token",
          label="ENDS_AT"),
        C("anchor_pos", "VARCHAR", "Where the unit sits relative to its token anchor: "
          "at | before | after.", nullable=False, enum=True),
        C("unit_type", "VARCHAR", "Kind of Ketiv-Qere unit: ketiv_qere.",
          OSHB_KQ, nullable=False, enum=True),
        C("base_text", "VARCHAR", "The WLC Qere base reading as printed in the OSHB "
          "apparatus (NFC); empty for Ketiv velo Qere.", OSHB_KQ, nullable=False),
        C("source_dataset", "VARCHAR", "Upstream dataset name (oshb-morphhb).",
          OSHB_KQ, nullable=False, enum=True),
        C("license", "VARCHAR", "License of the apparatus data (CC-BY-4.0).", OSHB_KQ,
          nullable=False, enum=True),
    ), ("id",))

VARIANT_READING_HE = Table(
    "variant_reading", "node",
    "One reading of a Ketiv-Qere variation unit. Reading order 1 is the WLC Qere "
    "base reading; reading order 2 is the Ketiv reading. Lemma, morphology and syntax "
    "impact flags mark what the reading changes relative to the base.", (
        C("id", "VARCHAR", "Reading id, e.g. wlc:vr:RUT.1.8.1.2 "
          "(wlc:vr:<USFM>.<ch>.<v>.<unit_ord>.<reading_ord>). Citable.",
          nullable=False),
        C("unit_id", "VARCHAR", "Variation unit.", ref="variant_unit", label="IN_UNIT",
          nullable=False),
        C("reading_ord", "INTEGER", "Position among the unit's readings, 1-based "
          "(1 = Qere base, 2 = Ketiv).", nullable=False),
        C("is_base", "BOOLEAN", "True for the Qere base reading.", nullable=False),
        C("reading_text", "VARCHAR", "Reading text without apparatus markers or "
          "morpheme slashes (NFC); empty when the reading has no written word.",
          OSHB_KQ, nullable=False),
        C("normalized_text", "VARCHAR", "NFC/whitespace-normalised reading text.",
          OSHB_KQ, nullable=False),
        C("lemma_impact", "BOOLEAN", "True when the reading differs from the base in "
          "its lemma-level word keys.", nullable=False),
        C("morph_impact", "BOOLEAN", "True when the reading's word forms differ from "
          "the base's word forms.", nullable=False),
        C("syntax_impact_flag", "BOOLEAN", "True when the base span touches syntax or "
          "participant data: token.role, dominance+wg.role (s, v, o, io, o2), "
          "frame_arg, refers_to or has_subject.", nullable=False),
    ), ("id",))

VARIANT_WITNESS_HE = Table(
    "variant_witness", "index",
    "A Masoretic note supporting a Ketiv-Qere reading. The witnesses are the OSHB "
    "Qere and Ketiv notes themselves, not manuscript collations.", (
        C("reading_id", "VARCHAR", "Variant reading attested by this witness.",
          ref="variant_reading", label="ATTESTS", nullable=False),
        C("witness_id", "VARCHAR", "Witness id: oshb-morphhb:Qere or "
          "oshb-morphhb:Ketiv.", OSHB_KQ, nullable=False),
        C("witness_kind", "VARCHAR", "Kind of witness; always masoretic_note.",
          OSHB_KQ, nullable=False, enum=True),
        C("siglum", "VARCHAR", "Masoretic note siglum as given: Qere or Ketiv.",
          OSHB_KQ, nullable=False, enum=True),
        C("date_range", "VARCHAR", "Date range where the source states one; NULL for "
          "these notes.", OSHB_KQ),
        C("support_type", "VARCHAR", "How the note supports the reading: "
          "direct | margin | bracketed.", OSHB_KQ, nullable=False, enum=True),
    ), ("reading_id", "witness_id"))

APPARATUS_PAGE_HE = Table(
    "apparatus_page", "index",
    "Public-domain page pointers from Kittel's Biblia Hebraica (2nd ed., 1909): "
    "each row maps one verse of this edition to a PDF page in the scanned volume.", (
        C("work_key", "VARCHAR", "Work key of the Kittel BHK 1909 volume, e.g. "
          "kittel_bhk_1909_vol2.", BHK_PAGES, nullable=False, enum=True),
        C("verse_id", "VARCHAR", "Verse on this page.", ref="verse", label="ON_PAGE",
          nullable=False),
        C("page_num", "INTEGER", "PDF page number in the public-domain Kittel BHK "
          "1909 scan.", BHK_PAGES, nullable=False),
        C("title", "VARCHAR", "Title of the volume, e.g. Biblia Hebraica, Vol. II "
          "(Kittel, 1909).", BHK_PAGES, nullable=False),
        C("source_url", "VARCHAR", "Public-domain scan URL.", BHK_PAGES),
        C("license", "VARCHAR", "License of the page index "
          "(LicenseRef-PublicDomain).", BHK_PAGES, nullable=False, enum=True),
    ), ("work_key", "verse_id", "page_num"))

BOOK_LXX = Table("book", "node", "The books of the Brenton Greek Septuagint (LXX).", (
    C("id", "VARCHAR", "Book id, e.g. lxx:RUT.", nullable=False),
    C("code", "VARCHAR", "USFM code, e.g. RUT.", nullable=False),
    C("num", "INTEGER", "MACULA book number (GEN=1 .. MAL=39; TOB=67 .. PSS=85).",
      nullable=False),
    C("name", "VARCHAR", "English name.", nullable=False),
    C("sbl", "VARCHAR", "SBL Handbook abbreviation, e.g. Ruth.", nullable=False),
    C("ord", "INTEGER", "Canonical order, 1-based.", nullable=False),
    C("n_chapters", "INTEGER", "Chapters in this edition.", nullable=False),
    C("n_verses", "INTEGER", "Verses in this edition.", nullable=False),
    C("n_tokens", "INTEGER", "Words in this edition.", nullable=False),
), ("id",))

VERSE_LXX = Table(
    "verse", "node",
    "One verse of the Brenton LXX. Tier 1 has no sentence or syntax trees; "
    "verses and tokens are the only text hierarchy.", (
        C("id", "VARCHAR", "Verse id, e.g. lxx:RUT.1.1. Citable.", nullable=False),
        C("book_id", "VARCHAR", "Book.", ref="book", label="IN_BOOK", nullable=False),
        C("chapter", "INTEGER", "Chapter number.", nullable=False),
        C("verse", "INTEGER", "Verse number.", nullable=False),
        C("ord", "INTEGER", "Global verse order, 1-based.", nullable=False),
        C("first_token", "VARCHAR", "First token (surface order).", ref="token",
          label="FIRST_TOKEN", nullable=False),
        C("last_token", "VARCHAR", "Last token (surface order).", ref="token",
          label="LAST_TOKEN", nullable=False),
        C("n_tokens", "INTEGER", "Words in the verse.", nullable=False),
        C("text", "VARCHAR", "The verse's Greek text with punctuation.", LXX_TXT,
          nullable=False),
    ), ("id",))

TOKEN_LXX = Table(
    "token", "node",
    "One word of the Brenton LXX, with its punctuation and normalised lookup key. "
    "Tier 1 has no morphology, lemma, Strong's number, gloss or syntax annotation.", (
        C("id", "VARCHAR", "Token id, lxx:<USFM>.<ch>.<v>.w<word>, e.g. "
          "lxx:RUT.1.1.w1. Citable.", nullable=False),
        C("ref", "VARCHAR", "Book C:V!W, e.g. RUT 1:1!1.", LXX_TXT, nullable=False),
        C("book_id", "VARCHAR", "Book.", ref="book", label="IN_BOOK", nullable=False),
        C("verse_id", "VARCHAR", "Verse.", ref="verse", label="IN_VERSE", nullable=False),
        C("next_id", "VARCHAR", "Next token in the same book (surface order); NULL for "
          "the book's last token.", ref="token", label="NEXT"),
        C("ord", "INTEGER", "Global surface order, 1-based.", nullable=False),
        C("chapter", "INTEGER", "Chapter.", nullable=False),
        C("verse", "INTEGER", "Verse.", nullable=False),
        C("word", "INTEGER", "Word number within the verse, 1-based.", nullable=False),
        C("surface", "VARCHAR", "The word as printed, NFC, without punctuation.", LXX_TXT,
          nullable=False),
        C("after", "VARCHAR", "What follows the word: a space, or punctuation.", LXX_TXT,
          nullable=False, enum=True),
        C("normalized", "VARCHAR", "Normalised surface form (NFC).", LXX_TXT,
          nullable=False),
        C("surface_key", "VARCHAR", "gbg_key(surface): accent/case-free lookup key.",
          nullable=False),
        C("lemma", "VARCHAR", "Dictionary form; NULL in Tier 1 (no LXX lemma layer).",
          LXX_TXT, nullable=True),
        C("lemma_key", "VARCHAR", "gbg_key(lemma); NULL when lemma is NULL."),
        C("lemma_id", "VARCHAR", "Lemma node; NULL when lemma is NULL.", ref="lemma",
          label="HAS_LEMMA", nullable=True),
        C("morph", "VARCHAR", "Morphology code; NULL in Tier 1.", LXX_TXT, nullable=True),
    ), ("id",))

LEMMA_LXX = Table("lemma", "node",
                  "One dictionary form. Empty in Tier 1; present so the shared schema and "
                  "future LXX lemma data have the same shape as the NT and OT.", (
                      C("id", "VARCHAR", "Lemma id, lemma:<NFC lemma>. Citable.",
                        nullable=False),
                      C("lemma", "VARCHAR", "The lemma, NFC.", LXX_TXT, nullable=False),
                      C("key", "VARCHAR", "gbg_key(lemma). Several lemmas can share a key.",
                        nullable=False),
                      C("n_tokens", "INTEGER", "Occurrences in this edition.",
                        nullable=False),
                      C("strongs", "VARCHAR[]", "Distinct Strong's numbers its tokens "
                        "carry (sorted).", nullable=False),
                  ), ("id",))

VARIANT_UNIT_LXX = Table(
    "variant_unit", "node",
    "A variation unit of the LXX apparatus. Empty in Tier 1; the table keeps the shared "
    "critical-apparatus shape for later Swete/Brenton comparison units.", (
        C("id", "VARCHAR", "Variation-unit id, lxx:vu:<USFM>.<ch>.<v>.<ord>. Citable.",
          nullable=False),
        C("edition", "VARCHAR", "Edition whose tokens the unit is aligned to (lxx).",
          nullable=False),
        C("verse_id", "VARCHAR", "Verse containing the unit's start token.", ref="verse",
          label="IN_VERSE", nullable=False),
        C("start_token_id", "VARCHAR", "First LXX token of the base reading.", ref="token",
          label="STARTS_AT", nullable=False),
        C("end_token_id", "VARCHAR", "Last LXX token of the base reading.", ref="token",
          label="ENDS_AT"),
        C("anchor_pos", "VARCHAR", "at | before | after.", nullable=False, enum=True),
        C("unit_type", "VARCHAR", "Kind of difference between base and variant readings.",
          LXX_TXT, nullable=False, enum=True),
        C("base_text", "VARCHAR", "The base reading as printed (NFC).", LXX_TXT,
          nullable=False),
        C("source_dataset", "VARCHAR", "Upstream dataset name.", LXX_TXT,
          nullable=False, enum=True),
        C("license", "VARCHAR", "License of the apparatus data.", LXX_TXT,
          nullable=False, enum=True),
    ), ("id",))

VARIANT_READING_LXX = Table(
    "variant_reading", "node",
    "One reading of an LXX variation unit. Empty in Tier 1.", (
        C("id", "VARCHAR", "Reading id, lxx:vr:<USFM>.<ch>.<v>.<unit_ord>.<reading_ord>. "
          "Citable.", nullable=False),
        C("unit_id", "VARCHAR", "Variation unit.", ref="variant_unit", label="IN_UNIT",
          nullable=False),
        C("reading_ord", "INTEGER", "Position among the unit's readings, 1-based.",
          nullable=False),
        C("is_base", "BOOLEAN", "True for the base reading.", nullable=False),
        C("reading_text", "VARCHAR", "Reading text without apparatus markers (NFC).",
          LXX_TXT, nullable=False),
        C("normalized_text", "VARCHAR", "NFC/whitespace-normalised reading text.", LXX_TXT,
          nullable=False),
        C("lemma_impact", "BOOLEAN", "True when the reading differs from the base in "
          "lemma-level word keys.", nullable=False),
        C("morph_impact", "BOOLEAN", "True when the reading's word forms differ from "
          "the base's word forms.", nullable=False),
        C("syntax_impact_flag", "BOOLEAN", "True when the base span touches syntax or "
          "participant data.", nullable=False),
    ), ("id",))

VARIANT_WITNESS_LXX = Table(
    "variant_witness", "index",
    "An edition supporting an LXX variant reading. Empty in Tier 1; witnesses would be "
    "printed editions, never manuscript collations.", (
        C("reading_id", "VARCHAR", "Variant reading attested by this witness.",
          ref="variant_reading", label="ATTESTS", nullable=False),
        C("witness_id", "VARCHAR", "Witness id.", LXX_TXT, nullable=False),
        C("witness_kind", "VARCHAR", "Kind of witness; always edition.", LXX_TXT,
          nullable=False, enum=True),
        C("siglum", "VARCHAR", "Edition siglum as printed.", LXX_TXT, nullable=False,
          enum=True),
        C("date_range", "VARCHAR", "Date range where the source states one.", LXX_TXT),
        C("support_type", "VARCHAR", "How the edition supports the reading: "
          "direct | margin | bracketed.", LXX_TXT, nullable=False, enum=True),
    ), ("reading_id", "witness_id"))

APPARATUS_PAGE_LXX = Table(
    "apparatus_page", "index",
    "Public-domain page pointers from Swete (1887-1894) and pre-1931 Brooke-McLean: "
    "each row maps one verse of this edition to a PDF page in a scanned volume.", (
        C("work_key", "VARCHAR", "Work key of the volume, e.g. swete_1887_vol1.",
          LXX_PAGES, nullable=False, enum=True),
        C("verse_id", "VARCHAR", "Verse on this page.", ref="verse", label="ON_PAGE",
          nullable=False),
        C("page_num", "INTEGER", "PDF page number in the public-domain scan.", LXX_PAGES,
          nullable=False),
        C("title", "VARCHAR", "Title of the volume.", LXX_PAGES, nullable=False),
        C("source_url", "VARCHAR", "Public-domain scan URL.", LXX_PAGES),
        C("license", "VARCHAR", "License of the page index "
          "(LicenseRef-PublicDomain).", LXX_PAGES, nullable=False, enum=True),
    ), ("work_key", "verse_id", "page_num"))

TABLES_LXX: tuple[Table, ...] = (
    BOOK_LXX, VERSE_LXX, TOKEN_LXX, LEMMA_LXX,
    VARIANT_UNIT_LXX, VARIANT_READING_LXX, VARIANT_WITNESS_LXX, APPARATUS_PAGE_LXX,
)


TABLES_HE: tuple[Table, ...] = (
    BOOK_HE, VERSE_HE, SENTENCE_HE, WG_HE, TOKEN_HE, LEMMA_HE, REFERS_TO_HE,
    HAS_SUBJECT_HE, FRAME_ARG_HE, LEMMA_PROXIMITY_HE, NAVES_TOPIC_HE,
    NAVES_TOPIC_VERSE_HE, OPENBIBLE_TOPIC_HE, OPENBIBLE_TOPIC_VERSE_HE, DOMINANCE_HE,
    VARIANT_UNIT_HE, VARIANT_READING_HE, VARIANT_WITNESS_HE, APPARATUS_PAGE_HE,
)


def tables(edition: Edition = SBLGNT) -> tuple[Table, ...]:
    if edition.name == "wlc":
        return TABLES_HE
    if edition.name == "lxx":
        return TABLES_LXX
    return TABLES_GR


def by_name(edition: Edition = SBLGNT) -> dict[str, Table]:
    return {t.name: t for t in tables(edition)}


#: SBLGNT aliases. Callers that do not pass an edition keep the Greek graph.
TABLES: tuple[Table, ...] = tables(SBLGNT)
BY_NAME: dict[str, Table] = by_name(SBLGNT)


def ddl(table: Table) -> str:
    cols = ",\n  ".join(
        f'"{c.name}" {c.type}' + ("" if c.nullable else " NOT NULL") for c in table.columns)
    pk = f",\n  PRIMARY KEY ({', '.join(table.pk)})" if table.kind == "node" else ""
    return f'CREATE TABLE "{table.name}" (\n  {cols}{pk}\n)'


def fk_edges(edition: Edition = SBLGNT) -> list[tuple[Table, Column]]:
    """Every foreign-key relation, as (table, column)."""
    return [(t, c) for t in tables(edition) for c in t.refs if t.kind == "node"]


def edge_view_sql(edition: Edition = SBLGNT) -> str:
    """``edge(src, dst, label, tier, src_table, dst_table)``: every relation in one view.

    Foreign keys are upstream data by construction; edge tables carry their
    own tier. Implicit participants (NULL dst) are left out -- a view of
    connections has no edge to nowhere.
    """
    parts = []
    for t, c in fk_edges(edition):
        parts.append(f"SELECT id AS src, \"{c.name}\" AS dst, '{c.label}' AS label, "
                     f"'data' AS tier, '{t.name}' AS src_table, '{c.ref}' AS dst_table "
                     f"FROM \"{t.name}\" WHERE \"{c.name}\" IS NOT NULL")
    for t in tables(edition):
        if t.kind == "edge":
            src, dst = t.column("src"), t.column("dst")
            parts.append(f"SELECT src, dst, '{dst.label}' AS label, tier, "
                         f"'{src.ref}' AS src_table, '{dst.ref}' AS dst_table "
                         f"FROM \"{t.name}\" WHERE dst IS NOT NULL")
    return "CREATE VIEW edge AS\n" + "\nUNION ALL\n".join(parts)


def components(edition: Edition = SBLGNT) -> set[str]:
    return {c.component for t in tables(edition) for c in t.columns}
