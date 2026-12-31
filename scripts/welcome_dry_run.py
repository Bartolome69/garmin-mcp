#!/usr/bin/env python3
"""Who the welcome email would go to right now. Sends nothing, records nothing.

    python scripts/welcome_dry_run.py [--db PATH] [--now UNIX_TIME] [--since UNIX_TIME]

Reads the database the server uses (GARMIN_MCP_DB, or --db) and prints one line a person who connected
between one hour and two days ago and has no group yet: a short hash (never an address), how long
ago they connected, and what would happen. --since pretends the email launched then, for this run only.
The group is our own split's, worked out from GARMIN_MCP_SECRET's fingerprints, so it matches the server's.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", help="the SQLite database (default: GARMIN_MCP_DB)")
    parser.add_argument("--now", type=float, default=None, help="pretend it is this Unix time")
    parser.add_argument("--since", type=float, default=None, help="pretend the email launched at this Unix time")
    args = parser.parse_args()
    if args.db:
        os.environ["GARMIN_MCP_DB"] = args.db
    os.environ.setdefault("GARMIN_MCP_SECRET", "dry-run-only")

    from garmin_mcp import hosted, store, welcome

    now = args.now if args.now is not None else time.time()
    launched = store.welcome_since()
    since = args.since if args.since is not None else launched or now - welcome.GIVE_UP
    tally: Counter[str] = Counter()
    for person, token, connected, why in hosted.welcome_new(now, since, limit=100_000):
        group = hosted.welcome_split(person, token)[0]
        what = group if group == "control" or not why else f"test, but skipped: {why}"
        tally[what] += 1
        print(f"{person[:8]}  connected {(now - connected) / 3600:5.1f} h ago  {what}")
    print("\n" + (", ".join(f"{n} {what}" for what, n in tally.most_common()) or "nobody new")
          + f"\n{len(store.welcome_waiting())} in the test group and still to be sent it; "
          f"room for {hosted.email_room('welcome', hosted.WELCOME_CAP, now)} now; "
          + (f"launched at {launched}" if launched else "not launched")
          + f"; the flag is {'on' if hosted.welcome_enabled() else 'off'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
