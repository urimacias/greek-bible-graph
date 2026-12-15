import subprocess
import sys

from conftest import ROOT
from gbg import graphdef, schemadoc
from gbg.editions import WLC


def test_committed_schema_doc_is_current():
    out = subprocess.run([sys.executable, "-m", "gbg", "schema", "--check"], capture_output=True,
                         text=True, cwd=ROOT)
    assert out.returncode == 0, out.stderr


def test_every_table_and_column_is_documented():
    doc = schemadoc.static_doc()
    for t in graphdef.TABLES:
        assert f"### `{t.name}`" in doc
        for c in t.columns:
            assert f"| `{c.name}` |" in doc, f"{t.name}.{c.name}"


def test_pitfalls_come_first_and_name_the_subject_trap():
    doc = schemadoc.static_doc()
    assert doc.index("## Read this first") < doc.index("## Tables")
    assert "`has_subject` is coreference, not grammar" in doc


def test_live_doc_reports_actual_enum_values(fixture_db):
    live = schemadoc.live_doc(fixture_db)
    assert "`token.gcase`" in live and "`nominative`" in live
    assert "| `token` | 798 |" in live


def test_wlc_schema_doc_documents_hebrew_tables_and_pitfalls():
    doc = schemadoc.static_doc(WLC)
    assert doc.index("## Read this first") < doc.index("## Tables")
    for t in graphdef.tables(WLC):
        assert f"### `{t.name}`" in doc
        for c in t.columns:
            assert f"| `{c.name}` |" in doc, f"{t.name}.{c.name}"
    for needle in ("morph_no", "otg_key", "otg_nfc", "lang = 'A'", "SDBH"):
        assert needle in doc, needle
    assert "gcase" not in doc
    assert "27 books of the SBLGNT" not in doc


def test_committed_otg_schema_doc_is_current():
    code = ("from gbg.cli import otg_main; "
            "raise SystemExit(otg_main(['schema', '--check']))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                         text=True, cwd=ROOT)
    assert out.returncode == 0, out.stderr
