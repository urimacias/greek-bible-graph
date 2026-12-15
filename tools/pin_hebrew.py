#!/usr/bin/env python3
"""Pin MACULA Hebrew into sources.lock.json from a local checkout.

The lowfat trees and Clear's Proximity.tsv are read from ``--checkout``.
``WLC/tsv/macula-hebrew.tsv`` is often a Git LFS pointer in a normal clone.
This tool uses the checkout file, or the file already in the cache, when
the bytes do not start with ``version https://git-lfs``. Otherwise it
downloads the file from media.githubusercontent.com.

Usage:
    python tools/pin_hebrew.py --checkout <DIR> [--root <DIR>] [--seed-cache]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gbg.http import urllib_transport  # noqa: E402

COMMIT = "47db250bd55d0d8577f2a94fba114ef16c35b23c"
REPO = "https://github.com/Clear-Bible/macula-hebrew"
RAW_URL = "https://raw.githubusercontent.com/Clear-Bible/macula-hebrew/{commit}/{path}"
SOURCE = "macula-hebrew"
TSV_PATH = "WLC/tsv/macula-hebrew.tsv"
TSV_URL = (
    "https://media.githubusercontent.com/media/Clear-Bible/macula-hebrew/"
    "{commit}/WLC/tsv/macula-hebrew.tsv"
)
PROXIMITY_PATH = "sources/Clear/synonyms/Proximity.tsv"
LOWFAT_DIR = "WLC/lowfat"
AGGREGATE_XML = "WLC/lowfat/macula-hebrew-lowfat.xml"
EXPECTED_LOWFAT = 930
LFS_MARKER = b"version https://git-lfs"
ATTRIBUTION = (
    "MACULA Hebrew Linguistic Datasets, available at "
    "https://github.com/Clear-Bible/macula-hebrew/"
)

COMPONENTS = {
    "wlc-text": {
        "fields": ["text", "unicode", "after"],
        "license": "LicenseRef-PublicDomain",
        "attribution": (
            "Westminster Leningrad Codex, Groves Center at Westminster "
            "Theological Seminary, public-domain / unrestricted use notice"
        ),
    },
    "macula-hebrew-clear": {
        "fields": [
            "xml:id", "ref", "class", "pos", "role", "morph", "stem", "state",
            "type", "person", "number", "gender", "lang", "lemma",
            "strongnumberx", "stronglemma", "sensenumber", "extends", "frame",
            "subjref", "participantref", "rule", "head", "clausetype",
        ],
        "license": "CC-BY-4.0",
        "attribution": "Clear Bible, MACULA Hebrew, CC BY 4.0",
    },
    "cherith-gloss": {
        "fields": ["gloss", "english", "transliteration", "mandarin"],
        "license": "CC-BY-4.0",
        "attribution": (
            "Cherith Glosses for the Hebrew Old Testament, Andi Wu, CC BY 4.0"
        ),
    },
    "septuagint-equivalents": {
        "fields": ["greek", "greekstrong"],
        "license": "CC-BY-4.0",
        "attribution": "Greek equivalents drawn from the Septuagint (MACULA Hebrew)",
    },
    "clear-synonyms": {
        "fields": ["StrongNumberX1", "StrongNumberX2", "Distance"],
        "license": "CC-BY-4.0",
        "attribution": "Clear synonyms (MACULA Hebrew), CC BY 4.0",
    },
    "sdbh": {
        "fields": ["sdbh", "lexdomain", "coredomain", "contextualdomain"],
        "license": "LicenseRef-UsedWithPermission",
        "attribution": (
            "Semantic Dictionary of Biblical Hebrew, UBS, used with permission"
        ),
    },
}


def die(message: str) -> None:
    raise SystemExit(f"error: {message}")


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def record(path: str, digest: str, size: int, url: str | None = None) -> dict:
    item = {"path": path, "sha256": digest, "bytes": size}
    if url is not None:
        item["url"] = url
    return item


def real_bytes(path: Path) -> bytes | None:
    """Return file bytes when ``path`` exists and is not a Git LFS pointer."""
    if not path.is_file():
        return None
    data = path.read_bytes()
    if data.startswith(LFS_MARKER):
        return None
    return data


def lowfat_paths(checkout: Path) -> list[str]:
    directory = checkout / LOWFAT_DIR
    if not directory.is_dir():
        die(f"{directory}: WLC/lowfat directory not found")
    paths = sorted(
        p.relative_to(checkout).as_posix()
        for p in directory.glob("*.xml")
        if p.is_file()
    )
    if len(paths) != EXPECTED_LOWFAT:
        die(f"{directory}: expected {EXPECTED_LOWFAT} xml files, found {len(paths)}")
    if AGGREGATE_XML not in paths:
        die(f"{checkout / AGGREGATE_XML}: missing")
    return paths


def greek_proximity_sha256(data: dict) -> str:
    try:
        files = data["sources"]["macula-greek"]["files"]
    except (KeyError, TypeError) as exc:
        die(f"sources.lock.json: macula-greek is missing or malformed ({exc!r})")
    for item in files:
        if item.get("path") == PROXIMITY_PATH:
            digest = item.get("sha256")
            if not isinstance(digest, str) or len(digest) != 64:
                die(f"sources.lock.json: macula-greek {PROXIMITY_PATH} has no sha256")
            return digest
    die(f"sources.lock.json: macula-greek has no {PROXIMITY_PATH}")


def resolve_tsv(checkout: Path, root: Path) -> bytes:
    """Prefer a real checkout or cache TSV. Download when both are LFS pointers."""
    candidates = (
        checkout / TSV_PATH,
        root / "cache" / SOURCE / COMMIT / TSV_PATH,
    )
    for path in candidates:
        data = real_bytes(path)
        if data is not None:
            return data
    url = TSV_URL.format(commit=COMMIT)
    response = urllib_transport(url)
    if response.status != 200:
        die(f"{url}: HTTP {response.status}")
    if response.content.startswith(LFS_MARKER):
        die(f"{url}: content still starts with a Git LFS pointer")
    return response.content


def atomic_write(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".part")
    temporary.write_bytes(data)
    os.replace(temporary, target)


def insert_source(data: dict, source: dict) -> None:
    sources = data.get("sources")
    if not isinstance(sources, dict):
        die("sources.lock.json: no sources object")
    ordered: dict = {}
    placed = False
    for name, body in sources.items():
        if name == SOURCE:
            continue
        ordered[name] = body
        if name == "macula-greek":
            ordered[SOURCE] = source
            placed = True
    if not placed:
        ordered[SOURCE] = source
    data["sources"] = ordered


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True,
                        help="MACULA Hebrew checkout to hash")
    parser.add_argument("--root", type=Path, default=None,
                        help="repository root (default: this repo)")
    parser.add_argument("--seed-cache", action="store_true",
                        help="write the 932 pinned files into cache/macula-hebrew/<commit>/")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    checkout = args.checkout.resolve()
    root = (args.root or repo_root()).resolve()
    if not checkout.is_dir():
        die(f"{checkout}: checkout directory not found")
    lock_path = root / "sources.lock.json"
    try:
        data = json.loads(lock_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        die(f"lock file not found: {lock_path}")
    except json.JSONDecodeError as exc:
        die(f"{lock_path}: not JSON ({exc})")

    paths = lowfat_paths(checkout)
    proximity_path = checkout / PROXIMITY_PATH
    if not proximity_path.is_file():
        die(f"{proximity_path}: missing")
    proximity = proximity_path.read_bytes()
    proximity_sha = sha256_bytes(proximity)
    expected = greek_proximity_sha256(data)
    if proximity_sha != expected:
        die(f"{proximity_path}: sha256 {proximity_sha} != macula-greek {expected}")

    tsv = resolve_tsv(checkout, root)
    files: list[dict] = [
        record(TSV_PATH, sha256_bytes(tsv), len(tsv), TSV_URL),
        record(PROXIMITY_PATH, proximity_sha, len(proximity)),
    ]
    cache = root / "cache" / SOURCE / COMMIT

    def keep(rel: str, payload: bytes) -> None:
        if args.seed_cache:
            atomic_write(cache / rel, payload)

    keep(TSV_PATH, tsv)
    keep(PROXIMITY_PATH, proximity)
    for rel in paths:
        payload = (checkout / rel).read_bytes()
        files.append(record(rel, sha256_bytes(payload), len(payload)))
        keep(rel, payload)

    source = {
        "repo": REPO,
        "raw_url": RAW_URL,
        "commit": COMMIT,
        "license": "CC-BY-4.0",
        "attribution": ATTRIBUTION,
        "files": files,
        "components": COMPONENTS,
    }
    insert_source(data, source)
    atomic_write(
        lock_path,
        (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
    )
    print(f"pinned {SOURCE} @ {COMMIT} ({len(files)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
