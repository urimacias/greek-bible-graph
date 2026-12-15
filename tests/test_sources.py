import hashlib
import json
from pathlib import Path

import pytest

from gbg import licenses, sources
from gbg.http import CassetteTransport, Response

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"


def make_lock(tmp_path: Path, content: bytes, *, license="CC-BY-4.0",
              components=None, commit="abc123", url=None) -> Path:
    file_entry = {"path": "data/a.tsv", "sha256": hashlib.sha256(content).hexdigest(),
                  "bytes": len(content)}
    if url is not None:
        file_entry["url"] = url
    lock = {"sources": {"demo": {
        "repo": "https://example.org/demo", "commit": commit,
        "raw_url": "https://example.org/{commit}/{path}",
        "license": license, "attribution": "Demo data",
        "files": [file_entry],
        "components": components or {
            "core": {"fields": ["x"], "license": "CC-BY-4.0", "attribution": "core"},
            "closed": {"fields": ["secret"], "license": "LicenseRef-UsedWithPermission",
                       "attribution": "closed"}},
    }}}
    p = tmp_path / "sources.lock.json"
    p.write_text(json.dumps(lock))
    return p


def test_open_license_allowlist_is_pinned():
    # Changing what counts as "open" is a project decision, not a refactor.
    assert licenses.OPEN_LICENSES == {"CC-BY-4.0", "CC0-1.0", "LicenseRef-PublicDomain"}
    assert not licenses.is_open("CC-BY-SA-4.0")
    assert not licenses.is_open("LicenseRef-UsedWithPermission")


def test_excluded_fields_derive_from_component_licenses(tmp_path):
    lock = sources.load_lock(make_lock(tmp_path, b"x"))
    assert lock.source("demo").excluded_fields() == {"secret"}


def test_fetch_downloads_verifies_and_caches(tmp_path):
    body = b"hello\tworld\n"
    lock = sources.load_lock(make_lock(tmp_path, body))
    t = CassetteTransport({"/abc123/data/a.tsv": Response(200, body)})
    assert sources.fetch(lock, tmp_path, transport=t, log=lambda *_: None) == []
    cached = tmp_path / "cache" / "demo" / "abc123" / "data" / "a.tsv"
    assert cached.read_bytes() == body
    # Second run is served from the cache: no network call at all.
    t2 = CassetteTransport({})
    assert sources.fetch(lock, tmp_path, transport=t2, log=lambda *_: None) == []
    assert t2.calls == []


def test_fetch_refuses_a_hash_mismatch_and_writes_nothing(tmp_path):
    lock = sources.load_lock(make_lock(tmp_path, b"expected"))
    t = CassetteTransport({"a.tsv": Response(200, b"tampered")})
    problems = sources.fetch(lock, tmp_path, transport=t, log=lambda *_: None)
    assert problems and "does not match the lock" in problems[0]
    target = tmp_path / "cache" / "demo" / "abc123" / "data" / "a.tsv"
    assert not target.exists()
    assert not target.with_name("a.tsv.part").exists()


def test_fetch_refuses_a_non_open_source_before_downloading(tmp_path):
    lock = sources.load_lock(make_lock(tmp_path, b"x", license="CC-BY-NC-SA-4.0"))
    t = CassetteTransport({})
    problems = sources.fetch(lock, tmp_path, transport=t, log=lambda *_: None)
    assert problems and "not open" in problems[0]
    assert t.calls == []


def test_offline_reports_missing_files(tmp_path):
    lock = sources.load_lock(make_lock(tmp_path, b"x"))
    problems = sources.fetch(lock, tmp_path, offline=True, transport=CassetteTransport({}),
                             log=lambda *_: None)
    assert problems and "offline" in problems[0]


def test_http_error_is_a_problem_not_a_crash(tmp_path):
    lock = sources.load_lock(make_lock(tmp_path, b"x"))
    t = CassetteTransport({"a.tsv": Response(404, b"")})
    assert "HTTP 404" in sources.fetch(lock, tmp_path, transport=t, log=lambda *_: None)[0]


def test_malformed_lock_is_a_usage_error(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text(json.dumps({"sources": {"x": {"repo": "r"}}}))
    with pytest.raises(sources.LockError):
        sources.load_lock(p)


# --- per-file URL overrides ------------------------------------------------------

def test_source_file_url_is_optional_and_load_lock_reads_it(tmp_path):
    default_file = sources.SourceFile("data/a.tsv", "0" * 64, 1)
    assert default_file.url is None

    p = tmp_path / "sources.lock.json"
    p.write_text(json.dumps({"sources": {"demo": {
        "repo": "https://example.org/demo", "commit": "abc123",
        "raw_url": "https://example.org/{commit}/{path}",
        "license": "CC-BY-4.0", "attribution": "Demo data",
        "files": [
            {"path": "data/a.tsv", "sha256": "1" * 64, "bytes": 1},
            {"path": "data/b.tsv", "sha256": "2" * 64, "bytes": 2,
             "url": "https://mirror.example/{commit}/{path}"},
        ],
        "components": {"core": {"fields": ["x"], "license": "CC-BY-4.0",
                                "attribution": "core"}},
    }}}))
    files = sources.load_lock(p).source("demo").files
    assert files[0].url is None
    assert files[1].url == "https://mirror.example/{commit}/{path}"


def test_file_url_formats_source_url_or_per_file_url_and_explicit_commit(tmp_path):
    default_lock = sources.load_lock(make_lock(tmp_path, b"x"))
    default_src = default_lock.source("demo")
    default_file = default_src.files[0]
    assert sources.file_url(default_src, default_file) == \
        "https://example.org/abc123/data/a.tsv"
    assert sources.file_url(default_src, default_file, commit="def456") == \
        "https://example.org/def456/data/a.tsv"

    override_lock = sources.load_lock(make_lock(
        tmp_path, b"x", url="https://mirror.example/{commit}/{path}"))
    override_src = override_lock.source("demo")
    override_file = override_src.files[0]
    assert sources.file_url(override_src, override_file) == \
        "https://mirror.example/abc123/data/a.tsv"
    assert sources.file_url(override_src, override_file, commit="def456") == \
        "https://mirror.example/def456/data/a.tsv"


def test_fetch_uses_per_file_url_when_set(tmp_path):
    body = b"mirrored\tdata\n"
    lock = sources.load_lock(make_lock(
        tmp_path, body, url="https://mirror.example/{commit}/{path}"))
    t = CassetteTransport({"/mirror.example/abc123/data/a.tsv": Response(200, body)})
    assert sources.fetch(lock, tmp_path, transport=t, log=lambda *_: None) == []
    assert t.calls == ["https://mirror.example/abc123/data/a.tsv"]
    cached = tmp_path / "cache" / "demo" / "abc123" / "data" / "a.tsv"
    assert cached.read_bytes() == body


def test_fetch_uses_source_url_when_file_url_is_none(tmp_path):
    body = b"source\tdata\n"
    lock = sources.load_lock(make_lock(tmp_path, body))
    t = CassetteTransport({"/example.org/abc123/data/a.tsv": Response(200, body)})
    assert sources.fetch(lock, tmp_path, transport=t, log=lambda *_: None) == []
    assert t.calls == ["https://example.org/abc123/data/a.tsv"]


def test_update_rewrites_per_file_url_commit_and_preserves_template(tmp_path):
    old_commit = "old123"
    new_commit = "new456"
    template = "https://mirror.example/{commit}/{path}"
    lock_path = make_lock(tmp_path, b"old bytes", commit=old_commit, url=template)
    new_body = b"new upstream bytes\n"
    calls = []

    def transport(url):
        calls.append(url)
        if url == f"https://mirror.example/{new_commit}/data/a.tsv":
            return Response(200, new_body)
        return Response(404, b"")

    sources.update(lock_path, "demo", tmp_path, commit=new_commit,
                   transport=transport, log=lambda *_: None)

    assert calls == [f"https://mirror.example/{new_commit}/data/a.tsv"]
    assert old_commit not in " ".join(calls)

    written = json.loads(lock_path.read_text(encoding="utf-8"))
    demo = written["sources"]["demo"]
    assert demo["commit"] == new_commit
    assert demo["files"][0]["url"] == template
    assert demo["files"][0]["sha256"] == hashlib.sha256(new_body).hexdigest()
    assert demo["files"][0]["bytes"] == len(new_body)
    assert (tmp_path / "cache" / "demo" / new_commit / "data" / "a.tsv").read_bytes() \
        == new_body


# --- the real lock and the checked-in fixture ------------------------------------

def test_real_lock_is_well_formed_and_marble_is_excluded():
    src = sources.load_lock(ROOT / "sources.lock.json").source("macula-greek")
    assert licenses.is_open(src.license)
    assert src.excluded_fields() == {"domain", "ln"}
    assert len(src.commit) == 40 and all(len(f.sha256) == 64 for f in src.files)
    # the TSV + 27 lowfat books + Clear's Proximity.tsv, enumerated (no listing API)
    assert len(src.files) == 29


def test_real_hebrew_lock_is_well_formed_and_sdbh_is_excluded():
    src = sources.load_lock(ROOT / "sources.lock.json").source("macula-hebrew")
    assert licenses.is_open(src.license)
    assert src.excluded_fields() == \
        {"sdbh", "lexdomain", "coredomain", "contextualdomain"}
    for c in src.components:
        if c.name != "sdbh":
            assert licenses.is_open(c.license), c.name
    assert len(src.commit) == 40 and all(len(f.sha256) == 64 for f in src.files)
    assert len(src.files) == 932


def test_fixture_matches_its_lock():
    lock = sources.load_lock(FIXTURES / "fixture.lock.json")
    assert sources.verify_files(lock, "macula-greek", ROOT) == []


def test_fixture_carries_no_marble_data():
    # The whole reason the fixture is generated rather than copied.
    for p in (FIXTURES / "macula").rglob("*"):
        if p.is_file():
            text = p.read_text(encoding="utf-8")
            assert ' domain="' not in text and ' ln="' not in text, p
            if p.suffix == ".tsv":
                header = text.split("\n", 1)[0].split("\t")
                assert "domain" not in header and "ln" not in header


def test_fixture_components_match_the_real_lock():
    real = json.loads((ROOT / "sources.lock.json").read_text())["sources"]["macula-greek"]
    fix = json.loads((FIXTURES / "fixture.lock.json").read_text())["sources"]["macula-greek"]
    assert fix["components"] == real["components"]
    assert fix["commit"] == real["commit"]


def test_hebrew_fixture_matches_its_lock():
    lock = sources.load_lock(FIXTURES / "hebrew" / "fixture.lock.json")
    assert sources.verify_files(lock, "macula-hebrew", ROOT) == []
    assert sources.verify_files(lock, "naves", ROOT) == []
    assert sources.verify_files(lock, "openbible-topics", ROOT) == []


def test_hebrew_fixture_carries_no_sdbh_data():
    sdbh_attrs = (' sdbh="', ' lexdomain="', ' coredomain="', ' contextualdomain="')
    sdbh_fields = {"sdbh", "lexdomain", "coredomain", "contextualdomain"}
    for p in (FIXTURES / "hebrew" / "macula-hebrew").rglob("*"):
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8")
        if p.suffix == ".xml":
            for attr in sdbh_attrs:
                assert attr not in text, (p, attr)
        elif p.suffix == ".tsv":
            header = text.split("\n", 1)[0].split("\t")
            assert sdbh_fields.isdisjoint(header), p


def test_hebrew_fixture_components_match_the_real_lock():
    real = json.loads((ROOT / "sources.lock.json").read_text())["sources"]["macula-hebrew"]
    fix = json.loads((FIXTURES / "hebrew" / "fixture.lock.json").read_text())["sources"]["macula-hebrew"]
    assert fix["components"] == real["components"]
    assert fix["commit"] == real["commit"]


def test_every_attribution_appears_in_notice():
    notice = (ROOT / "NOTICE.md").read_text(encoding="utf-8")
    lock = sources.load_lock(ROOT / "sources.lock.json")
    for name in ("macula-greek", "macula-hebrew"):
        src = lock.source(name)
        assert src.attribution in notice, name
        for c in src.components:
            if licenses.is_open(c.license):
                assert c.attribution in notice, c.name
