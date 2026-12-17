#!/usr/bin/env python3
"""Derive the checked-in Hebrew test fixture from the pinned upstream cache.

The fixture is Ruth 1. It cannot be a verbatim copy of upstream. MACULA's
Semantic Dictionary of Biblical Hebrew attributes (``sdbh``, ``lexdomain``,
``coredomain``, ``contextualdomain``) are used with permission -- not an open
license -- and committing the upstream files would redistribute them. So this
tool removes exactly the fields the lock marks as non-open, using the same
derivation the build uses (``Source.excluded_fields``). Open columns the build
does not read, such as ``mandarin``, stay. The tool records the input and
output hashes plus the transformation in ``fixture.lock.json``. The fixture
is a generated artifact: regenerate it with this tool, never by hand.

Usage:  python tools/make_hebrew_fixture.py [--root .] [--out tests/fixtures/hebrew]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gbg import parse_topics, sources, store  # noqa: E402

SOURCE = "macula-hebrew"
OSHB = "oshb-morphhb"
OSHB_BOOK = "wlc/Ruth.xml"
BHK_PAGES = "bhk-1909-pages"
BHK_PAGES_FILE = "bhk_1909_pages.tsv"
BOOK = "08"
CHAPTER = "RUT 1"
REF_PREFIX = "RUT 1:"
TSV = "WLC/tsv/macula-hebrew.tsv"
LOWFAT = "WLC/lowfat/08-Rut-001-lowfat.xml"
#: The fixture book as the topical indexes name it.
NAVES_CODES = {"RUT"}
OSIS_BOOKS = ("Ruth.",)
PROXIMITY = "sources/Clear/synonyms/Proximity.tsv"
_LEADING_DIGITS = re.compile(r"(\d+)(.*)")


def strip_tsv(text: str, excluded: frozenset[str], ref_prefix: str) -> str:
    """Drop excluded columns only, and keep rows whose ``ref`` starts with ``ref_prefix``."""
    rows = list(csv.reader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE))
    header, body = rows[0], rows[1:]
    keep = [i for i, name in enumerate(header) if name not in excluded]
    ref_i = header.index("ref")
    out = io.StringIO()
    w = csv.writer(out, delimiter="\t", quoting=csv.QUOTE_NONE, lineterminator="\n",
                   escapechar=None, quotechar=None)
    w.writerow([header[i] for i in keep])
    for r in body:
        if r[ref_i].startswith(ref_prefix):
            w.writerow([r[i] for i in keep])
    return out.getvalue()


def canonical_strong(strongnumberx: str, lang: str) -> str:
    """``H``/``A`` + unpadded digits + suffix. ``""`` when there are no digits.

    ``0871a`` with ``lang`` ``H`` is ``H871a``. ``lang`` ``A`` takes the ``A``
    prefix; every other ``lang`` takes ``H``.
    """
    m = _LEADING_DIGITS.match(strongnumberx)
    if not m:
        return ""
    digits, suffix = m.group(1), m.group(2)
    prefix = "A" if lang == "A" else "H"
    return f"{prefix}{int(digits)}{suffix}"


def subset_proximity(text: str, tsv_subset: str) -> str:
    """Proximity rows whose StrongNumberX1 or StrongNumberX2 the chapter carries.

    Either side may match, so the subset keeps Hebrew, Aramaic, and Greek
    partners of the canonical codes on the Ruth 1 rows.
    """
    rows = list(csv.reader(io.StringIO(tsv_subset), delimiter="\t", quoting=csv.QUOTE_NONE))
    header = rows[0]
    i_s, i_l = header.index("strongnumberx"), header.index("lang")
    strongs = {code for r in rows[1:] if (code := canonical_strong(r[i_s], r[i_l]))}
    lines = text.splitlines(keepends=True)
    prox_header = lines[0].rstrip("\r\n").split("\t")
    i1 = prox_header.index("StrongNumberX1")
    i2 = prox_header.index("StrongNumberX2")
    keep = []
    for ln in lines[1:]:
        cols = ln.rstrip("\r\n").split("\t")
        if cols[i1] in strongs or cols[i2] in strongs:
            keep.append(ln)
    return lines[0] + "".join(keep)


def subset_openbible(zip_bytes: bytes) -> bytes:
    """Every row of each topic that touches Ruth, re-zipped deterministically.

    Whole topics, so their rows outside this edition exercise the "not in this
    edition" counts. ZIP_STORED with a fixed timestamp: the bytes depend on
    the rows alone.
    """
    import zipfile
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        [name] = [n for n in z.namelist() if n.endswith(".txt")]
        lines = z.read(name).decode("utf-8").splitlines(keepends=True)
    topics = {ln.split("\t")[0] for ln in lines[1:] if ln.split("\t")[1].startswith(OSIS_BOOKS)}
    keep = [lines[0]] + [ln for ln in lines[1:] if ln.split("\t")[0] in topics]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
        z.writestr(info, "".join(keep).encode("utf-8"))
    return buf.getvalue()


def strip_xml(text: str, excluded: frozenset[str]) -> str:
    # Attribute removal by pattern, not by re-serialising the tree: ElementTree
    # would rewrite namespaces, quoting and whitespace, and the fixture should
    # differ from upstream in the excluded fields and nothing else.
    names = "|".join(re.escape(n) for n in sorted(excluded))
    stripped = re.sub(rf'\s+(?:{names})="[^"]*"', "", text)
    left = re.findall(rf'\s(?:{names})="', stripped)
    if left:
        raise SystemExit(f"excluded attributes survived stripping: {left[:3]}")
    return stripped


def subset_bhk_pages(text: str, canon: str = "RUT", chapter: int = 1) -> str:
    """Keep the BHK page index rows for one canon whose range touches a chapter."""
    lines = text.splitlines(keepends=True)
    header = lines[0].rstrip("\r\n").split("\t")
    i_canon = header.index("canon")
    i_start = header.index("chapter_start")
    i_end = header.index("chapter_end")
    keep = [lines[0]]
    for ln in lines[1:]:
        cols = ln.rstrip("\r\n").split("\t")
        if cols[i_canon] == canon and int(cols[i_start]) <= chapter <= int(cols[i_end]):
            keep.append(ln)
    return "".join(keep)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    root = args.root.resolve()
    out = (args.out or root / "tests" / "fixtures" / "hebrew").resolve()

    lock = sources.load_lock(root / "sources.lock.json")
    src = lock.source(SOURCE)
    problems = sources.verify_files(lock, SOURCE, root)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    base = lock.source_dir(SOURCE, root)
    excluded = src.excluded_fields()
    by_path = {f.path: f for f in src.files}

    data_dir = out / "macula-hebrew"
    wanted = [TSV, LOWFAT, PROXIMITY]
    written = []
    tsv_subset = ""
    for path in wanted:
        text = (base / path).read_text(encoding="utf-8")
        if path == TSV:
            new = tsv_subset = strip_tsv(text, excluded, REF_PREFIX)
        elif path == PROXIMITY:
            new = subset_proximity(text, tsv_subset)
        else:
            new = strip_xml(text, excluded)
        target = data_dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(new, encoding="utf-8", newline="")
        written.append(path)

    fixture_files = []
    for path in written:
        p = data_dir / path
        fixture_files.append({"path": path, "sha256": sources.sha256_file(p),
                              "bytes": p.stat().st_size})

    # Open Scriptures Hebrew Bible (OSHB): the Ruth XML book verbatim.
    oshb_src = lock.source(OSHB)
    problems = sources.verify_files(lock, OSHB, root)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    oshb_target = out / "oshb-morphhb" / OSHB_BOOK
    oshb_target.parent.mkdir(parents=True, exist_ok=True)
    oshb_target.write_bytes((lock.source_dir(OSHB, root) / OSHB_BOOK).read_bytes())
    raw_oshb = json.loads((root / "sources.lock.json").read_text(
        encoding="utf-8"))["sources"][OSHB]
    oshb_input = next(f.sha256 for f in oshb_src.files if f.path == OSHB_BOOK)

    # Kittel BHK 1909 page index: rows that cover Ruth 1.
    bhk_src = lock.source(BHK_PAGES)
    problems = sources.verify_files(lock, BHK_PAGES, root)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    bhk_target = out / "bhk-1909-pages" / BHK_PAGES_FILE
    bhk_target.parent.mkdir(parents=True, exist_ok=True)
    bhk_text = (lock.source_dir(BHK_PAGES, root) / BHK_PAGES_FILE).read_text(
        encoding="utf-8")
    bhk_target.write_bytes(subset_bhk_pages(bhk_text).encode("utf-8"))
    raw_bhk = json.loads((root / "sources.lock.json").read_text(
        encoding="utf-8"))["sources"][BHK_PAGES]
    bhk_input = next(f.sha256 for f in bhk_src.files if f.path == BHK_PAGES_FILE)

    # The topical indexes: the entries/topics that cite Ruth.
    topical = {}
    for name, path, subdir, subset in (
            (store.NAVES, store.NAVES_PATH, "naves",
             lambda b: parse_topics.fixture_subset_naves(b.decode("utf-8-sig"),
                                                         NAVES_CODES).encode("utf-8")),
            (store.OPENBIBLE, store.OPENBIBLE_PATH, "openbible", subset_openbible)):
        tsrc = lock.source(name)
        problems = sources.verify_files(lock, name, root)
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 1
        data = subset((lock.source_dir(name, root) / path).read_bytes())
        target = out / subdir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        raw_t = json.loads((root / "sources.lock.json").read_text(encoding="utf-8"))["sources"][name]
        topical[name] = {
            "repo": raw_t["repo"], "raw_url": raw_t["raw_url"], "commit": tsrc.commit,
            "license": tsrc.license, "attribution": tsrc.attribution, "local_dir": subdir,
            "files": [{"path": path, "sha256": sources.sha256_file(target),
                       "bytes": target.stat().st_size}],
            "components": raw_t["components"],
            "derived": {"tool": "tools/make_hebrew_fixture.py", "books": sorted(NAVES_CODES),
                        "inputs": {path: tsrc.files[0].sha256}},
        }

    raw = json.loads((root / "sources.lock.json").read_text(encoding="utf-8"))["sources"][SOURCE]
    fixture = {
        "_comment": ["GENERATED by tools/make_hebrew_fixture.py -- do not edit. A subset of the pinned",
                     "upstream with non-open fields removed; see 'derived'."],
        "sources": {
            SOURCE: {
                "repo": raw["repo"], "raw_url": raw["raw_url"], "commit": src.commit,
                "license": src.license, "attribution": src.attribution,
                "local_dir": "macula-hebrew",
                "files": fixture_files,
                "components": raw["components"],
                "derived": {
                    "tool": "tools/make_hebrew_fixture.py",
                    "books": [BOOK],
                    "chapter": CHAPTER,
                    "removed_fields": sorted(excluded),
                    "inputs": {p: by_path[p].sha256 for p in written},
                },
            },
            OSHB: {
                "repo": raw_oshb["repo"], "raw_url": raw_oshb["raw_url"],
                "commit": oshb_src.commit, "license": oshb_src.license,
                "attribution": oshb_src.attribution, "local_dir": "oshb-morphhb",
                "files": [{"path": OSHB_BOOK, "sha256": sources.sha256_file(oshb_target),
                           "bytes": oshb_target.stat().st_size}],
                "components": raw_oshb["components"],
                "derived": {"tool": "tools/make_hebrew_fixture.py",
                            "books": sorted(NAVES_CODES),
                            "inputs": {OSHB_BOOK: oshb_input}},
            },
            BHK_PAGES: {
                "repo": raw_bhk["repo"], "raw_url": raw_bhk["raw_url"],
                "commit": bhk_src.commit, "license": bhk_src.license,
                "attribution": bhk_src.attribution, "local_dir": "bhk-1909-pages",
                "files": [{"path": BHK_PAGES_FILE,
                           "sha256": sources.sha256_file(bhk_target),
                           "bytes": bhk_target.stat().st_size}],
                "components": raw_bhk["components"],
                "derived": {"tool": "tools/make_hebrew_fixture.py",
                            "books": sorted(NAVES_CODES),
                            "inputs": {BHK_PAGES_FILE: bhk_input}},
            },
            **topical,
        },
    }
    (out / "fixture.lock.json").write_text(
        json.dumps(fixture, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines = ["# Fixture attribution", "",
             "The files under `macula-hebrew/` are a subset of MACULA Hebrew (commit "
             f"`{src.commit}`), generated by `tools/make_hebrew_fixture.py`: rows and the",
             "lowfat file for Ruth 1 only (and the Clear proximity rows touching",
             "their canonical Strong's numbers), with the fields of non-open components",
             f"removed ({', '.join(sorted(excluded))}). The excluded fields are the",
             "Semantic Dictionary of Biblical Hebrew (SDBH) attributes.", "",
             f"- {src.attribution} ({src.license})"]
    for c in src.components:
        state = "excluded" if c.name in {x.name for x in src.components if set(x.fields) & excluded} \
            else c.license
        lines.append(f"- `{c.name}` ({state}): {c.attribution}")
    lines += ["", "`oshb-morphhb/` is a verbatim subset of the Open Scriptures Hebrew Bible "
              f"(commit `{oshb_src.commit}`): the WLC XML book for Ruth.", "",
              f"- {oshb_src.attribution} ({oshb_src.license})"]
    for c in oshb_src.components:
        lines.append(f"- `{c.name}` ({c.license}): {c.attribution}")
    lines += ["", "`bhk-1909-pages/` is a Ruth 1 subset of the public-domain Kittel BHK "
              f"1909 page index (commit `{bhk_src.commit}`).", "",
              f"- {bhk_src.attribution} ({bhk_src.license})"]
    for c in bhk_src.components:
        lines.append(f"- `{c.name}` ({c.license}): {c.attribution}")
    lines += ["", "`naves/` and `openbible/` are subsets of the topical indexes: the Nave's entries",
              "and the OpenBible topics that cite Ruth.", ""]
    for name in (store.NAVES, store.OPENBIBLE):
        t = lock.source(name)
        lines.append(f"- {t.attribution} ({t.license}), {name} @ {t.commit}")
    (out / "ATTRIBUTION.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"fixture written to {out.relative_to(root) if out.is_relative_to(root) else out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
