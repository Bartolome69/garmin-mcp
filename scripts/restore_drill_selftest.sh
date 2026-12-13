#!/bin/sh
# Self-test of the restore drill against a throwaway S3 store (MinIO in CI):
# seeds a database with made-up rows, has Litestream replicate it with the
# repository's litestream.yml, then runs scripts/restore_drill.py and checks
# it passes, fails when the copy is too old, and prints no secret value.
#
# Needs litestream on PATH and LITESTREAM_BUCKET, LITESTREAM_ENDPOINT,
# LITESTREAM_ACCESS_KEY_ID and LITESTREAM_SECRET_ACCESS_KEY for an empty bucket
# that already exists. No real data is involved anywhere.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
trap 'kill "$LS_PID" 2>/dev/null || true; rm -rf "$WORK"' EXIT
LS_PID=""
export LITESTREAM_REGION="${LITESTREAM_REGION:-us-east-1}"

# The drill restores the replica named by /data/garmin-mcp.sqlite3 in
# litestream.yml; here that name points at the seeded file instead.
mkdir -p "$WORK/live"
export GARMIN_MCP_DB="$WORK/live/garmin-mcp.sqlite3"
python3 - "$GARMIN_MCP_DB" <<'PY'
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA journal_mode=WAL")
db.execute("CREATE TABLE users (user_token TEXT PRIMARY KEY, created_at INTEGER)")
db.execute("CREATE TABLE oauth_tokens (token TEXT PRIMARY KEY, user_token TEXT)")
db.executemany("INSERT INTO users VALUES (?, strftime('%s','now'))", [(f"seed-user-{i}",) for i in range(7)])
db.executemany("INSERT INTO oauth_tokens VALUES (?, ?)", [(f"seed-token-{i}", f"seed-user-{i % 7}") for i in range(11)])
db.commit()
db.close()
PY

litestream replicate -config "$ROOT/litestream.yml" > "$WORK/replicate.log" 2>&1 &
LS_PID=$!
# Wait for the first snapshot and WAL segment to reach the bucket.
for i in $(seq 1 60); do
  n="$(litestream wal -config "$ROOT/litestream.yml" "$GARMIN_MCP_DB" 2>/dev/null | tail -n +2 | wc -l)"
  [ "$n" -gt 0 ] && break
  sleep 1
done
python3 -c "import sqlite3,sys; d=sqlite3.connect(sys.argv[1]); d.execute(\"INSERT INTO users VALUES ('seed-user-late', 0)\"); d.commit()" "$GARMIN_MCP_DB"
sleep 3
kill "$LS_PID"; wait "$LS_PID" 2>/dev/null || true
LS_PID=""

fail=0
echo "== the drill against the seeded copy"
if DRILL_EXPECT_USERS=8 DRILL_EXPECT_OAUTH_TOKENS=11 python3 "$ROOT/scripts/restore_drill.py" > "$WORK/drill.log" 2>&1; then
  cat "$WORK/drill.log"; echo "PASS: drill passed with the seeded counts"
else
  cat "$WORK/drill.log"; echo "FAIL: drill should pass"; fail=1
fi

echo "== the same copy with a 0 s age limit must fail"
if DRILL_MAX_AGE_S=0 python3 "$ROOT/scripts/restore_drill.py" > "$WORK/old.log" 2>&1; then
  cat "$WORK/old.log"; echo "FAIL: a copy older than the limit should fail the drill"; fail=1
else
  grep -q "too old" "$WORK/old.log" && echo "PASS: too old fails" || { cat "$WORK/old.log"; echo "FAIL: no 'too old'"; fail=1; }
fi

echo "== wrong keys must fail without printing them"
if [ "${SELFTEST_STORE_CHECKS_KEYS:-1}" = 0 ]; then
  echo "skipped: this store doesn't check keys"; : > "$WORK/bad.log"
elif LITESTREAM_SECRET_ACCESS_KEY="wrong-$LITESTREAM_SECRET_ACCESS_KEY" python3 "$ROOT/scripts/restore_drill.py" > "$WORK/bad.log" 2>&1; then
  echo "FAIL: wrong keys should fail"; fail=1
else
  echo "PASS: wrong keys fail"
fi

echo "== no secret value in anything the drill printed"
for v in "$LITESTREAM_ACCESS_KEY_ID" "$LITESTREAM_SECRET_ACCESS_KEY" "$LITESTREAM_BUCKET" "$LITESTREAM_ENDPOINT"; do
  if grep -qF -- "$v" "$WORK/drill.log" "$WORK/old.log" "$WORK/bad.log"; then
    echo "FAIL: a secret value appears in the drill's output"; fail=1
  fi
done
[ "$fail" = 0 ] && echo "PASS: none" && echo "restore drill self-test passed"
exit "$fail"
