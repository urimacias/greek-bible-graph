"""Shared CLI plumbing and store path helpers."""

import types
from pathlib import Path

from gbg import cli, editions, store


def test_otg_defaults_to_the_ot_database(tmp_path):
    args = types.SimpleNamespace(_edition=editions.WLC, db=None, root=tmp_path)
    assert cli.db_of(args) == Path(tmp_path) / "build-otg" / "otg.duckdb"


def test_gbg_defaults_to_the_nt_database(tmp_path):
    args = types.SimpleNamespace(_edition=editions.SBLGNT, db=None, root=tmp_path)
    assert cli.db_of(args) == Path(tmp_path) / "build" / "gbg.duckdb"


def test_lxxg_defaults_to_the_lxx_database(tmp_path):
    args = types.SimpleNamespace(_edition=editions.LXX, db=None, root=tmp_path)
    assert cli.db_of(args) == Path(tmp_path) / "build-lxx" / "lxxg.duckdb"


def test_otg_parser_sets_edition_and_prog():
    p = cli.build_parser(prog="otg", edition=editions.WLC)
    args = p.parse_args(["lint"])
    assert args._edition is editions.WLC
    assert p.prog == "otg"


def test_lxxg_parser_sets_edition_and_prog():
    p = cli.build_parser(prog="lxxg", edition=editions.LXX)
    args = p.parse_args(["lint"])
    assert args._edition is editions.LXX
    assert p.prog == "lxxg"


def test_store_sources_for_and_build_entries():
    assert store.sources_for(editions.WLC) == (
        "macula-hebrew", "oshb-morphhb", "bhk-1909-pages", "naves", "openbible-topics")
    assert store.sources_for(editions.SBLGNT) == (
        "macula-greek", "sblgnt-apparatus", "naves", "openbible-topics")
    assert store.build_entries(editions.WLC) == {
        "otg.duckdb", "otg.duckdb.wal", "otg-parquet", "manifest.json", "staging"}
    assert store.build_entries(editions.SBLGNT) == {
        "gbg.duckdb", "gbg.duckdb.wal", "parquet", "manifest.json", "staging"}
    assert store.sources_for(editions.LXX) == ("brenton-lxx", "lxx-apparatus-pages")
    assert store.build_entries(editions.LXX) == {
        "lxxg.duckdb", "lxxg.duckdb.wal", "lxx-parquet", "manifest.json", "staging"}
