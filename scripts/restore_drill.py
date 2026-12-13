"""Restore the newest off-site copy of the database into a temp dir and check it.

Run by the Restore drill workflow on a GitHub runner, never on the server:

    python scripts/restore_drill.py

The bucket comes from the environment, as on the server: LITESTREAM_BUCKET,
LITESTREAM_ENDPOINT, LITESTREAM_ACCESS_KEY_ID, LITESTREAM_SECRET_ACCESS_KEY
(LITESTREAM_REGION optional), or the Tigris names `fly storage create` sets
(BUCKET_NAME, AWS_ENDPOINT_URL_S3, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY).
It uses the repository's own litestream.yml, so it proves that file restores.

Fails (exit 1) when no bucket is set (except with DRILL_SKIP_IF_UNSET=1, which the
weekly run sets: then a "BACKUP OFF" notice and exit 0), the restore fails, PRAGMA
integrity_check isn't "ok", users or oauth_tokens can't be counted, or the
newest change in the bucket is older than DRILL_MAX_AGE_S (default 3600).
DRILL_EXPECT_USERS / DRILL_EXPECT_OAUTH_TOKENS, when set, must match the
counts (the CI self-test against MinIO sets them).

Prints sizes, counts and ages only: never a bucket name, endpoint or key, and
any litestream error line has those values blanked before it's shown. The
restored copy is deleted at the end.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Only names the replica in litestream.yml; nothing is read from or written to it.
DB_KEY = "/data/garmin-mcp.sqlite3"
SECRET_NAMES = ("LITESTREAM_BUCKET", "LITESTREAM_ENDPOINT", "LITESTREAM_ACCESS_KEY_ID",
                "LITESTREAM_SECRET_ACCESS_KEY", "BUCKET_NAME", "AWS_ENDPOINT_URL_S3",
                "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")


def litestream_env(base: dict[str, str]) -> dict[str, str]:
    env = dict(base)
    if not env.get("LITESTREAM_BUCKET") and env.get("BUCKET_NAME") and env.get("AWS_ENDPOINT_URL_S3"):
        env.update(LITESTREAM_BUCKET=env["BUCKET_NAME"], LITESTREAM_ENDPOINT=env["AWS_ENDPOINT_URL_S3"],
                   LITESTREAM_ACCESS_KEY_ID=env.get("AWS_ACCESS_KEY_ID", ""),
                   LITESTREAM_SECRET_ACCESS_KEY=env.get("AWS_SECRET_ACCESS_KEY", ""))
    env["LITESTREAM_REGION"] = env.get("LITESTREAM_REGION") or "auto"
    env["LITESTREAM_ENDPOINT"] = env.get("LITESTREAM_ENDPOINT", "")
    env["GARMIN_MCP_DB"] = DB_KEY
    return env


def redact(text: str, env: dict[str, str]) -> str:
    for name in SECRET_NAMES:
        value = env.get(name, "")
        if len(value) >= 3:
            text = text.replace(value, "***")
    return text


def newest_change(listing: str) -> datetime | None:
    """The newest `created` time in `litestream wal` / `litestream snapshots` output."""
    newest = None
    for line in listing.splitlines()[1:]:  # first line is the header
        parts = line.split()
        if not parts:
            continue
        try:
            at = datetime.fromisoformat(parts[-1].replace("Z", "+00:00"))
        except ValueError:
            continue
        newest = at if newest is None or at > newest else newest
    return newest


def main() -> int:
    env = litestream_env(dict(os.environ))
    if not env.get("LITESTREAM_BUCKET"):
        message = ("BACKUP OFF: no bucket is set for the drill (GitHub secrets LITESTREAM_BUCKET and its keys; "
                   "docs/RECOVERY.md). Nothing to restore.")
        # The weekly run, before the secrets exist: a notice, not a failure
        # every Monday. A run by hand still fails.
        if os.environ.get("DRILL_SKIP_IF_UNSET") == "1":
            print(f"::notice title=Restore drill skipped::{message}")
            print(message + " Skipped (scheduled run).")
            return 0
        print(message)
        return 1
    litestream = shutil.which("litestream")
    if not litestream:
        print("FAIL: litestream isn't installed on this runner")
        return 1
    config = os.environ.get("LITESTREAM_CONFIG", str(ROOT / "litestream.yml"))
    max_age = float(os.environ.get("DRILL_MAX_AGE_S", "3600"))
    failed = False

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([litestream, *args], env=env, capture_output=True, text=True, timeout=1800)

    tmp = Path(tempfile.mkdtemp(prefix="restore-drill-"))
    try:
        out = tmp / "restored.sqlite3"
        began = time.monotonic()
        done = run("restore", "-config", config, "-o", str(out), DB_KEY)
        if done.returncode != 0 or not out.exists():
            last = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["(no output)"]
            print("FAIL: restore from the bucket failed:", redact(last[0], env))
            return 1
        print(f"Restored the newest copy into a temp dir: {out.stat().st_size / 1e6:.1f} MB "
              f"in {time.monotonic() - began:.1f} s")

        db = sqlite3.connect(f"file:{out}?mode=ro", uri=True)
        try:
            ok = db.execute("PRAGMA integrity_check").fetchone()[0]
            print(f"PRAGMA integrity_check: {ok}")
            failed |= ok != "ok"
            counts = {}
            for table in ("users", "oauth_tokens"):
                try:
                    counts[table] = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608 - fixed names
                except sqlite3.Error as exc:
                    print(f"FAIL: can't count {table}: {exc}")
                    failed = True
            print("Rows: " + ", ".join(f"{t} {n}" for t, n in counts.items()))
        finally:
            db.close()
        for table, var in (("users", "DRILL_EXPECT_USERS"), ("oauth_tokens", "DRILL_EXPECT_OAUTH_TOKENS")):
            want = os.environ.get(var)
            if want is not None and str(counts.get(table)) != want:
                print(f"FAIL: {table} has {counts.get(table)} rows, expected {want}")
                failed = True

        listing = ""
        for what in ("wal", "snapshots"):
            got = run(what, "-config", config, DB_KEY)
            if got.returncode == 0:  # drop each listing's header line
                listing += "\n".join(got.stdout.splitlines()[1:]) + "\n"
        newest = newest_change("header\n" + listing)
        if newest is None:
            print("FAIL: couldn't tell how old the newest copy is")
            failed = True
        else:
            age = (datetime.now(timezone.utc) - newest).total_seconds()
            print(f"Newest change in the bucket: {age / 60:.1f} minutes old (the line is {max_age / 60:.0f})")
            if age > max_age:
                print("FAIL: the off-site copy is too old: Litestream may have stopped copying")
                failed = True
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("FAILED" if failed else "Restore drill passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
