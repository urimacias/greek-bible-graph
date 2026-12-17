"""Hebrew text normalisation: identity keeps the points, the key drops them.

Two questions, same split as :mod:`gbg.greek`:

* **Identity** -- is this the same pointed form? -- uses :func:`nfc`. Vowel
  points and dagesh stay.

* **Lookup** -- what did the person typing without points mean? -- uses
  :func:`search_key`. It drops points and cantillation, turns maqqef, paseq,
  and sof pasuq into spaces, drops the combining grapheme joiner, and drops
  geresh and gershayim. Shin and sin share the base letter U+05E9, so the
  key merges them.

``search_key`` exists twice: here, and as the SQL macro ``otg_key``
(:data:`SQL_KEY_MACRO`). The macro uses DuckDB ``nfc_normalize``; for the
strings this corpus stores, that agrees with the NFD pass in
:func:`strip_points`. ``tests/test_hebrew.py`` pins the two together.
"""

from __future__ import annotations

import re
import unicodedata

#: Hebrew points and cantillation (Mn/Cf in the Hebrew block).
POINTS_START, POINTS_END = 0x0591, 0x05C7

#: Combining grapheme joiner. Not a combining mark, so NFD leaves it.
CGJ = "\u034f"

#: Maqqef, paseq, sof pasuq. Inside the points range, but they are word
#: separators: the key turns them into spaces before the range is dropped.
SEPARATORS = {chr(0x05BE), chr(0x05C0), chr(0x05C3)}

#: Geresh and gershayim. Outside the points range.
PUNCT = {chr(0x05F3), chr(0x05F4)}


def nfc(s: str) -> str:
    """Canonical composition: the identity form every stored string uses."""
    return unicodedata.normalize("NFC", s)


def strip_points(s: str) -> str:
    """NFD, drop CGJ and points, map separators to a space.

    Separators are mapped before the points range is dropped. Maqqef, paseq,
    and sof pasuq sit inside that range.
    """
    out: list[str] = []
    for c in unicodedata.normalize("NFD", s):
        if c == CGJ:
            continue
        if c in SEPARATORS:
            out.append(" ")
            continue
        if POINTS_START <= ord(c) <= POINTS_END:
            continue
        out.append(c)
    return "".join(out)


def search_key(s: str) -> str:
    """Point-free lookup key: :func:`strip_points`, then drop punctuation.

    Whitespace collapses, including a maqqef that sat next to a typed space.
    """
    s = "".join(c for c in strip_points(s) if c not in PUNCT)
    return " ".join(s.split())


#: Short alias used by apparatus comparisons and tests.
key = search_key


def _class(chars: list[str]) -> str:
    return "[" + "".join(chars) + "]"


# CGJ, the points range (separators included), geresh, gershayim.
_POINT_CHARS = [chr(0x034F), chr(POINTS_START) + "-" + chr(POINTS_END), chr(0x05F3), chr(0x05F4)]
_SEP_CHARS = sorted(SEPARATORS)

#: SQL twin of :func:`search_key`. Separators become spaces before the point
#: class is deleted; ``trim`` plus ``' +'`` matches ``" ".join(s.split())``.
SQL_KEY_MACRO = (
    "CREATE OR REPLACE MACRO otg_key(s) AS "
    "trim(regexp_replace("
    "regexp_replace(regexp_replace(nfc_normalize(s), "
    f"'{_class(_SEP_CHARS)}', ' ', 'g'), "
    f"'{_class(_POINT_CHARS)}', '', 'g'), "
    "' +', ' ', 'g'))"
)

SQL_NFC_MACRO = "CREATE OR REPLACE MACRO otg_nfc(s) AS nfc_normalize(s)"


def canonical_strong(raw: str, lang: str) -> str:
    """Clear's Strong's form: ``H`` or ``A``, leading zeros removed, suffix kept.

    Empty stays empty. Any other string is the Python twin of
    ``(CASE WHEN lang = 'A' THEN 'A' ELSE 'H' END) || regexp_replace(strong, '^0*([0-9])', '\\1')``.
    ``0871a`` with ``lang`` ``H`` is ``H871a``. ``lang`` ``A`` takes the ``A`` prefix.
    """
    if raw == "":
        return ""
    prefix = "A" if lang == "A" else "H"
    return prefix + re.sub(r"^0*([0-9])", r"\1", raw, count=1)
