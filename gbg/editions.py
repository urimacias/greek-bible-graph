"""Edition registry: token ids, build directories, and XML id shapes.

SBLGNT (Greek NT) and WLC (Hebrew OT) share one record shape and keep
separate build trees. Token ids are ``{name}:{xmlid}``. The two xml:id
alphabets differ in length, so each edition compiles its own patterns.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Edition:
    name: str
    prog: str
    out: str
    db: str
    manifest: str
    parquet: str
    source: str
    tsv_path: str
    lowfat_prefix: str
    token_pattern: str
    xmlid_pattern: str
    layout: str
    normalizer: str
    implicit_xmlid: str

    @property
    def token_re(self) -> re.Pattern[str]:
        return re.compile(rf"^{self.name}:{self.token_pattern}$")

    @property
    def xmlid_re(self) -> re.Pattern[str]:
        return re.compile(rf"^{self.xmlid_pattern}$")

    @property
    def book_nums(self) -> frozenset[int]:
        """MACULA book numbers this edition contains.

        WLC is 1-39, SBLGNT is 40-66, and LXX is 1-39 plus 67-85.
        """
        if self.name == "wlc":
            return frozenset(range(1, 40))
        if self.name == "sblgnt":
            return frozenset(range(40, 67))
        if self.name == "lxx":
            return frozenset(range(1, 40)) | frozenset(range(67, 86))
        return frozenset()


SBLGNT = Edition(
    name="sblgnt",
    prog="gbg",
    out="build",
    db="gbg.duckdb",
    manifest="build-manifest.json",
    parquet="parquet",
    source="macula-greek",
    tsv_path="SBLGNT/tsv/macula-greek-SBLGNT.tsv",
    lowfat_prefix="SBLGNT/lowfat/",
    token_pattern=r"n(\d{2})(\d{3})(\d{3})(\d{3})",
    xmlid_pattern=r"n\d{11}",
    layout="book",
    normalizer="greek",
    implicit_xmlid="n00000000000",
)

WLC = Edition(
    name="wlc",
    prog="otg",
    out="build-otg",
    db="otg.duckdb",
    manifest="build-manifest-otg.json",
    parquet="otg-parquet",
    source="macula-hebrew",
    tsv_path="WLC/tsv/macula-hebrew.tsv",
    lowfat_prefix="WLC/lowfat/",
    token_pattern=r"o(\d{2})(\d{3})(\d{3})(\d{3})(\d)ה?",
    xmlid_pattern=r"o\d{12}ה?",
    layout="chapter",
    normalizer="hebrew",
    implicit_xmlid="o000000000000",
)

LXX = Edition(
    name="lxx",
    prog="lxxg",
    out="build-lxx",
    db="lxxg.duckdb",
    manifest="build-manifest-lxx.json",
    parquet="lxx-parquet",
    source="brenton-lxx",
    tsv_path="",
    lowfat_prefix="",
    token_pattern=r"([1-4A-Z][A-Z0-9]{2})\.(\d+)\.(\d+)\.w(\d+)",
    xmlid_pattern=r"[1-4A-Z][A-Z0-9]{2}\.\d+\.\d+\.w\d+",
    layout="vref",
    normalizer="greek",
    implicit_xmlid="",
)

EDITIONS = {e.name: e for e in (SBLGNT, WLC, LXX)}
