"""``gbg bridge``: the cross-testament bridge database.

The bridge is a small DuckDB file built from a finished NT graph (``gbg``) and
a finished OT graph (``otg``). It reads both attached ``READ_ONLY``, writes
only its own bridge tables plus ``meta``, and replaces the output atomically.

Every id in a bridge table is a lemma id (``lemma:<NFC lemma>``), which is
citable in either edition. The bridge has no ``token``, ``verse`` or ``lemma``
table of its own, so saved queries declared ``-- edition: bridge`` must not
reference those tables.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

import duckdb

from . import cli, manifest, sources, store

#: Tables whose rows enter the deterministic build id. Grows as the bridge grows.
BRIDGE_TABLES: tuple[str, ...] = ("lxx_equivalent", "cross_language_proximity")

#: Queries that cross the testaments by MACULA Hebrew greek_strong -> NT lemma.strongs.
LXX_EQUIVALENT_SQL = """
CREATE TABLE lxx_equivalent AS
SELECT
  t.lemma_id AS hebrew_lemma,
  nl.id AS greek_lemma,
  t.greek_strong AS greek_strong,
  CAST(count(*) AS INTEGER) AS n,
  'data' AS tier,
  'macula-hebrew' AS source
FROM ot.main.token t
JOIN nt.main.lemma nl ON list_contains(nl.strongs, t.greek_strong)
WHERE t.lemma_id IS NOT NULL
  AND t.greek_strong IS NOT NULL
  AND t.greek_strong <> ''
GROUP BY t.lemma_id, nl.id, t.greek_strong
ORDER BY hebrew_lemma, greek_lemma, greek_strong
"""

UNMAPPED_SQL = """
SELECT count(DISTINCT t.greek_strong)
FROM ot.main.token t
WHERE t.greek_strong IS NOT NULL
  AND t.greek_strong <> ''
  AND t.greek_strong NOT IN (SELECT unnest(strongs) FROM nt.main.lemma)
"""

PROXIMITY_HEADER = store.PROXIMITY_HEADER


def _load_cross_language_proximity(con, path: Path) -> None:
    """Clear synonym distance for OT/NT Strong's pairs, mapped to lemmas.

    Proximity rows are synonym distance, never LXX alignment. Only cross-language
    pairs (H/A with G) are kept. OT codes keep their suffixes and leading-zero
    normalization exact; the orientation is normalized to (ot_strong, nt_strong).
    """
    with open(path, encoding="utf-8") as fh:
        header = fh.readline().rstrip("\n").split("\t")
    if header != PROXIMITY_HEADER:
        raise cli.UsageError(f"{path}: header {header}, expected {PROXIMITY_HEADER}")
    con.execute(f"""CREATE TEMP TABLE _prox AS SELECT StrongNumberX1 AS a,
        StrongNumberX2 AS b, Distance AS d FROM read_csv({_sql_str(path)},
        delim='\t', header=true, quote='',
        columns={{'StrongNumberX1': 'VARCHAR', 'StrongNumberX2': 'VARCHAR',
        'Distance': 'DOUBLE'}}, auto_detect=false, parallel=false)""")
    con.execute("""CREATE TEMP TABLE _prox_cross AS
        SELECT CASE WHEN a LIKE 'G%' THEN b ELSE a END AS ot_strong,
               CASE WHEN a LIKE 'G%' THEN a ELSE b END AS nt_strong,
               d AS distance
        FROM _prox
        WHERE ((a LIKE 'H%' OR a LIKE 'A%') AND b LIKE 'G%')
           OR (a LIKE 'G%' AND (b LIKE 'H%' OR b LIKE 'A%'))""")
    con.execute("""CREATE TEMP TABLE _ot_strong AS
        SELECT DISTINCT lemma_id,
            (CASE WHEN lang = 'A' THEN 'A' ELSE 'H' END)
            || regexp_replace(strong, '^0*([0-9])', '\\1') AS strong
        FROM ot.main.token
        WHERE lemma_id IS NOT NULL AND strong IS NOT NULL AND strong <> ''""")
    con.execute("""CREATE TEMP TABLE _nt_strong AS
        SELECT id AS lemma_id, 'G' || unnest(strongs) AS strong FROM nt.main.lemma""")
    con.execute("""CREATE TABLE cross_language_proximity AS
        SELECT o.lemma_id AS hebrew_lemma,
               n.lemma_id AS greek_lemma,
               p.ot_strong AS ot_strong,
               p.nt_strong AS nt_strong,
               p.distance AS distance,
               'data' AS tier,
               'macula-hebrew' AS source
        FROM _prox_cross p
        JOIN _ot_strong o ON o.strong = p.ot_strong
        JOIN _nt_strong n ON n.strong = p.nt_strong
        ORDER BY hebrew_lemma, greek_lemma, ot_strong, nt_strong, distance""")


def _sql_str(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def resolve_proximity(root: Path) -> Path:
    """Resolve ``Proximity.tsv`` from the lock, preferring MACULA Hebrew."""
    lock = sources.load_lock(root / "sources.lock.json")
    candidates: list[Path] = []
    for name in ("macula-hebrew", "macula-greek"):
        try:
            candidates.append(lock.source_dir(name, root) / store.PROXIMITY_PATH)
        except cli.UsageError:
            continue
    for path in candidates:
        if path.is_file():
            return path
    if candidates:
        return candidates[0]
    raise cli.UsageError(f"{lock.path}: no source provides {store.PROXIMITY_PATH}")


def _check_exists(path: Path, label: str) -> None:
    if not path.is_file():
        raise cli.UsageError(f"{label} database not found: {path}")


def _merge_attribution(*values: str) -> str:
    parts: list[str] = []
    for value in values:
        for part in (value or "").split("; "):
            part = part.strip()
            if part and part not in parts:
                parts.append(part)
    return "; ".join(parts)


def _read_meta(con, schema: str) -> dict[str, str]:
    rows = con.execute(f"SELECT key, value FROM {schema}.meta").fetchall()
    return {k: v for k, v in rows}


def _canonical_rows(con, table: str) -> list[str]:
    """Each row as canonical JSON, sorted, so row order never changes the build id."""
    cur = con.execute(f'SELECT * FROM "{table}"')
    rows = cur.fetchall()
    encoded = [
        json.dumps([manifest._canon(v) for v in row], ensure_ascii=False,
                   separators=(",", ":"))
        for row in rows
    ]
    encoded.sort()
    return encoded


def _build_id(con, source_commits: dict) -> str:
    payload = {
        "tables": {name: _canonical_rows(con, name) for name in BRIDGE_TABLES},
        "source_commits": source_commits,
    }
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def build(nt_db: Path, ot_db: Path, proximity: Path, out: Path) -> dict:
    """Build the bridge database at ``out`` and return its meta values."""
    nt_db, ot_db, proximity, out = (Path(nt_db), Path(ot_db), Path(proximity), Path(out))
    _check_exists(nt_db, "NT")
    _check_exists(ot_db, "OT")
    if not proximity.is_file():
        raise cli.UsageError(f"proximity file not found: {proximity}")

    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".tmp", dir=out.parent)
    os.close(fd)
    os.unlink(tmp_name)
    tmp = Path(tmp_name)
    con = None
    try:
        con = duckdb.connect(str(tmp))
        con.execute(f"ATTACH {_sql_str(nt_db)} AS nt (READ_ONLY)")
        con.execute(f"ATTACH {_sql_str(ot_db)} AS ot (READ_ONLY)")
        nt_meta = _read_meta(con, "nt")
        ot_meta = _read_meta(con, "ot")

        source_commits = {
            **json.loads(nt_meta.get("source_commits", "{}")),
            **json.loads(ot_meta.get("source_commits", "{}")),
        }
        attribution = _merge_attribution(nt_meta.get("attribution", ""),
                                         ot_meta.get("attribution", ""))

        con.execute(LXX_EQUIVALENT_SQL)
        _load_cross_language_proximity(con, proximity)
        unmapped = int(con.execute(UNMAPPED_SQL).fetchone()[0])

        build_id = _build_id(con, source_commits)
        con.execute("CREATE TABLE meta (key VARCHAR PRIMARY KEY, value VARCHAR NOT NULL)")
        con.executemany("INSERT INTO meta VALUES (?, ?)", [
            ("build_id", build_id),
            ("edition", "bridge"),
            ("source_commits", json.dumps(source_commits, sort_keys=True)),
            ("attribution", attribution),
            ("unmapped_greek_strong_count", str(unmapped)),
        ])
        con.execute("DETACH nt")
        con.execute("DETACH ot")
        con.execute("CHECKPOINT")
        con.close()
        con = None
        os.replace(tmp, out)
        return {
            "build_id": build_id,
            "edition": "bridge",
            "source_commits": source_commits,
            "attribution": attribution,
            "unmapped_greek_strong_count": unmapped,
            "out": str(out),
        }
    except Exception:
        if con is not None:
            con.close()
        raise
    finally:
        for path in (tmp, Path(str(tmp) + ".wal")):
            if path.exists():
                path.unlink()


# --- CLI ----------------------------------------------------------------------

def add_arguments(p) -> None:
    cli.add_root(p)
    p.add_argument("--nt", type=Path, default=None,
                   help="built NT database (default: <root>/build/gbg.duckdb)")
    p.add_argument("--ot", type=Path, default=None,
                   help="built OT database (default: <root>/build-otg/otg.duckdb)")
    p.add_argument("--proximity", type=Path, default=None,
                   help="Clear Proximity.tsv (default: resolved through sources.lock.json)")
    p.add_argument("--out", type=Path, default=None,
                   help="bridge DuckDB file (default: <root>/build-bridge/bridge.duckdb)")


def run(args) -> int:
    root = cli.root_of(args)
    nt_db = (args.nt or root / "build" / "gbg.duckdb").resolve()
    ot_db = (args.ot or root / "build-otg" / "otg.duckdb").resolve()
    if args.proximity is not None:
        proximity = args.proximity.resolve()
    else:
        proximity = resolve_proximity(root).resolve()
    out = (args.out or root / "build-bridge" / "bridge.duckdb").resolve()
    info = build(nt_db, ot_db, proximity, out)
    print(f"built bridge: {info['build_id']} -> {out}")
    return cli.EXIT_OK
