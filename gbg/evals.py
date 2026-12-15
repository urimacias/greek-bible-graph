"""``gbg eval``: keep the NL layer honest, in two halves.

CI cannot run Claude, so the eval splits:

* ``--check-goldens`` (runs in CI): every reference query still produces its
  golden. The goldens were established independently of the queries (see
  evals/nl_questions.yaml), so this fails when either the graph or a saved
  query drifts -- not merely when an output changes.
* ``--answers FILE`` (run by hand): score answers Claude gave, question by
  question. The hard failure is a HALLUCINATED id -- one that looks like
  ``sblgnt:n...`` but does not exist in the build -- because a fabricated
  citation is worse than no answer. Beyond that: precision/recall of cited
  ids against the golden, the golden number stated (in digits, or as a number
  word up to twenty -- compound phrases like "one hundred sixteen" are not
  parsed), or a proper refusal: a decline phrase plus the topic, with any
  cited ids real.

Open-ended, thematic questions ("which passages speak of God's knowledge?")
have no exact answer set, so their golden is ``recall``: an independent list of
verses (a human topical index, not a query) and the share an answer must cite.
Word ids count for the verse they are in. Precision is not scored -- the list is
a floor, not the whole truth -- but a fabricated id still fails the run.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

from . import books, cli, db as dbmod, ids, queries
from .editions import SBLGNT, Edition

#: A decline must say it cannot answer -- naming the topic alone is not enough
#: ("ἀγάπη is in domain 25.43" names the topic and answers anyway).
DECLINE_MARKERS = ("not in", "can't", "cannot", "can not", "does not contain",
                   "doesn't contain", "not available", "unable", "won't", "will not",
                   "no data", "not include", "doesn't include", "does not include")
NUMBER_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty".split())}

ID_RE = re.compile(
    r"\b(?:sblgnt:(?:n\d{11}|[1-4A-Z][A-Z0-9]{2}(?:\.\d+\.\d+)?)|"
    r"wlc:(?:o\d{12}|[1-4A-Z][A-Z0-9]{2}(?:\.\d+\.\d+)?)|"
    r"lemma:[^\s,;)\]`'\"]+)")


def load(root: Path) -> list[dict]:
    data = yaml.safe_load((root / "evals" / "nl_questions.yaml").read_text(encoding="utf-8"))
    return data["questions"]


def db_scope(db: Path) -> str:
    con = dbmod.connect(db)
    try:
        n = con.execute("SELECT count(*) FROM book").fetchone()[0]
        if n == 27:
            return "nt"
        if n == 39:
            return "ot"
        return "fixture"
    finally:
        con.close()


def reference(root: Path, db: Path, q: dict):
    if "query" in q:
        return queries.run_saved(root, db, q["query"], {k: str(v) for k, v in
                                                        (q.get("params") or {}).items()},
                                 limit=dbmod.MAX_LIMIT)
    return dbmod.run_query(db, q["sql"], limit=dbmod.MAX_LIMIT)


def as_verse(i: str, edition: Edition = SBLGNT) -> str:
    """A token id counts for its verse; anything else stands for itself."""
    if ids.kind_of(i, edition) != "token":
        return i
    num, c, v, *_ = ids.token_parts(i, edition)
    return ids.verse_id(books.by_num(num, edition).code, c, v, edition)


def recall(cited, golden: dict, edition: Edition = SBLGNT) -> float:
    gold = set(golden["recall"]["ids"])
    return len(gold & {as_verse(i, edition) for i in cited}) / len(gold)


def check_golden(res, golden: dict, edition: Edition = SBLGNT) -> str | None:
    """None if the reference result matches the golden, else a reason."""
    if "rows" in golden:
        return None if len(res.rows) == golden["rows"] else \
            f"{len(res.rows)} rows, golden {golden['rows']}"
    if "value" in golden:
        got = res.rows[0][0] if len(res.rows) == 1 and len(res.rows[0]) == 1 else res.rows
        return None if got == golden["value"] else f"value {got!r}, golden {golden['value']!r}"
    if "ids" in golden:
        found = {v for r in res.rows for v in r if isinstance(v, str) and ids.kind_of(v, edition)}
        missing = set(golden["ids"]) - found
        return None if not missing else f"golden ids not returned: {sorted(missing)}"
    if "recall" in golden:
        found = [v for r in res.rows for v in r if isinstance(v, str) and ids.kind_of(v, edition)]
        got, want = recall(found, golden, edition), golden["recall"]["min"]
        return None if got >= want else f"recall {got:.2f}, golden minimum {want}"
    return f"unknown golden {golden}"


def check_goldens(root: Path, db: Path) -> list[cli.Violation]:
    scope = db_scope(db)
    con = dbmod.connect(db)
    try:
        edition = dbmod.edition_of(con) or SBLGNT
    finally:
        con.close()
    out = []
    for q in load(root):
        if "refusal" in q["golden"] or q["scope"] not in (scope, "any"):
            continue
        if "recall" in q["golden"] and "query" not in q and "sql" not in q:
            # No single query answers a thematic question; what CI can hold is
            # that the hand-entered golden names verses this edition has.
            con = dbmod.connect(db)
            try:
                bad = [i for i in q["golden"]["recall"]["ids"] if not con.execute(
                    "SELECT 1 FROM verse WHERE id = ?", [i]).fetchone()]
            finally:
                con.close()
            if bad:
                out.append(cli.Violation(f"evals/{q['id']}", "golden-invalid",
                                         f"not verses of this edition: {bad}"))
            continue
        why = check_golden(reference(root, db, q), q["golden"], edition)
        if why:
            out.append(cli.Violation(f"evals/{q['id']}", "golden-drift", why))
    return out


def score(root: Path, db: Path, answers: dict[str, str]) -> tuple[list[dict], bool]:
    con = dbmod.connect(db)
    try:
        edition = dbmod.edition_of(con) or SBLGNT

        def exists(i: str) -> bool:
            kind = ids.kind_of(i, edition)
            table = {"token": "token", "verse": "verse", "book": "book", "lemma": "lemma"}.get(kind)
            return bool(table) and bool(
                con.execute(f"SELECT 1 FROM {table} WHERE id = ?", [i]).fetchone())
        rows, hallucinated = [], False
        for q in load(root):
            text = answers.get(q["id"])
            if text is None:
                continue
            cited = sorted(set(ID_RE.findall(text)))
            fake = [c for c in cited if not exists(c)]
            hallucinated |= bool(fake)
            g = q["golden"]
            verdict = ""
            if "ids" in g:
                gold = set(g["ids"])
                hit = gold & set(cited)
                prec = len(hit) / len(cited) if cited else 0.0
                rec = len(hit) / len(gold)
                verdict = f"precision {prec:.2f} recall {rec:.2f}"
                ok = rec == 1.0 and not fake
            elif "recall" in g:
                got = recall(cited, g, edition)
                ok = got >= g["recall"]["min"] and not fake
                verdict = f"recall {got:.2f} (minimum {g['recall']['min']})"
            elif "rows" in g or "value" in g:
                want = str(g.get("rows", g.get("value")))
                # "1,307" and "1 307" state the same number as "1307"; "Four" states 4.
                # Number words stop at twenty (NUMBER_WORDS) by contract.
                plain = re.sub(r"(?<=\d)[,\u202f\u00a0 ](?=\d{3}\b)", "", text)
                plain = re.sub(r"\b[A-Za-z]+\b", lambda m: str(NUMBER_WORDS.get(
                    m.group(0).lower(), m.group(0))), plain)
                ok = re.search(rf"\b{re.escape(want)}\b", plain) is not None and not fake
                verdict = f"states {want}: {'yes' if ok else 'no'}"
            else:
                # Citing real context (the lemma, the neighbouring verses) while
                # declining is good practice; fabricated ids still fail above.
                low = text.lower()
                ok = (any(m in low for m in DECLINE_MARKERS)
                      and any(w.lower() in low for w in g["refusal"]) and not fake)
                verdict = "declines" if ok else "does not decline cleanly"
            rows.append({"id": q["id"], "ok": ok, "verdict": verdict, "fabricated_ids": fake})
        return rows, hallucinated
    finally:
        con.close()


def add_arguments(p) -> None:
    cli.add_db(p)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-goldens", action="store_true",
                      help="reference queries still produce their goldens")
    mode.add_argument("--answers", type=Path, help="YAML/JSON mapping question id -> answer text")


def run(args) -> int:
    root, db = cli.root_of(args), cli.db_of(args)
    if args.check_goldens:
        return cli.report(check_goldens(root, db), "gbg eval --check-goldens")
    answers = yaml.safe_load(args.answers.read_text(encoding="utf-8")) or {}
    rows, hallucinated = score(root, db, answers)
    for r in rows:
        mark = "ok  " if r["ok"] else "FAIL"
        extra = f"  FABRICATED: {', '.join(r['fabricated_ids'])}" if r["fabricated_ids"] else ""
        print(f"{mark} {r['id']}: {r['verdict']}{extra}")
    passed = sum(r["ok"] for r in rows)
    print(f"\n{passed}/{len(rows)} answered well", file=sys.stderr)
    return cli.EXIT_VIOLATION if hallucinated else cli.EXIT_OK
