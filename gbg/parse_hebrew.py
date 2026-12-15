"""MACULA Hebrew lowfat chapters -> sentences, word groups, token facts.

Each file is one ``<chapter id="BOOK C">``. The book code is the first
token of that id. The index ``macula-hebrew-lowfat.xml`` is an XInclude
list and is not a chapter.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from . import lowfat
from .editions import WLC

CHAPTER_RE = re.compile(r"^\d{2}-.+-lowfat\.xml$")


def parse_chapter(path: Path, res: lowfat.LowfatResult | None = None) -> lowfat.LowfatResult:
    res = res or lowfat.LowfatResult(edition=WLC)
    book = ""
    for event, el in ET.iterparse(path, events=("start", "end")):
        if event == "start" and el.tag == "chapter":
            book = (el.attrib.get("id") or "").split()[0]
            if not book:
                raise lowfat.LowfatError(f"{path}: <chapter> without id")
        elif event == "end" and el.tag == "sentence":
            lowfat.walk_sentence(el, book, WLC, res)
            el.clear()
    return res


def parse(paths: list[Path]) -> lowfat.LowfatResult:
    res = lowfat.LowfatResult(edition=WLC)
    for p in paths:
        if CHAPTER_RE.match(p.name):
            parse_chapter(p, res)
    return res
