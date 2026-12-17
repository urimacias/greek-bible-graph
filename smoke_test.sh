#!/usr/bin/env bash
# End-to-end smoke test: the acceptance checklist in executable form.
#
# Runs offline against the checked-in fixture (Philemon, 2 John, 3 John).
# Exits 0 only if everything passes. Style and rules are auto-zettel-skill's:
# never assert through a pipe -- capture output first, then match with a bash
# pattern ([[ "$OUT" == *x* ]]), not `echo | grep -q`: under pipefail, grep -q
# exiting early can SIGPIPE the echo on large output and fail a passing check.
# Put the observed value in the failure message so nobody debugs blind.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

PY="${PYTHON:-}"
if [[ -z "$PY" ]]; then
  if [[ -x "$ROOT/.venv/bin/python" ]]; then PY="$ROOT/.venv/bin/python"; else PY="$(command -v python3)"; fi
fi
GBG=("$PY" -m gbg)

pass() { printf '  \033[32mok\033[0m   %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$1" >&2; exit 1; }
step() { printf '\n\033[1m%s\033[0m\n' "$1"; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# --- 1. every subcommand answers --help ---------------------------------------
step "[1] CLI contract"
OUT="$("${GBG[@]}" --help 2>&1)" || fail "gbg --help exited non-zero (got: $OUT)"
pass "gbg --help"
CMDS="$("$PY" -c 'from gbg.cli import COMMANDS; print(" ".join(c[0] for c in COMMANDS))')"
for c in $CMDS; do
  OUT="$("${GBG[@]}" "$c" --help 2>&1)" || fail "gbg $c --help exited non-zero (got: $OUT)"
  pass "gbg $c --help"
done

# --- 2. the fixture builds offline ---------------------------------------------
step "[2] build (offline fixture)"
FXLOCK="$ROOT/tests/fixtures/fixture.lock.json"
BUILD="$WORK/build"
OUT="$("${GBG[@]}" build --lock "$FXLOCK" --out "$BUILD" 2>&1)" || fail "fixture build failed (got: $OUT)"
[[ "$OUT" == *"built: 798 tokens"* ]] || fail "fixture build did not report 798 tokens (got: $OUT)"
[[ -f "$BUILD/gbg.duckdb" && -f "$BUILD/parquet/token.parquet" ]] || fail "build outputs missing"
pass "fixture builds: DuckDB + Parquet"
DB="$BUILD/gbg.duckdb"

# --- 3. build --check: 0 when unchanged, 2 on any change -------------------------
step "[3] build --check"
OUT="$("${GBG[@]}" build --check --lock "$FXLOCK" 2>&1)" || fail "build --check failed on a clean fixture (got: $OUT)"
pass "committed fixture manifest reproduces"
BAD="$WORK/badfix"
mkdir -p "$BAD"
cp -r "$ROOT/tests/fixtures/macula" "$ROOT/tests/fixtures/naves" \
      "$ROOT/tests/fixtures/openbible" "$ROOT/tests/fixtures/sblgnt-apparatus" "$BAD/"
cp "$FXLOCK" "$BAD/"
"$PY" - "$BAD" <<'PYEOF'
import hashlib, json, sys
from pathlib import Path
d = Path(sys.argv[1])
p = d / "macula/SBLGNT/lowfat/18-philemon.xml"
p.write_text(p.read_text(encoding="utf-8").replace('lemma="δέσμιος"', 'lemma="δεσμός"', 1), encoding="utf-8")
lock = json.loads((d / "fixture.lock.json").read_text(encoding="utf-8"))
for f in lock["sources"]["macula-greek"]["files"]:
    f["sha256"] = hashlib.sha256((d / "macula" / f["path"]).read_bytes()).hexdigest()
(d / "fixture.lock.json").write_text(json.dumps(lock, ensure_ascii=False), encoding="utf-8")
PYEOF
cp "$ROOT/tests/fixtures/build-manifest.json" "$BAD/"
set +e; OUT="$("${GBG[@]}" build --check --lock "$BAD/fixture.lock.json" 2>&1)"; RC=$?; set -e
[[ $RC -eq 2 ]] || fail "build --check should exit 2 on changed data (exit $RC, got: $OUT)"
[[ "$OUT" == *"never hand-edit"* ]] || fail "build --check did not print the regenerate hint (got: $OUT)"
pass "a one-lemma change fails --check with exit 2 and a diff"

# --- 4. lint: clean, then one planted violation ------------------------------------
step "[4] lint"
OUT="$("${GBG[@]}" lint --db "$DB" 2>&1)" || fail "lint failed on a clean build (got: $OUT)"
pass "clean build lints clean"
cp "$DB" "$WORK/planted.duckdb"
"$PY" -c "import duckdb,sys; c=duckdb.connect(sys.argv[1]); c.execute(\"UPDATE lemma SET key='x' WHERE id='lemma:θεός'\"); c.close()" "$WORK/planted.duckdb"
set +e; OUT="$("${GBG[@]}" lint --db "$WORK/planted.duckdb" 2>&1)"; RC=$?; set -e
[[ $RC -eq 1 ]] || fail "lint should exit 1 on a planted violation (exit $RC, got: $OUT)"
[[ "$OUT" == *$'lemma\tlemma-key\t'* ]] || fail "lint did not name lemma-key (got: $OUT)"
pass "planted violation: exit 1, FILE<TAB>RULE<TAB>REASON"

# --- 5. no MARBLE data anywhere in the fixture or the build -------------------------
step "[5] licensing"
if grep -rqE ' (domain|ln)="' "$ROOT/tests/fixtures/macula"; then fail "MARBLE attributes in the fixture"; fi
COLS="$("$PY" -c "import duckdb,sys; print(' '.join(r[0] for r in duckdb.connect(sys.argv[1], read_only=True).execute('select column_name from information_schema.columns').fetchall()))" "$DB")"
for c in $COLS; do [[ "$c" != "domain" && "$c" != "ln" ]] || fail "excluded column $c in the build"; done
pass "no Louw-Nida (MARBLE) fields in fixture or build"

# --- 6. resolve: 0 found, 1 absent, 2 malformed ------------------------------------
step "[6] resolve"
OUT="$("${GBG[@]}" resolve --db "$DB" "Phlm 10" 2>&1)" || fail "resolve Phlm 10 failed (got: $OUT)"
[[ "$OUT" == *"sblgnt:PHM.1.10"* ]] || fail "resolve Phlm 10 did not give the verse id (got: $OUT)"
set +e; OUT="$("${GBG[@]}" resolve --db "$DB" "Phlm 30" 2>&1)"; RC=$?; set -e
[[ $RC -eq 1 ]] || fail "absent verse should exit 1 (exit $RC, got: $OUT)"
set +e; OUT="$("${GBG[@]}" resolve --db "$DB" "Jud 3" 2>&1)"; RC=$?; set -e
[[ $RC -eq 2 && "$OUT" == *ambiguous* ]] || fail "ambiguous book should exit 2 (exit $RC, got: $OUT)"
pass "resolve exits 0 / 1 / 2"

# --- 7. the interlinear ---------------------------------------------------------------
step "[7] ref"
OUT="$("${GBG[@]}" ref --db "$DB" "Phlm 2" --width 200 2>&1)" || fail "ref failed (got: $OUT)"
[[ "$OUT" == *"κατ’  οἶκόν"* ]] || fail "interlinear lost the elision spacing (got: $OUT)"
pass "Phlm 2 renders with κατ’ οἶκόν"

# --- 8. a saved query answers an anchor fact -------------------------------------------
step "[8] saved queries"
OUT="$("${GBG[@]}" query lemma_by_book --db "$DB" --param lemma=θεός 2>/dev/null)" || fail "saved query failed (got: $OUT)"
[[ "$OUT" == *$'sblgnt:PHM\tPhilemon\t2'* ]] || fail "θεός should occur twice in Philemon (got: $OUT)"
pass "θεός occurs 2x in Philemon"

# --- 9. the SQL sandbox --------------------------------------------------------------------
step "[9] sandbox"
set +e; OUT="$("${GBG[@]}" sql --db "$DB" "COPY token TO '$WORK/leak.csv'" 2>&1)"; RC=$?; set -e
[[ $RC -eq 2 ]] || fail "COPY should be refused with exit 2 (exit $RC, got: $OUT)"
[[ ! -e "$WORK/leak.csv" ]] || fail "COPY wrote a file"
set +e; OUT="$("${GBG[@]}" sql --db "$DB" "SELECT * FROM read_text('/etc/hostname')" 2>&1)"; RC=$?; set -e
[[ $RC -eq 2 ]] || fail "file read should be refused (exit $RC, got: $OUT)"
pass "COPY and file reads refused; nothing written"

# --- 10. generated docs are current ----------------------------------------------------------
step "[10] schema"
OUT="$("${GBG[@]}" schema --check 2>&1)" || fail "docs/SCHEMA.md is stale (got: $OUT)"
pass "docs/SCHEMA.md matches graphdef"

# --- 11. the NL eval goldens still hold -----------------------------------------------------
step "[11] eval goldens"
OUT="$("${GBG[@]}" eval --check-goldens --db "$DB" 2>&1)" || fail "eval goldens drifted (got: $OUT)"
pass "every fixture golden reproduces from its reference query"

# --- 12. SQL/PGQ: optional, reported, never fatal -----------------------------------------------
step "[12] SQL/PGQ (optional)"
set +e; OUT="$("${GBG[@]}" query frame_args --pgq --db "$DB" --param verb_lemma=ἀγαπάω 2>&1)"; RC=$?; set -e
if [[ $RC -eq 0 && "$OUT" == *"3JN 1:1!8"* ]]; then pass "DuckPGQ twin runs"
else printf '  \033[33mskip\033[0m DuckPGQ unavailable here (exit %s); plain SQL is the contract\n' "$RC"; fi

# --- 13. otg: the Hebrew OT edition (Task 8.6), optional, reported, never fatal --------
step "[13] otg (Task 8.6)"
OT="$ROOT/.venv/bin/otg"
OT_FXLOCK="$ROOT/tests/fixtures/hebrew/fixture.lock.json"
if [[ ! -x "$OT" || ! -f "$OT_FXLOCK" ]]; then
  printf '  \033[33mskip\033[0m otg checks skipped: need executable %s and %s\n' "$OT" "$OT_FXLOCK"
  exit 0
fi

# a) CLI contract
OUT="$("$OT" --help 2>&1)" || fail "otg --help exited non-zero (got: $OUT)"
pass "otg --help"
for c in $CMDS; do
  OUT="$("$OT" "$c" --help 2>&1)" || fail "otg $c --help exited non-zero (got: $OUT)"
  pass "otg $c --help"
done

# b) offline Ruth 1 fixture build
OT_BUILD="$WORK/otg-build"
OUT="$("$OT" build --lock "$OT_FXLOCK" --out "$OT_BUILD" 2>&1)" || fail "otg fixture build failed (got: $OUT)"
[[ "$OUT" == *"built: 513 tokens"* ]] || fail "otg fixture build did not report 513 tokens (got: $OUT)"
[[ -f "$OT_BUILD/otg.duckdb" && -f "$OT_BUILD/otg-parquet/token.parquet" ]] || fail "otg build outputs missing (got: $(ls "$OT_BUILD" 2>&1))"
pass "otg fixture builds: DuckDB + Parquet"
OT_DB="$OT_BUILD/otg.duckdb"

# c) build --check: 0 when unchanged, 2 on any change
OUT="$("$OT" build --check --lock "$OT_FXLOCK" --manifest "$ROOT/tests/fixtures/hebrew/build-manifest-otg.json" 2>&1)" || fail "otg build --check failed on a clean fixture (got: $OUT)"
pass "committed otg manifest reproduces"
BADOTG="$WORK/badotg"
mkdir -p "$BADOTG"
cp -r "$ROOT/tests/fixtures/hebrew/macula-hebrew" "$ROOT/tests/fixtures/hebrew/naves" \
      "$ROOT/tests/fixtures/hebrew/openbible" "$BADOTG/"
cp "$OT_FXLOCK" "$ROOT/tests/fixtures/hebrew/build-manifest-otg.json" "$BADOTG/"
"$PY" - "$BADOTG" <<'PYEOF'
import hashlib, json, sys
from pathlib import Path
d = Path(sys.argv[1])
p = d / "macula-hebrew/WLC/tsv/macula-hebrew.tsv"
p.write_text(p.read_text(encoding="utf-8").replace("covenant.loyalty", "covenant.loyalty.x", 1), encoding="utf-8")
lock = json.loads((d / "fixture.lock.json").read_text(encoding="utf-8"))
for f in lock["sources"]["macula-hebrew"]["files"]:
    if f["path"] == "WLC/tsv/macula-hebrew.tsv":
        f["sha256"] = hashlib.sha256((d / "macula-hebrew" / f["path"]).read_bytes()).hexdigest()
(d / "fixture.lock.json").write_text(json.dumps(lock, ensure_ascii=False), encoding="utf-8")
PYEOF
set +e; OUT="$("$OT" build --check --lock "$BADOTG/fixture.lock.json" --manifest "$BADOTG/build-manifest-otg.json" 2>&1)"; RC=$?; set -e
[[ $RC -eq 2 ]] || fail "otg build --check should exit 2 on changed data (exit $RC, got: $OUT)"
[[ "$OUT" == *"never hand-edit"* ]] || fail "otg build --check did not print the regenerate hint (got: $OUT)"
pass "a one-gloss change fails otg --check with exit 2 and a diff"

# d) lint: clean, then one planted violation
OUT="$("$OT" lint --db "$OT_DB" 2>&1)" || fail "otg lint failed on a clean build (got: $OUT)"
[[ "$OUT" == *"otg lint: clean"* ]] || fail "otg clean lint did not say clean (got: $OUT)"
pass "clean otg build lints clean"
cp "$OT_DB" "$WORK/planted-otg.duckdb"
"$PY" -c "import duckdb,sys; c=duckdb.connect(sys.argv[1]); c.execute(\"UPDATE token SET lang='X' WHERE id='wlc:o080010010011'\"); c.close()" "$WORK/planted-otg.duckdb"
set +e; OUT="$("$OT" lint --db "$WORK/planted-otg.duckdb" 2>&1)"; RC=$?; set -e
[[ $RC -eq 1 ]] || fail "otg lint should exit 1 on a planted violation (exit $RC, got: $OUT)"
[[ "$OUT" == *$'token\tlang-value\t'* ]] || fail "otg lint did not name token lang-value (got: $OUT)"
pass "planted otg violation: exit 1, FILE<TAB>RULE<TAB>REASON"

# e) licensing: no SDBH data anywhere in the fixture or the build
if grep -rqE '(sdbh|lexdomain|coredomain|contextualdomain)' "$ROOT/tests/fixtures/hebrew/macula-hebrew"; then fail "SDBH attributes in the Hebrew fixture"; fi
COLS="$("$PY" -c "import duckdb,sys; print(' '.join(r[0] for r in duckdb.connect(sys.argv[1], read_only=True).execute('select column_name from information_schema.columns').fetchall()))" "$OT_DB")"
for c in $COLS; do
  [[ "$c" != "sdbh" && "$c" != "lexdomain" && "$c" != "coredomain" && "$c" != "contextualdomain" ]] || fail "excluded SDBH column $c in the otg build"
done
pass "no SDBH fields in Hebrew fixture or otg build"

# f) resolve: 0 found, 1 absent, 0 for the elided article
OUT="$("$OT" resolve --db "$OT_DB" "Ruth 1:1!1" --json 2>&1)" || fail "otg resolve Ruth 1:1!1 failed (got: $OUT)"
[[ "$OUT" == *"wlc:o080010010011"* ]] || fail "otg resolve Ruth 1:1!1 did not give the token id (got: $OUT)"
set +e; OUT="$("$OT" resolve --db "$OT_DB" "Ruth 1:99" 2>&1)"; RC=$?; set -e
[[ $RC -eq 1 ]] || fail "otg resolve absent verse should exit 1 (exit $RC, got: $OUT)"
OUT="$("$OT" resolve --db "$OT_DB" "wlc:o080010010071ה" 2>&1)" || fail "otg resolve elided article failed (got: $OUT)"
[[ "$OUT" == *"wlc:RUT.1.1"* ]] || fail "otg resolve elided article did not give the verse id (got: $OUT)"
pass "otg resolve exits 0 / 1 and handles the elided article"

# g) the interlinear
OUT="$("$OT" ref --db "$OT_DB" "Ruth 1:1" --width 200 2>&1)" || fail "otg ref failed (got: $OUT)"
[[ "$OUT" == *"וַ"* && "$OUT" == *"הָיָה"* ]] || fail "otg ref Ruth 1:1 lost expected Hebrew (got: $OUT)"
pass "Ruth 1:1 renders in the otg interlinear"

# h) saved OT queries
OUT="$("$OT" query lemma_occurrences --db "$OT_DB" --param lemma=חֶסֶד 2>&1)" || fail "otg query lemma_occurrences failed (got: $OUT)"
[[ "$OUT" == *"wlc:o080010080141"* ]] || fail "otg lemma_occurrences did not find חֶסֶד (got: $OUT)"
OUT="$("$OT" query subject_lemma_tree_ot --db "$OT_DB" --param lemma=נׇעֳמִי 2>&1)" || fail "otg query subject_lemma_tree_ot failed (got: $OUT)"
[[ "$OUT" == *"wlc:o080010080012"* ]] || fail "otg subject_lemma_tree_ot did not find נׇעֳמִי (got: $OUT)"
pass "otg saved queries answer חֶסֶד and נׇעֳמִי"

# i) the SQL sandbox
set +e; OUT="$("$OT" sql --db "$OT_DB" "COPY token TO '$WORK/otg-leak.csv'" 2>&1)"; RC=$?; set -e
[[ $RC -eq 2 ]] || fail "otg COPY should be refused with exit 2 (exit $RC, got: $OUT)"
[[ ! -e "$WORK/otg-leak.csv" ]] || fail "otg COPY wrote a file"
set +e; OUT="$("$OT" sql --db "$OT_DB" "SELECT * FROM read_text('/etc/hostname')" 2>&1)"; RC=$?; set -e
[[ $RC -eq 2 ]] || fail "otg file read should be refused (exit $RC, got: $OUT)"
pass "otg COPY and file reads refused with exit 2; nothing written"

# j) generated OT schema doc is current
OUT="$("$OT" schema --check 2>&1)" || fail "OT schema doc is stale (got: $OUT)"
[[ "$OUT" == *"matches graphdef"* ]] || fail "otg schema --check did not report matches graphdef (got: $OUT)"
pass "OT schema doc matches graphdef"

step "all smoke checks passed"
